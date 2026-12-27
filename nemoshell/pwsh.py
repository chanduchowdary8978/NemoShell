"""PowerShell 5.1 execution layer and result parsing.

The command text is written to a private temporary .ps1 file and run with `powershell.exe -File`, so no
quoting or command-line construction is involved. stdout and stderr go to separate spool files (bounded),
the exit code and duration are recorded, and a running command can be cancelled or timed out; the whole
process tree is then ended.
"""
from __future__ import annotations

import json
import os
import subprocess
import tempfile
import threading
import time
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Callable

MAX_CAPTURE = 8 * 1024 * 1024       # bytes kept per stream
MAX_RESULT_FILES = 20000
DEFAULT_TIMEOUT = 60
MAX_TIMEOUT = 300

# Wrapper around the model's command: UTF-8 output, no progress bars, a meaningful exit code.
# Execution contract (Windows PowerShell 5.1):
#   * exit N / a native command's $LASTEXITCODE (nonzero)  -> that exit code
#   * unhandled terminating error (throw, -ErrorAction Stop) -> message on stderr, exit 1
#   * non-terminating error written to the error stream (Write-Error, a failing cmdlet) -> output is kept, exit 1
#   * errors silenced by the command itself (-ErrorAction SilentlyContinue/Ignore) -> not an error, exit 0
# stdout and stderr stay separate; the exit code is the real process exit code.
_PRELUDE = (
    "$ErrorActionPreference = 'Continue'\r\n"
    "$ProgressPreference = 'SilentlyContinue'\r\n"
    "try { [Console]::OutputEncoding = [System.Text.Encoding]::UTF8; $OutputEncoding = [System.Text.Encoding]::UTF8 } catch {}\r\n"
    "$global:LASTEXITCODE = 0\r\n"
    "$__ev = $null\r\n"
    "try {\r\n"
    "& {\r\n"
    "[CmdletBinding()] param()\r\n"
)
_POSTLUDE = (
    "\r\n} -ErrorVariable __ev\r\n"
    "} catch {\r\n"
    "  try { [Console]::Error.WriteLine((($_ | Out-String).TrimEnd())) } catch {}\r\n"
    "  exit 1\r\n"
    "}\r\n"
    "if ($LASTEXITCODE -is [int] -and $LASTEXITCODE -ne 0) { exit $LASTEXITCODE }\r\n"
    "if ($__ev -and @($__ev).Count -gt 0) { exit 1 }\r\n"
    "exit 0\r\n"
)


@dataclass
class PsResult:
    stdout: str = ""
    stderr: str = ""
    exit_code: int | None = None
    duration_ms: float = 0.0
    timed_out: bool = False
    cancelled: bool = False
    truncated: bool = False
    error: str = ""

    @property
    def ok(self) -> bool:
        return self.exit_code == 0 and not self.timed_out and not self.cancelled and not self.error


def default_argv(script_path: str) -> list[str]:
    return ["powershell.exe", "-NoLogo", "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass",
            "-File", script_path]


class PowerShellRunner:
    """argv_factory(script_path) -> argv is injectable so tests can exercise the process handling anywhere."""

    def __init__(self, argv_factory: Callable[[str], list[str]] | None = None, wrap: bool = True):
        self.argv_factory = argv_factory or default_argv
        self.wrap = wrap

    def run(self, command: str, timeout: float = DEFAULT_TIMEOUT, cancel: threading.Event | None = None,
            cwd: str | None = None) -> PsResult:
        if not isinstance(command, str) or not command.strip():
            return PsResult(error="PowerShell command is empty.")
        if self.argv_factory is default_argv and os.name != "nt":
            return PsResult(error="PowerShell execution is available on Windows only.")
        timeout = max(1.0, min(float(timeout), MAX_TIMEOUT))
        started = time.perf_counter()
        with tempfile.TemporaryDirectory(prefix="nemoshell-ps-") as tmp:
            script = Path(tmp) / "command.ps1"
            body = (_PRELUDE + command + _POSTLUDE) if self.wrap else command
            script.write_bytes(b"\xef\xbb\xbf" + body.encode("utf-8"))  # BOM: Windows PowerShell 5.1 reads UTF-8 with it
            out_path, err_path = Path(tmp) / "out.bin", Path(tmp) / "err.bin"
            creation = getattr(subprocess, "CREATE_NO_WINDOW", 0)
            result = PsResult()
            with open(out_path, "wb") as out_f, open(err_path, "wb") as err_f:
                try:
                    proc = subprocess.Popen(self.argv_factory(str(script)), stdin=subprocess.DEVNULL, stdout=out_f,
                                            stderr=err_f, shell=False, cwd=cwd or str(Path.home()),
                                            creationflags=creation)
                except OSError as exc:
                    return PsResult(error=f"Could not start PowerShell: {exc}",
                                    duration_ms=(time.perf_counter() - started) * 1000)
                deadline = time.monotonic() + timeout
                while proc.poll() is None:
                    if cancel is not None and cancel.is_set():
                        result.cancelled = True
                        break
                    if time.monotonic() >= deadline:
                        result.timed_out = True
                        break
                    time.sleep(0.03)
                if result.cancelled or result.timed_out:
                    _kill_tree(proc)
                result.exit_code = proc.poll()
            result.stdout, t1 = _read_capped(out_path)
            result.stderr, t2 = _read_capped(err_path)
            result.truncated = t1 or t2
        result.duration_ms = (time.perf_counter() - started) * 1000
        return result


