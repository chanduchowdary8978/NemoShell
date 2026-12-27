from __future__ import annotations

import json
import re
from pathlib import Path

from nemoshell.providers import LLMProvider
from nemoshell.indexer import FileIndex
from nemoshell.services import load_services
from nemoshell.applications import installed_application_candidates
from nemoshell.memory import ConversationMemory
from nemoshell.applications import BUILTIN_APP_ALIASES, load_app_aliases
from nemoshell.metrics import RequestTrace
from nemoshell.policy import sanitize_plan
from nemoshell import router
import logging
import time

log = logging.getLogger("nemoshell.agent")

SYSTEM = """You are NemoShell, a capable Windows desktop and development assistant. Understand English and Telugu-English (Tenglish).

Your job is to infer the user's intended ACTION, not merely match words. The same entity can mean different things depending on intent. Examples:
- "open GTA V" -> launch the installed game/application (open_app), NOT search files.
- "find GTA V files" -> search_files.
- "open GTA V folder" -> open_matching_file for a directory.
- "where is GTA V installed" -> search installed-app metadata and report its installation location.
- "open my resume" -> search files and open the best matching document.
- "open Custom_Projects" -> open the matching folder, not an app.
- "start ChanduRAGSearcher" -> start_service using the locally registered service.
- "is TripMate running" -> service_status.
- "stop TripMate" -> stop_service, but only a service launched and tracked by NemoShell may be stopped automatically.
- "open GitHub in Brave" -> open_url.
- "play <song> on YouTube" -> open a YouTube search URL.

Execution architecture: (1) choose intent/action; (2) resolve the named entity using supplied local app/file/service context; (3) emit a typed action; (4) the local policy validates it; (5) the executor performs and verifies it. Never claim success before execution.

Use these decision rules:
- Application/game/IDE/browser/player requests -> open_app with the natural-language application name. This includes games not in a fixed alias list. Do not convert an app/game into a file search because similarly named folders exist.
- Tenglish examples: "GTA V open cheyyi" -> open_app; "GTA V folder open cheyyi" -> directory search; "resume ekkada undo vetuku" -> search_files; "ChanduRAGSearcher on cheyyi" -> start_service.
- Explicit file/folder/document/resume/certificate/path requests -> open_matching_file or open_relative_path.
- If a command says "open X" and local installed-app candidates contain a strong match, prefer open_app unless the user explicitly says file/folder/directory. If no app candidate exists, use matching indexed entries to decide whether X is a file/folder.
- For path-like requests, use open_relative_path; normalize slash direction and resolve relative to approved roots. Do not send a known path to generic semantic search.
- Search requests should return relevant results. Open requests should open a unique high-confidence result; when multiple plausible results remain, return ask_user with numbered choices.
- Use recent conversation context to resolve follow-ups such as "that one", "first one", "do it", or a numeric selection. Do not forget the pending action.
- Use local native actions for common, well-defined tasks.
- For a Windows/PowerShell-capable task with no dedicated typed action, generate a concise, complete PowerShell command in run_powershell. This includes filesystem, process, Windows service, registry, network, scheduled-task, event-log, package/module, developer-tool, WSL/Docker and system-configuration tasks. NemoShell validates the exact command: read-only commands run immediately, anything that changes state is shown to the user for confirmation first. Prefer non-interactive cmdlets, quote paths safely, use useful bounded output, and use $ErrorActionPreference = 'Stop' for multi-step tasks. Never claim the command ran before the executor returns.
- PowerShell runs with the current user's permissions. Do not promise administrator access. Any operation that changes files, registry, services, processes, firewall, security settings, startup configuration, or system policy must require confirmation.
- Never generate commands intended to steal credentials, bypass security controls, hide activity, disable security tools, or exfiltrate private data.
- Do not invent file paths, installed applications, registered services, ports, URLs, or process IDs. Ask a focused clarification if the required target is missing.
- Use start_service/stop_service/restart_service/service_status for registered services only. Never invent startup commands.
- Use open_url only with HTTP/HTTPS URLs.
- Return only one JSON action object matching the provider's schema.
"""

