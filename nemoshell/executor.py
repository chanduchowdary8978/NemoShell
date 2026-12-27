from __future__ import annotations
from datetime import datetime
from pathlib import Path
from nemoshell import windows
from nemoshell.sysinfo import build_powershell_template
import subprocess
import shutil
import webbrowser
from nemoshell.indexer import FileIndex, skip_dirs_for_root
from nemoshell.services import start_service, stop_service, restart_service, service_status
from nemoshell.applications import (launch_application, launch_candidate, AmbiguousApplicationError,
                                    remember_resolution)
from nemoshell.result import CapabilityResult
from nemoshell import analytics
import json
import os
import threading
import time

CHOICE_PREFIX = "__NEMOSHELL_CHOICES__"
_BROWSER_EXES = {
    "brave": ("brave.exe", "BraveSoftware/Brave-Browser/Application/brave.exe"),
    "chrome": ("chrome.exe", "Google/Chrome/Application/chrome.exe"),
    "edge": ("msedge.exe", "Microsoft/Edge/Application/msedge.exe"),
    "firefox": ("firefox.exe", "Mozilla Firefox/firefox.exe"),
}


def human_size(value: float) -> str:
    value = float(value or 0)
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if value < 1024 or unit == "TB":
            return f"{value:,.0f} {unit}" if unit == "B" else f"{value:,.1f} {unit}"
        value /= 1024
    return f"{value:.1f} TB"