def _read_capped(path: Path) -> tuple[str, bool]:
    size = path.stat().st_size if path.exists() else 0
    with open(path, "rb") as fh:
        data = fh.read(MAX_CAPTURE)
    text = data.decode("utf-8", errors="replace").lstrip("\ufeff")
    return text, size > MAX_CAPTURE


def _kill_tree(proc: subprocess.Popen) -> None:
    try:
        import psutil
        parent = psutil.Process(proc.pid)
        children = parent.children(recursive=True)
        for child in children:
            try:
                child.kill()
            except psutil.Error:
                pass
        parent.kill()
    except Exception:  # noqa: BLE001
        try:
            proc.kill()
        except OSError:
            pass
    try:
        proc.wait(5)
    except Exception:  # noqa: BLE001
        pass


# ------------------------------------------------------------------ result handling
def format_result(res: PsResult) -> str:
    """Human-readable text that states exactly what happened. Nothing is invented."""
    if res.error:
        return res.error
    parts = []
    if res.timed_out:
        parts.append("The command was stopped because it exceeded its time limit.")
    if res.cancelled:
        parts.append("The command was cancelled.")
    out = res.stdout.rstrip()
    if out:
        parts.append(out)
    err = res.stderr.strip()
    if err:
        parts.append("stderr:\n" + err)
    if res.truncated:
        parts.append("(output truncated)")
    if not out and not err and res.ok:
        parts.append("The command completed with no output.")
    parts.append(f"exit code {res.exit_code if res.exit_code is not None else 'n/a'} · {res.duration_ms / 1000:.2f} s")
    return "\n".join(parts)


def _candidate_paths(stdout: str) -> list[str]:
    stripped = stdout.strip()
    if stripped[:1] in "[{":
        try:
            data = json.loads(stripped)
        except ValueError:
            data = None
        if data is not None:
            rows = data if isinstance(data, list) else [data]
            found = []
            for row in rows:
                if isinstance(row, str):
                    found.append(row)
                elif isinstance(row, dict):
                    for key in ("FullName", "fullname", "Path", "path", "PSPath", "Name"):
                        if isinstance(row.get(key), str):
                            found.append(row[key].replace("Microsoft.PowerShell.Core\\FileSystem::", ""))
                            break
            return found
    return [line.strip().strip('"') for line in stdout.splitlines() if line.strip()]


def parse_paths(stdout: str, want: str = "any", limit: int = MAX_RESULT_FILES) -> tuple[list[dict], int, int]:
    """Turn command output into verified items.

    Metadata (size, modified time, type) always comes from the local filesystem, never from the model.
    Returns (items, total_candidates, skipped). Lines that are not existing absolute paths are skipped.
    """
    items: list[dict] = []
    seen: set[str] = set()
    candidates = _candidate_paths(stdout)
    skipped = 0
    for raw in candidates:
        if len(items) >= limit:
            break
        try:
            p = Path(raw)
            if not p.is_absolute() or raw in seen:
                skipped += 1
                continue
            st = p.stat()
        except (OSError, ValueError):
            skipped += 1
            continue
        is_dir = p.is_dir()
        if (want == "files" and is_dir) or (want == "folders" and not is_dir):
            skipped += 1
            continue
        seen.add(raw)
        items.append({"path": str(p), "name": p.name or str(p), "is_dir": is_dir, "size": 0 if is_dir else st.st_size,
                      "modified": datetime.fromtimestamp(st.st_mtime).strftime("%Y-%m-%d %H:%M"), "mtime": st.st_mtime})
    return items, len(candidates), skipped