AI_FIRST_ADDENDUM = """
AI-FIRST MODE. Every request reaches you first, including simple ones. NemoShell only validates and runs what you return; Windows does the real work and the real output is shown to the user, so never describe results you have not seen.
Pick the most direct reliable operation:
- The request contains one exact absolute path to open -> open_path with that exact path (no PowerShell).
- Launch an installed app/game -> open_app. Registered project -> start_service / stop_service / restart_service / service_status.
- A name listed in custom_commands -> run_custom_command with name and args (positional values for the command's declared args).
- Close/hide/show the NemoShell window, ask whether it runs, or quit it -> app_control with command hide|show|status|exit.
- Anything else about files, processes, hardware, network, services, registry, developer tools, system information -> run_powershell with a complete Windows PowerShell 5.1 command.
PowerShell 5.1 rules: no && or || chaining, no ternary (?:), no ?? or ?., no ForEach-Object -Parallel, prefer Get-CimInstance over Get-WmiObject, quote paths with -LiteralPath or single quotes, add -ErrorAction SilentlyContinue to recursive listings, never prompt for input.
Set output_type: "table" (end with Format-Table -AutoSize), "list", "json" (ConvertTo-Json), "text", or for finding files/folders "files"/"folders". For files/folders the command must print ONLY full paths, one per line, e.g.
  Get-ChildItem -LiteralPath 'C:\\Projects\\NemoShell' -Recurse -File -Filter *.py -ErrorAction SilentlyContinue | ForEach-Object { $_.FullName }
Search inside approved_roots or the drive/folder the user named; do not scan every drive unless asked. Do not limit the number of results unless the user gave a number. For "largest/newest N" use Sort-Object then Select-Object -First N and still print only paths. If the user wants to open the thing and it is probably a single item, set open_single true.
Always add description: one line saying what the command does. Prefer read-only commands; include a destructive command only when the user explicitly asked for it. Several steps -> several actions in order. If essential information is missing, return ask_user (with choices when there are a few options).
"""

APP_ALIASES = BUILTIN_APP_ALIASES  # kept for backward compatibility