class ActionExecutor:
    def __init__(self, index: FileIndex, roots: list[str], rows: int, columns: int):
        self.index, self.roots, self.rows, self.columns = index, roots, rows, columns
        self.cancel_event = threading.Event()
        self.app_control = None  # set by the application: callable(command) -> message
        from nemoshell.pwsh import PowerShellRunner
        self.ps_runner = PowerShellRunner()

    def cancelled(self) -> bool:
        return self.cancel_event.is_set()

    def cancel(self) -> None:
        """Ask any running scan to stop. A new execute() call clears the request."""
        self.cancel_event.set()

    def run(self, action: dict) -> CapabilityResult:
        """Execute and wrap the outcome in the uniform CapabilityResult structure."""
        started = time.perf_counter()
        if action.get("type") == "run_powershell":
            result = self._run_powershell(action)
            result.duration_ms = (time.perf_counter() - started) * 1000
            return result
        try:
            text = self.execute(action)
        except Exception as exc:  # noqa: BLE001 - capabilities report errors, they do not crash the UI
            result = CapabilityResult.fail(f"{exc.__class__.__name__}: {exc}", str(exc) or exc.__class__.__name__)
        else:
            typ = action.get("type")
            verified = None
            if typ in {"open_path", "open_relative_path", "open_matching_file"} and str(text).startswith("Opened"):
                verified = True  # the target was checked to exist immediately before opening
            elif typ == "windows_operation" or typ == "file_analytics" or typ == "powershell_template":
                verified = True
            result = CapabilityResult.ok(str(text), verified=verified)
            if isinstance(text, str) and text.startswith(CHOICE_PREFIX):
                try:
                    result.data = json.loads(text[len(CHOICE_PREFIX):])
                except ValueError:
                    pass
        result.duration_ms = (time.perf_counter() - started) * 1000
        return result

    def _run_powershell(self, action: dict) -> CapabilityResult:
        """Run an approved PowerShell command and report exactly what Windows returned."""
        from nemoshell import pscheck, pwsh
        command = action.get("command")
        mode, reason = pscheck.classify(command)
        if mode == "block":  # defence in depth: never run a blocked command even if the caller skipped validation
            return CapabilityResult.fail(reason, reason)
        self.cancel_event.clear()
        try:
            timeout = float(action.get("timeout_seconds") or pwsh.DEFAULT_TIMEOUT)
        except (TypeError, ValueError):
            timeout = pwsh.DEFAULT_TIMEOUT
        res = self.ps_runner.run(str(command), timeout=timeout, cancel=self.cancel_event)
        text = pwsh.format_result(res)
        usable = bool(res.stdout.strip()) and not (res.timed_out or res.cancelled or res.error)
        success = res.ok or usable  # some paths may be unreadable while the rest still produced results
        out_type = str(action.get("output_type") or "text").lower()
        data: dict = {"mode": "powershell", "stdout": res.stdout, "stderr": res.stderr, "exit_code": res.exit_code,
                      "output_type": out_type, "timed_out": res.timed_out, "cancelled": res.cancelled,
                      "truncated": res.truncated}
        warnings = []
        if success and not res.ok and res.exit_code:
            warnings.append(f"The command exited with code {res.exit_code}; results may be incomplete.")
        if success and out_type in {"files", "folders"}:
            items, total, skipped = pwsh.parse_paths(res.stdout, out_type)
            label = "folders" if out_type == "folders" else "files"
            if items:
                note = f"{skipped} output line(s) were not existing absolute paths and were ignored." if skipped else ""
                if len(items) >= pwsh.MAX_RESULT_FILES:
                    note = (note + " " if note else "") + f"Showing the first {pwsh.MAX_RESULT_FILES:,} results."
                data = {"mode": "search_results", "query": str(action.get("description") or action.get("query") or ""),
                        "choices": items, "total": len(items), "note": note, "kind": label,
                        "auto_open": bool(action.get("open_single")) and len(items) == 1,
                        "stdout": res.stdout[:2000], "stderr": res.stderr, "exit_code": res.exit_code}
                text = f"Found {len(items):,} {label}." + (f" {note}" if note else "")
            else:
                text = f"The command finished but returned no existing {label}.\n" + text
        result = CapabilityResult.ok(text) if success else CapabilityResult.fail(text, res.error or res.stderr.strip()[:300] or text)
        result.data, result.warnings = data, warnings
        return result

    def execute(self, action: dict) -> str:
        self.cancel_event.clear()
        typ = action.get("type")
        if typ == "search_files":
            query = str(action.get("query", "")).strip()
            limit = max(1, min(int(action.get("limit", 20)), 50))
            kind = action.get("kind")
            def live_rows(rows):
                live = []
                for item in rows:
                    path = Path(item["path"])
                    if path.exists():
                        live.append(item)
                        self.index.upsert_path(path)
                    else:
                        self.index.delete_path(item["path"])
                return live

            # Stage 1: persistent SQLite metadata index.
            if query.startswith("."):
                results = self.index.latest(query, limit=limit, roots=self.roots)
            else:
                results = self.index.search(query, limit=limit, roots=self.roots,
                                             include_dirs=True, kind=kind)
            results = live_rows(results)
            if not results and not query.startswith("."):
                results = live_rows(self.index.search_fuzzy(query, roots=self.roots, limit=limit,
                                                            include_dirs=True, kind=kind))

            # Stage 2: recursive search of approved roots when indexed data is absent/stale.
            if not results:
                if query.startswith("."):
                    results = self.index.search_extension_filesystem(query, self.roots, limit=limit)
                else:
                    results = self.index.search_filesystem(query, self.roots, limit=limit, cancel=self.cancelled,
                                                            include_dirs=True, kind=kind)
                results = live_rows(results)

            # Stage 3: last-resort search across accessible drives. System-managed
            # directories on the Windows system drive are excluded by the indexer.
            if not results and os.name == "nt":
                drives = [f"{chr(letter)}:\\" for letter in range(ord("A"), ord("Z") + 1)
                          if os.path.isdir(f"{chr(letter)}:\\")]
                if query.startswith("."):
                    results = self.index.search_extension_filesystem(query, drives, limit=limit)
                else:
                    results = self.index.search_filesystem(query, drives, limit=limit, cancel=self.cancelled,
                                                            include_dirs=True, kind=kind)
                results = live_rows(results)

            if not results:
                return f"No matches found for '{query}' in the SQLite index, approved folders, or accessible drives."
            choices = []
            for item in results[:limit]:
                modified = item.get("mtime")
                stamp = datetime.fromtimestamp(modified).strftime("%Y-%m-%d %H:%M") if modified else "unknown"
                choices.append({"path": str(item["path"]), "name": str(item.get("name") or Path(item["path"]).name),
                                "is_dir": bool(item.get("is_dir")), "modified": stamp,
                                "size": int(item.get("size") or 0)})
            return CHOICE_PREFIX + json.dumps({"mode": "search_results", "query": query,
                                               "choices": choices}, ensure_ascii=False)
        if typ == "windows_operation":
            return windows.windows_operation(str(action.get("operation", "")), **{k:v for k,v in action.items() if k not in {"type", "operation"}})
        if typ == "run_powershell":
            out, err, code = windows.run_powershell(str(action.get("command", "")),
                                                    timeout=int(action.get("timeout_seconds", 120)))
            return f"PowerShell exit code: {code}\n\nSTDOUT:\n{out}\n\nSTDERR:\n{err}"
        if typ in {"start_service", "stop_service", "restart_service", "service_status"}:
            service = action.get("service")
            if not isinstance(service, str) or not service.strip():
                raise ValueError("The service name is missing. Register the service in Settings → Services.")
            if typ == "start_service":
                return start_service(service.strip(), open_browser=True)
            if typ == "stop_service":
                return stop_service(service.strip())
            if typ == "restart_service":
                return restart_service(service.strip(), open_browser=True)
            return service_status(service.strip())
        if typ == "open_url":
            from urllib.parse import urlparse
            import shutil, subprocess, webbrowser
            url = action.get("url")
            if not isinstance(url, str):
                raise ValueError("A valid website URL is required.")
            parsed = urlparse(url)
            if parsed.scheme not in {"http", "https"} or not parsed.netloc:
                raise ValueError("Only valid HTTP/HTTPS website URLs can be opened.")
            browser = str(action.get("browser") or "").casefold()
            exe = self._browser_exe(browser) if browser in _BROWSER_EXES and os.name == "nt" else None
            if exe:
                subprocess.Popen([exe, url], shell=False, close_fds=True)
            else:
                webbrowser.open(url)
            return f"Opened {url}."
        if typ == "open_matching_file":
            query = str(action.get("query") or "").strip()
            if not query:
                raise ValueError("A filename or folder search term is required.")
            limit = max(1, min(int(action.get("limit", 15)), 50))
            kind = action.get("kind") if action.get("kind") in {"file", "directory"} else None
            results = self.index.search(query, limit=limit, roots=self.roots,
                                        include_dirs=True, kind=kind)
            live = []
            for item in results:
                candidate = Path(item["path"])
                if candidate.exists():
                    live.append(item)
                    self.index.upsert_path(candidate)
                else:
                    self.index.delete_path(item["path"])
            results = live
            if not results:
                results = [x for x in self.index.search_fuzzy(query, roots=self.roots, limit=limit, include_dirs=True, kind=kind)
                           if Path(x["path"]).exists()]
            if not results:
                results = self.index.search_filesystem(query, self.roots, limit=limit, cancel=self.cancelled,
                                                       include_dirs=True, kind=kind)
                for item in results:
                    self.index.upsert_path(Path(item["path"]))
            if not results and os.name == "nt":
                drives = [f"{chr(letter)}:\\" for letter in range(ord("A"), ord("Z") + 1)
                          if os.path.exists(f"{chr(letter)}:\\")]
                excluded = {"windows", "$recycle.bin", "system volume information", "$winreagent", "recovery"}
                drives = [drive for drive in drives if Path(drive).name.casefold() not in excluded]
                for drive in drives:
                    results = self.index.search_filesystem(query, [drive], limit=limit, cancel=self.cancelled,
                                                           include_dirs=True, kind=kind)
                    if results:
                        for item in results:
                            self.index.upsert_path(Path(item["path"]))
                        break
            # Drop stale records and refresh their metadata before opening.
            live = []
            for item in results:
                candidate = Path(item["path"])
                if candidate.exists():
                    live.append(item)
                else:
                    self.index.delete_path(item["path"])
            results = live
            if not results:
                return (f"I couldn't find '{query}' in the SQLite index, approved folders, "
                        "or accessible drives. Check whether the drive is connected and indexed.")
            # Prefer a normalized exact basename match. Underscores and hyphens are treated as spaces.
            import re
            norm = lambda value: " ".join(re.findall(r"[a-z0-9]+", str(value).casefold()))
            normalized_query = norm(query)
            exact = [x for x in results if norm(Path(x["path"]).name) == normalized_query
                     or norm(Path(x["path"]).stem) == normalized_query]
            if len(exact) == 1:
                chosen = exact[0]["path"]
                windows.open_path(chosen)
                return f"Opened: {chosen}"
            if exact:
                results = exact
            # Return structured choices so the next user message "1" or "first one"
            # continues the pending open operation rather than being sent to the LLM.
            choices = [{"path": str(x["path"]), "name": str(x.get("name") or Path(x["path"]).name),
                        "is_dir": bool(x.get("is_dir"))} for x in results[:15]]
            if len(choices) == 1:
                chosen = choices[0]["path"]
                windows.open_path(chosen)
                return f"Opened: {chosen}"
            payload = {"mode": "open_target", "query": query, "choices": choices}
            return CHOICE_PREFIX + json.dumps(payload, ensure_ascii=False)
        if typ == "open_relative_path":
            requested = str(action.get("path") or "").strip()
            resolved = self.index.resolve_path_request(requested, self.roots)
            if not resolved:
                return f"The exact path '{requested}' was not found. I checked the path and configured roots; no fuzzy result was opened."
            windows.open_path(str(resolved))
            return f"Opened exact path: {resolved}"
        if typ == "open_path":
            if not Path(str(action["path"])).exists():
                raise FileNotFoundError(f"The path does not exist, nothing was opened: {action['path']}")
            windows.open_path(str(action["path"]))
            return f"Opened: {action['path']}"
        if typ == "open_app":
            app = str(action.get("app", "")).strip()
            if not app:
                raise ValueError("The application/game name is missing.")
            try:
                # Ignore any model-supplied candidate field. Resolve the target from the
                # local Windows inventory instead of trusting generated paths.
                target_path = str(action.get("target") or "").strip()
                if target_path:
                    if not Path(target_path).exists():
                        raise FileNotFoundError(f"Target path does not exist: {target_path}")
                    return launch_application(app, target_path=target_path)
                return launch_application(app)
            except AmbiguousApplicationError as exc:
                choices = [{"type": "app", "app": app, "candidate": x,
                            "name": x.get("name", app), "is_dir": False}
                           for x in exc.candidates]
                return CHOICE_PREFIX + json.dumps({"mode": "app_choices", "query": app,
                                                   "choices": choices}, ensure_ascii=False)
        if typ == "open_app_candidate":
            candidate = action.get("candidate")
            if not isinstance(candidate, dict):
                raise ValueError("The selected installed-application candidate is invalid.")
            message = launch_candidate(candidate)
            if action.get("query"):
                remember_resolution(str(action["query"]), candidate)  # the user disambiguated once; do not ask again
            return message
        if typ == "powershell_template":
            command = build_powershell_template(str(action.get("template", "")), action.get("params") or {})
            out, err, code = windows.run_powershell(command, timeout=30)
            if code != 0 and not out.strip():
                raise RuntimeError(err.strip() or f"PowerShell exited with code {code}")
            return out.strip() or "No matching entries."
        if typ == "app_control":
            if not self.app_control:
                return "Application control is not available in this context."
            return self.app_control(str(action.get("command")))
        if typ == "file_analytics":
            return self._analytics(action)
        if typ == "run_script":
            out, err, code = windows.run_script(str(action["script"]), action.get("args", []), self.roots)
            return f"Exit code: {code}\n\nSTDOUT:\n{out}\n\nSTDERR:\n{err}"
        if typ == "close_app":
            count = windows.close_app(str(action.get("target") or action.get("app") or ""))
            return f"Sent close request to {count} matching window(s)."
        if typ == "arrange_window":
            target = str(action.get("target") or action.get("app") or "")
            windows.arrange_window(target, int(action["row"]), int(action["column"]), self.rows, self.columns)
            return f"Moved {target} to row {action['row']}, column {action['column']}."
        if typ == "list_directory":
            path = str(action.get("path") or Path.cwd())
            items = self.index.get_children(path)
            return "\n".join(x["name"] for x in items) or "No indexed children found."
        if typ == "no_action":
            return str(action.get("summary", "No action taken."))
        if typ == "ask_user":
            return str(action.get("question", "Please clarify."))
        raise ValueError(f"Unsupported action: {typ}")

    # ------------------------------------------------------------------ helpers
    @staticmethod
    def _browser_exe(browser: str) -> str | None:
        exe_name, relative = _BROWSER_EXES[browser]
        found = shutil.which(exe_name)
        if found:
            return found
        for env in ("PROGRAMFILES", "PROGRAMFILES(X86)", "LOCALAPPDATA"):
            base = os.environ.get(env)
            if base and (Path(base) / relative).is_file():
                return str(Path(base) / relative)
        return None

    def _choices(self, label: str, rows: list[dict], note: str = "") -> str:
        choices = []
        for item in rows:
            modified = item.get("mtime")
            stamp = datetime.fromtimestamp(modified).strftime("%Y-%m-%d %H:%M") if modified else "unknown"
            entry = {"path": str(item["path"]), "name": str(item.get("name") or Path(item["path"]).name),
                     "is_dir": bool(item.get("is_dir")), "modified": stamp, "size": int(item.get("size") or 0)}
            if item.get("text"):
                entry["note"] = f"line {item.get('line')}: {item['text']}"
            choices.append(entry)
        payload = {"mode": "search_results", "query": label, "choices": choices}
        if note:
            payload["note"] = note
        return CHOICE_PREFIX + json.dumps(payload, ensure_ascii=False)

    def _scopes(self, scope: str | None) -> tuple[list[str], bool, str]:
        """Resolve the scope to paths. Returns (scopes, covered_by_index, note)."""
        if scope == "ALL":
            if self.roots:
                return list(self.roots), True, "Searched the indexed roots; unindexed drives were not scanned."
            drives = [f"{chr(c)}:\\" for c in range(ord("A"), ord("Z") + 1) if os.path.isdir(f"{chr(c)}:\\")]
            return drives, False, "No folders are indexed, so a live scan of every drive was used."
        if not scope:
            return list(self.roots), True, ""
        resolved = os.path.abspath(os.path.expanduser(scope)) if not (len(scope) == 3 and scope[1] == ":") else scope
        if os.name == "nt" and len(scope) <= 3 and not os.path.isdir(resolved):
            raise FileNotFoundError(f"Drive {scope[:2]} is not available.")
        if not os.path.exists(resolved) and not self.roots:
            raise FileNotFoundError(f"Folder not found: {scope}")
        from nemoshell.indexer import _inside
        covered = _inside(resolved, self.roots) if self.roots else False
        with self.index.connect() as c:  # a configured root that is still empty is not "covered" yet
            if covered:
                pattern, _ = analytics._like_prefix(resolved)
                covered = c.execute("SELECT 1 FROM files WHERE path LIKE ? ESCAPE '\\' COLLATE NOCASE LIMIT 1", (pattern,)).fetchone() is not None
        note = "" if covered else (f"{resolved} is not indexed, so a live scan was used (stops after "
                                   f"{int(analytics.SCAN_BUDGET_SECONDS)} s). Add it in Settings → File Cache for instant results.")
        return [resolved], covered, note

    def _verified(self, rows: list[dict], mode: str, limit: int) -> list[dict]:
        live = []
        for item in rows:
            try:
                st = os.lstat(item["path"])
            except OSError:
                self.index.delete_path(item["path"])
                continue
            item["size"], item["mtime"] = st.st_size, st.st_mtime
            live.append(item)
        key = {"largest": lambda x: -x["size"], "smallest": lambda x: x["size"],
               "recent": lambda x: -x["mtime"], "oldest": lambda x: x["mtime"]}[mode]
        live.sort(key=key)
        return live[:limit]

    def _analytics(self, action: dict) -> str:
        mode = str(action.get("mode", "largest"))
        limit = max(1, min(int(action.get("limit", 10)), 100))
        scopes, covered, note = self._scopes(action.get("scope"))
        if not scopes:
            return "No folders are indexed yet. Add a folder or drive in Settings → File Cache, or name a location such as 'in D drive'."
        exts = action.get("extensions") or None
        min_size, max_size, days = action.get("min_size"), action.get("max_size"), action.get("modified_within_days")
        where = ", ".join(scopes) if len(scopes) <= 3 else f"{len(scopes)} locations"
        label = {"largest": "Largest files", "smallest": "Smallest files", "recent": "Most recently modified files",
                 "oldest": "Oldest files", "folders": "Largest folders", "projects": "Python projects",
                 "content": f"Files containing '{action.get('query', '')}'"}.get(mode, mode.title())

        if mode == "duplicates":
            if not covered:
                return "Duplicate-name detection reads the index. Add this location in Settings → File Cache first."
            groups = analytics.duplicate_names(self.index, scopes, limit, exts, min_size)
            if not groups:
                return "No duplicate file names found in the index."
            lines = [f"Duplicate file names under {where} (same name, not necessarily the same content):"]
            for g in groups:
                lines.append(f"{g['name']}  ×{g['count']}")
                lines.extend(f"    {human_size(size):>10}  {path}" for path, size in g["paths"][:6])
            return "\n".join(lines)

        if mode == "projects":
            return self._choices(label, analytics.find_projects(self.index, scopes, limit), note) if covered else \
                "Project discovery reads the index. Add your project drive in Settings → File Cache first."

        if mode == "content":
            rows, complete, read = analytics.search_content(scopes, str(action.get("query", "")), limit, self.cancelled)
            extra = "" if complete else " The scan was stopped early; results are partial."
            if not rows:
                return f"No text file under {where} contains '{action.get('query', '')}' ({read:,} files read).{extra}"
            return self._choices(label, rows, f"Read {read:,} text files.{extra}")

        if mode == "folders":
            state = {"complete": True}
            if covered:
                rows = analytics.folder_sizes(analytics.iter_index_sizes(self.index, scopes[0]), scopes[0], limit)
            else:
                rows = analytics.folder_sizes(analytics.iter_scan_sizes(scopes[0], self.cancelled, analytics.SCAN_BUDGET_SECONDS, state),
                                              scopes[0], limit)
                if not state["complete"]:
                    note += " The scan hit its time limit, so sizes are partial."
            if not rows:
                return f"No sized folders found under {where}."
            return self._choices(label, rows, note)

        if covered:
            rows = analytics.query_index(self.index, mode, scopes, limit, exts, min_size, max_size, days)
            rows = self._verified(rows, mode, limit)
            if not rows and mode in {"largest", "smallest", "recent", "oldest"}:
                rows, complete = analytics.scan_filesystem(scopes, mode, limit, exts, min_size, max_size, days, self.cancelled)
                note = (note + " " if note else "") + "Nothing matched in the index, so a live scan was used."
        else:
            rows, complete = analytics.scan_filesystem(scopes, mode, limit, exts, min_size, max_size, days, self.cancelled)
            if not complete:
                note += " The scan hit its time limit or was cancelled, so results are partial."
        if not rows:
            return f"No files matched under {where}." + (f" {note}" if note else "")
        return self._choices(label, rows, note.strip())