class Agent:
    def __init__(self, provider: LLMProvider, index: FileIndex, roots: list[str], rows: int, columns: int,
                 memory_path: Path | None = None, commands=None, clipboard=None):
        self.commands = commands          # CommandStore or None
        self.clipboard = clipboard        # callable returning clipboard text, set by the GUI
        self.provider, self.index, self.roots = provider, index, list(roots)
        self.rows, self.columns = rows, columns
        self.memory = ConversationMemory(memory_path) if memory_path else None
        self.history: list[dict] = self.memory.context(24) if self.memory else []

    def record_result(self, result: str) -> None:
        self.history.append({"role": "assistant", "content": str(result)[:3000]})
        self.history = self.history[-24:]
        if self.memory:
            self.memory.add("assistant", str(result))

    def record_user_message(self, message: str) -> None:
        self._remember("user", message)

    def clear_context(self) -> None:
        self.history.clear()
        if self.memory:
            self.memory.clear()

    @staticmethod
    def _direct_plan(text: str) -> dict | None:
        q = re.sub(r"\s+", " ", (text or "").strip().lower())
        q = re.sub(r"[!?.,]+$", "", q)
        if not q:
            return {"summary": "Please enter a command.", "actions": [{"type": "no_action"}]}

        direct_url = re.fullmatch(r"(?:please\s+)?(?:open|visit)\s+(https?://\S+)", (text or "").strip(), re.I)
        if direct_url:
            return {"summary": f"Opening {direct_url.group(1)}.",
                    "actions": [{"type": "open_url", "url": direct_url.group(1), "browser": "default"}]}

        # Explicit relative/absolute paths bypass semantic filename search. This supports
        # both Windows backslashes and forward-slash paths copied from terminals.
        path_request = re.fullmatch(r"(?:please\s+)?(?:open|launch)\s+(.+)", (text or "").strip(), re.I)
        if path_request:
            candidate = path_request.group(1).strip().strip('"\'')
            is_path_like = bool(re.search(r"[\\/]", candidate) or re.match(r"^[a-zA-Z]:", candidate))
            if is_path_like:
                return {"summary": f"Resolving the exact path {candidate}.",
                        "actions": [{"type": "open_relative_path", "path": candidate}]}

        # Explicit directory/file wording removes app-vs-file ambiguity.
        folder_request = re.fullmatch(r"(?:please\s+)?(?:open|show)\s+(?:the\s+)?(.+?)\s+(?:folder|directory)", q)
        if folder_request:
            target = folder_request.group(1).strip()
            return {"summary": f"Finding the {target} folder.",
                    "actions": [{"type": "open_matching_file", "query": target, "kind": "directory", "limit": 20}]}
        file_request = re.fullmatch(r"(?:please\s+)?open\s+(?:my\s+)?(.+?\.(?:pdf|docx?|xlsx?|pptx?|py|cpp|c|h|hpp|txt|md|ipynb|zip))", q)
        if file_request:
            target = file_request.group(1).strip()
            return {"summary": f"Finding {target}.",
                    "actions": [{"type": "open_matching_file", "query": target, "kind": "file", "limit": 15}]}

        # Natural-language web and media search. These are deterministic URL actions;
        # no shell command or arbitrary webpage code is generated.
        media = re.fullmatch(r"(?:please\s+)?(?:play|search(?:\s+for)?|find)\s+(.+?)\s+(?:on|in)\s+youtube(?:\s+in\s+brave)?", q)
        if media:
            from urllib.parse import quote_plus
            title = media.group(1).strip()
            if title:
                url = "https://www.youtube.com/results?search_query=" + quote_plus(title)
                return {"summary": f"Searching YouTube for {title} in Brave.",
                        "actions": [{"type": "open_url", "url": url, "browser": "brave"}]}

        web_search = re.fullmatch(r"(?:please\s+)?(?:search|google)\s+(?:the\s+)?(?:web\s+)?(?:for\s+)?(.+)", q)
        if web_search:
            from urllib.parse import quote_plus
            term = web_search.group(1).strip()
            if term:
                return {"summary": f"Searching the web for {term}.",
                        "actions": [{"type": "open_url", "url": "https://www.google.com/search?q=" + quote_plus(term), "browser": "brave"}]}

        # Website requests explicitly routed through Brave (or the default browser).
        web_match = re.fullmatch(r"(?:please\s+)?(?:open|opn)\s+(.+?)\s+in\s+(?:brave|brave browser)", q)
        if web_match:
            target = web_match.group(1).strip()
            known = {"youtube": "https://www.youtube.com", "youtube.com": "https://www.youtube.com",
                     "google": "https://www.google.com", "google.com": "https://www.google.com",
                     "gmail": "https://mail.google.com", "github": "https://github.com",
                     "chatgpt": "https://chatgpt.com", "linkedin": "https://www.linkedin.com",
                     "reddit": "https://www.reddit.com", "stackoverflow": "https://stackoverflow.com",
                     "stackoverflow.com": "https://stackoverflow.com", "spotify": "https://open.spotify.com",
                     "drive": "https://drive.google.com", "google drive": "https://drive.google.com"}
            url = known.get(target)
            if not url and re.fullmatch(r"[a-z0-9.-]+\.[a-z]{2,}(?:/.*)?", target):
                url = "https://" + target
            if url:
                return {"summary": f"Opening {target} in Brave.", "actions": [{"type": "open_url", "url": url, "browser": "brave"}]}
            return {"summary": "I couldn't identify that website. Please provide its domain.",
                    "actions": [{"type": "ask_user", "question": "Which website domain should I open?"}]}

        # Direct app launch.
        m = re.fullmatch(r"(?:please\s+)?(?:open|launch|start|run)\s+(.+?)(?:\s+app)?", q)
        if m and m.group(1).strip() in APP_ALIASES:
            app = APP_ALIASES[m.group(1).strip()]
            return {"summary": f"Opening {app}.", "actions": [{"type": "open_app", "app": app}]}

        # Explicit user-authored PowerShell is supported, but is never auto-executed.
        ps = re.fullmatch(r"(?:run|execute)\s+(?:this\s+)?powershell(?:\s+command)?\s*[:>]\s*(.+)", (text or "").strip(), re.I | re.S)
        if ps:
            return {"summary": "This PowerShell command requires your confirmation.", "actions": [{"type": "run_powershell", "command": ps.group(1).strip()}]}

        # Registered service lookup: use the local registry, not model-generated commands.
        known_services = {"chanduragsearcher": "ChanduRAGSearcher", "tripmate": "TripMate", "nemoshell": "NemoShell"}
        service_match = re.search(r"(?:run|start|launch|turn on|switch on)\s+(?:the\s+)?(?:app\s+called\s+|app\s+|project\s+)?(.+?)(?:\s+(?:app|backend))?$", q)
        telugu_service_match = re.search(r"([a-z0-9_-]+)\s+on\s+cheyy(?:i|andi)?$", q)
        if service_match or telugu_service_match:
            requested = (service_match.group(1) if service_match else telugu_service_match.group(1)).strip(" .")
            if requested and requested not in APP_ALIASES:
                services = load_services()
                registered = next((name for name in services if name.casefold() == requested.casefold()), None)
                registered = registered or known_services.get(requested.casefold())
                if registered:
                    return {"summary": f"Starting registered service {registered}.",
                            "actions": [{"type": "start_service", "service": registered}]}
                if any(x in q for x in ("app called", "app named", "project", "backend", "service")):
                    return {"summary": f"{requested} is not registered yet.",
                            "actions": [{"type": "ask_user", "question": f"'{requested}' is not in NemoShell's Service Registry. Add its executable, arguments, working directory, health URL and browser URL in Settings → Services."}]}

        # Service lifecycle actions resolve only against the local service registry.
        service_names = load_services()
        for service_name in service_names:
            name = re.escape(service_name.casefold())
            if re.search(rf"\b(?:is|check)\s+{name}\s+(?:running|active|on)\b", q) or re.search(rf"\bstatus\s+(?:of\s+)?{name}\b", q):
                return {"summary": f"Checking {service_name} status.", "actions": [{"type": "service_status", "service": service_name}]}
            if re.search(rf"\b(?:stop|shutdown|turn off)\s+(?:the\s+)?{name}\b", q):
                return {"summary": f"Stopping {service_name}.", "actions": [{"type": "stop_service", "service": service_name}]}
            if re.search(rf"\b(?:restart|reboot)\s+(?:the\s+)?{name}\b", q):
                return {"summary": f"Restarting {service_name}.", "actions": [{"type": "restart_service", "service": service_name}]}

        # Common Windows shell tools should not require an LLM round-trip.
        if re.fullmatch(r"(?:please\s+)?(?:open|launch|start)\s+(?:the\s+)?(?:file\s+manager|file\s+explorer|windows\s+explorer|explorer)", q):
            return {"summary": "Opening File Explorer.", "actions": [{"type": "open_app", "app": "explorer"}]}

        # Personal document requests: search the local metadata index first.
        if re.search(r"\b(open|find|show)\s+(?:my\s+)?(?:resume|cv|curriculum vitae)\b", q):
            return {"summary": "Searching your indexed folders for your resume.",
                    "actions": [{"type": "open_matching_file", "query": "resume", "limit": 10}]}

        certificate = re.fullmatch(r"(?:please\s+)?open\s+(?:my\s+)?(.+?\bcertificate\b.*)", q)
        if certificate:
            target = certificate.group(1).strip()
            return {"summary": f"Searching for your certificate: {target}.",
                    "actions": [{"type": "open_matching_file", "query": target, "kind": "file", "limit": 20}]}

        # Common Windows diagnostics and safe filesystem operations are local and deterministic.
        if re.fullmatch(r"(?:show|list)\s+(?:all\s+)?(?:running\s+)?(?:processes|apps)", q):
            return {"summary": "Listing running processes.", "actions": [{"type": "windows_operation", "operation": "list_processes"}]}
        if re.fullmatch(r"(?:show|get|check)\s+(?:my\s+)?(?:system info|system information|pc specs|computer specs)", q):
            return {"summary": "Collecting system information.", "actions": [{"type": "windows_operation", "operation": "system_info"}]}
        if re.fullmatch(r"(?:show|check|get)\s+(?:my\s+)?(?:ram|memory)(?:\s+usage)?", q):
            return {"summary": "Checking memory usage.", "actions": [{"type": "windows_operation", "operation": "memory_info"}]}
        if re.fullmatch(r"(?:show|check|get)\s+(?:my\s+)?(?:network info|ip address|ip addresses)", q):
            return {"summary": "Checking network information.", "actions": [{"type": "windows_operation", "operation": "network_info"}]}
        if re.fullmatch(r"(?:show|check|get)\s+(?:my\s+)?battery(?: status)?", q):
            return {"summary": "Checking battery status.", "actions": [{"type": "windows_operation", "operation": "battery_status"}]}
        if re.fullmatch(r"(?:show|list)\s+(?:open|listening)\s+ports", q):
            return {"summary": "Listing listening ports.", "actions": [{"type": "windows_operation", "operation": "list_ports"}]}
        if re.fullmatch(r"(?:check|show)\s+(?:my\s+)?(?:disk\s+space|free\s+space|storage)", q):
            return {"summary": "Checking available disk space.", "actions": [{"type": "windows_operation", "operation": "disk_space"}]}
        if re.fullmatch(r"(?:open|launch|start)\s+(?:task\s+manager)", q):
            return {"summary": "Opening Task Manager.", "actions": [{"type": "open_app", "app": "taskmgr"}]}
        if re.fullmatch(r"(?:open|launch|start)\s+(?:device\s+manager)", q):
            return {"summary": "Opening Device Manager.", "actions": [{"type": "open_app", "app": "devmgmt"}]}
        create = re.fullmatch(r"(?:create|make)\s+(?:a\s+)?folder\s+(?:called|named)\s+(.+?)\s+(?:on|in)\s+(desktop|documents|downloads)", q)
        if create:
            known = {"desktop": str(Path.home() / "Desktop"), "documents": str(Path.home() / "Documents"), "downloads": str(Path.home() / "Downloads")}
            return {"summary": f"Create folder {create.group(1)} in {create.group(2)}?", "actions": [{"type": "windows_operation", "operation": "create_folder", "name": create.group(1).strip(), "parent": known[create.group(2)]}]}
        # Do not force every unknown "open X" into file search. The full planner
        # compares installed-app candidates with indexed file/folder candidates. This
        # is what lets "open GTA V" launch a game while "open GTA V folder" finds a folder.

        # Latest files means all approved roots, not a location-selection dialogue.
        is_latest = bool(re.search(r"\b(latest|recent|newest|last)\b", q))
        is_python = bool(re.search(r"\bpython\s+files?\b|\.py\b", q))
        if is_latest and is_python:
            return {"summary": "Finding the latest Python files across your indexed folders.",
                    "actions": [{"type": "search_files", "query": ".py", "sort": "latest", "limit": 20}]}
        if is_latest:
            type_map = {"pdf": ".pdf", "word": ".docx", "excel": ".xlsx", "powerpoint": ".pptx",
                        "python": ".py", "cpp": ".cpp", "c++": ".cpp", "javascript": ".js", "text": ".txt"}
            for label, suffix in type_map.items():
                if re.search(rf"\b{re.escape(label)}\b", q):
                    return {"summary": f"Finding the latest {label} files across indexed folders.",
                            "actions": [{"type": "search_files", "query": suffix, "sort": "latest", "limit": 20}]}
            ext = re.search(r"\.(pdf|docx?|xlsx?|pptx?|cpp|c|h|hpp|py|js|ts|txt|md|zip)\b", q)
            if ext:
                suffix = "." + ext.group(1)
                return {"summary": f"Finding the latest {suffix} files across indexed folders.",
                        "actions": [{"type": "search_files", "query": suffix, "sort": "latest", "limit": 20}]}

        m = re.search(r"(?:find|search for|look for|locate)\s+(?:my\s+)?(.+?)(?:\s+files?)?$", q)
        if m:
            term = m.group(1).strip()
            term = re.sub(r"^(?:files?\s+(?:related\s+to|about)|related\s+to|about)\s+", "", term)
            if term and term not in {"files", "file"}:
                return {"summary": f"Searching indexed folders for {term}.",
                        "actions": [{"type": "search_files", "query": term, "limit": 20}]}
        return None

    def router_context(self) -> "router.RouterContext":
        # installed_application_candidates is looked up on this module at call time so tests can patch it.
        return router.RouterContext(
            services=load_services, commands=self.commands,
            app_candidates=lambda name: installed_application_candidates(name, limit=8),
            user_aliases=load_app_aliases,
            index_has=lambda name: self.index.has_name(name, self.roots),
            clipboard=self.clipboard or (lambda: ""),
            legacy=Agent._direct_plan)

    def route_local(self, text: str) -> dict | None:
        """Deterministic classification. Never calls the LLM."""
        try:
            return router.route(text, self.router_context())
        except Exception:
            log.exception("Local routing failed; falling back to the model")
            return None

    async def plan(self, text: str, trace: RequestTrace | None = None, local_first: bool = True) -> dict:
        started = time.perf_counter()
        local = self.route_local(text) if local_first else None
        if trace is not None:
            trace.classify_ms += (time.perf_counter() - started) * 1000
        if local is not None:
            self._remember("user", text)
            self._remember("assistant", local.get("summary", ""))
            if trace is not None:
                trace.intent, trace.route = local.get("intent", ""), "local"
            return local

        # Everything below needs the model. Collect local hints so it never has to guess paths or apps.
        launch = re.fullmatch(
            r"(?:please\s+)?(?:open|launch|start|run)\s+(?:the\s+)?"
            r"(?:(?:app|application|game)\s+(?:called|named)\s+)?"
            r"(.+?)(?:\s+(?:app|application|game))?", text.strip(), re.I)
        explicit_file = bool(re.search(r"\b(file|folder|directory|document|pdf|resume|certificate)\b", text, re.I))
        app_candidates: list[dict] = []
        entity = ""
        if launch and not explicit_file:
            entity = launch.group(1).strip().strip('"\'')
            try:
                app_candidates = installed_application_candidates(entity, limit=8)
            except Exception:
                app_candidates = []

        tokens = [t.strip("\"'.,!?()[]{}") for t in text.split()
                  if len(t.strip("\"'.,!?()[]{}")) >= 2]
        candidates, seen = [], set()
        # Search the configured roots only; never leak stale/out-of-scope paths into the LLM prompt.
        search_terms = [entity] if entity else tokens[-6:]
        for token in search_terms:
            if not token:
                continue
            for item in self.index.search(token, 12, roots=self.roots, include_dirs=True):
                if item["path"] not in seen:
                    candidates.append(item)
                    seen.add(item["path"])
                if len(candidates) >= 40:
                    break
            if len(candidates) >= 40:
                break

        recent = self.memory.context(16) if self.memory else self.history[-16:]
        context = {
            "approved_roots": self.roots,
            "grid": {"rows": self.rows, "columns": self.columns},
            "current_directory": str(Path.cwd()),
            "recent_conversation": recent,
            "matching_indexed_entries": [{k: x.get(k) for k in ("name", "path", "ext", "is_dir", "mtime")}
                                          for x in candidates],
            "installed_application_candidates": app_candidates,
            "registered_services": list(load_services().keys()),
            "custom_commands": [{"name": c.name, "description": c.description, "args": c.args, "aliases": c.aliases}
                                for c in (self.commands.commands.values() if self.commands else [])][:40],
            "powershell": "Windows PowerShell 5.1 on Windows",
            "windows_capability_fallback": "If no typed local action fits a user-requested Windows task, return run_powershell with a complete concise command. It will be shown for confirmation before execution."
        }
        prompt = "User request:\n" + text + "\n\nLocal context (factual hints only; verify before acting):\n" + json.dumps(context, ensure_ascii=False)
        llm_started = time.perf_counter()
        try:
            result = await self.provider.complete(SYSTEM if local_first else SYSTEM + AI_FIRST_ADDENDUM, prompt)
        finally:
            if trace is not None:
                trace.add_llm((time.perf_counter() - llm_started) * 1000)
        plan = sanitize_plan(result.parsed)
        plan["route"] = "llm"
        plan.setdefault("intent", router._label(dict(plan)).get("intent", "CLARIFICATION_REQUIRED") if plan["actions"] else "CLARIFICATION_REQUIRED")
        if trace is not None:
            trace.intent = plan["intent"]
        self._remember("user", text)
        self._remember("assistant", str(plan.get("summary", "Action plan created.")))
        return plan

    def _remember(self, role: str, content: str) -> None:
        self.history.append({"role": role, "content": str(content)[:3000]})
        self.history = self.history[-24:]
        if self.memory and content:
            self.memory.add(role, content)

