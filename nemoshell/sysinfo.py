"""Local system inspection. No LLM, no PowerShell unless a documented fallback is needed.

Every section is collected independently: if the GPU query fails, CPU and RAM are still
reported and the failure is added as a warning instead of failing the whole request.
"""
from __future__ import annotations

import ctypes
import os
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path
from typing import Callable

from nemoshell.result import CapabilityResult

GB = 1024 ** 3

# Tool -> argv for "what version is installed". Fixed allow-list; never built from user text.
TOOL_VERSION_COMMANDS: dict[str, list[str]] = {
    "python": ["python", "--version"], "pip": ["pip", "--version"], "node": ["node", "--version"],
    "npm": ["npm", "--version"], "git": ["git", "--version"], "docker": ["docker", "--version"],
    "java": ["java", "-version"], "dotnet": ["dotnet", "--version"], "wsl": ["wsl", "--version"],
    "cuda": ["nvcc", "--version"], "go": ["go", "version"], "rust": ["rustc", "--version"],
    "cargo": ["cargo", "--version"], "uv": ["uv", "--version"], "pwsh": ["pwsh", "--version"],
}

# Fixed, read-only PowerShell templates. They run without a confirmation prompt because
# no part of the command comes from the user or an LLM except validated parameters.
POWERSHELL_TEMPLATES: dict[str, str] = {
    "event_errors": ("Get-WinEvent -FilterHashtable @{{LogName='{log}'; Level=1,2,3}} -MaxEvents {count} "
                     "| Select-Object TimeCreated,Id,LevelDisplayName,ProviderName,"
                     "@{{n='Message';e={{($_.Message -split \"`n\")[0]}}}} | Format-Table -AutoSize -Wrap | Out-String -Width 200"),
    "scheduled_tasks": ("Get-ScheduledTask | Where-Object {{ $_.State -ne 'Disabled' }} "
                        "| Select-Object -First {count} TaskName,State,TaskPath | Format-Table -AutoSize | Out-String -Width 200"),
    "registry_query": "Get-ItemProperty -LiteralPath '{path}' | Format-List | Out-String -Width 200",
}
_REGISTRY_PATH = re.compile(r"^(?:HKLM|HKCU|HKCR|HKU|HKCC|HKEY_[A-Z_]+):?\\[\w .\-{}()\\]+$", re.I)


def build_powershell_template(name: str, params: dict) -> str:
    """Return the final command for a known template or raise ValueError."""
    if name not in POWERSHELL_TEMPLATES:
        raise ValueError(f"Unknown PowerShell template: {name}")
    if name == "event_errors":
        log = str(params.get("log", "System"))
        if log not in {"System", "Application", "Security", "Setup"} or log == "Security":
            raise ValueError("Event log must be System, Application or Setup.")
        count = max(1, min(int(params.get("count", 20)), 100))
        return POWERSHELL_TEMPLATES[name].format(log=log, count=count)
    if name == "scheduled_tasks":
        return POWERSHELL_TEMPLATES[name].format(count=max(1, min(int(params.get("count", 50)), 200)))
    path = str(params.get("path", "")).strip().strip("'\"")
    if not _REGISTRY_PATH.match(path):
        raise ValueError("Registry path must start with HKLM, HKCU, HKCR, HKU or HKCC and use plain key characters.")
    path = re.sub(r"^(HKLM|HKCU|HKCR|HKU|HKCC):?\\", lambda m: m.group(1).upper() + ":\\", path, flags=re.I)
    return POWERSHELL_TEMPLATES[name].format(path=path.replace("'", "''"))


def _decode(raw: bytes) -> str:
    if b"\x00" in raw[:200]:  # wsl.exe emits UTF-16
        return raw.decode("utf-16-le", errors="replace").replace("\ufeff", "")
    return raw.decode("utf-8", errors="replace")


# ------------------------------------------------------------------ sections
def cpu_section() -> str:
    try:
        import psutil
        percent = psutil.cpu_percent(interval=0.2)
        cores = f"{psutil.cpu_count(logical=False) or '?'} cores / {psutil.cpu_count(logical=True)} threads"
        text = f"CPU: {percent:.0f}% in use ({cores})"
        try:
            freq = psutil.cpu_freq()
            if freq and freq.current:
                text += f", {freq.current / 1000:.2f} GHz"
        except Exception:
            pass
        return text
    except Exception as exc:
        if os.name != "nt":
            raise RuntimeError(f"psutil unavailable: {exc}") from exc
    # Windows fallback when psutil is missing or broken.
    out = _run(["powershell.exe", "-NoLogo", "-NoProfile", "-NonInteractive", "-Command",
                "(Get-CimInstance Win32_Processor | Measure-Object -Property LoadPercentage -Average).Average"], timeout=15)
    return f"CPU: {float(out.strip()):.0f}% in use (via Windows CIM)"


class _MemoryStatus(ctypes.Structure):
    _fields_ = [("dwLength", ctypes.c_ulong), ("dwMemoryLoad", ctypes.c_ulong),
                ("ullTotalPhys", ctypes.c_ulonglong), ("ullAvailPhys", ctypes.c_ulonglong),
                ("ullTotalPageFile", ctypes.c_ulonglong), ("ullAvailPageFile", ctypes.c_ulonglong),
                ("ullTotalVirtual", ctypes.c_ulonglong), ("ullAvailVirtual", ctypes.c_ulonglong),
                ("sullAvailExtendedVirtual", ctypes.c_ulonglong)]


def ram_section() -> str:
    try:
        import psutil
        mem = psutil.virtual_memory()
        return (f"RAM: {mem.percent:.0f}% used — {mem.used / GB:.1f} of {mem.total / GB:.1f} GB "
                f"({mem.available / GB:.1f} GB available)")
    except Exception:
        if os.name != "nt":
            raise
    status = _MemoryStatus()
    status.dwLength = ctypes.sizeof(_MemoryStatus)
    if not ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(status)):  # type: ignore[attr-defined]
        raise OSError("GlobalMemoryStatusEx failed")
    used = status.ullTotalPhys - status.ullAvailPhys
    return (f"RAM: {status.dwMemoryLoad}% used — {used / GB:.1f} of {status.ullTotalPhys / GB:.1f} GB "
            f"({status.ullAvailPhys / GB:.1f} GB available)")


def gpu_section() -> str:
    exe = shutil.which("nvidia-smi")
    if not exe and os.name == "nt":
        fallback = Path(os.environ.get("SystemRoot", r"C:\Windows")) / "System32" / "nvidia-smi.exe"
        exe = str(fallback) if fallback.is_file() else None
    if exe:
        out = _run([exe, "--query-gpu=name,utilization.gpu,memory.used,memory.total,temperature.gpu",
                    "--format=csv,noheader,nounits"], timeout=8)
        lines = []
        for row in out.strip().splitlines():
            parts = [p.strip() for p in row.split(",")]
            if len(parts) >= 5:
                name, util, used, total, temp = parts[:5]
                lines.append(f"GPU: {name} — {util}% load, VRAM {used}/{total} MiB, {temp}°C")
        if lines:
            return "\n".join(lines)
        raise RuntimeError("nvidia-smi returned no GPU rows")
    if os.name == "nt":
        out = _run(["powershell.exe", "-NoLogo", "-NoProfile", "-NonInteractive", "-Command",
                    "Get-CimInstance Win32_VideoController | ForEach-Object { $_.Name }"], timeout=15)
        names = [n.strip() for n in out.splitlines() if n.strip()]
        if names:
            return "GPU: " + "; ".join(names) + " (live utilization needs an NVIDIA driver with nvidia-smi)"
    raise RuntimeError("nvidia-smi was not found, so GPU load and VRAM cannot be read")


def disk_section(drive: str | None = None) -> str:
    if os.name == "nt":
        roots = [f"{chr(c)}:\\" for c in range(ord("A"), ord("Z") + 1) if os.path.exists(f"{chr(c)}:\\")]
    else:
        roots = ["/"]
    if drive:
        letter = drive.strip().rstrip(":\\/").upper()
        roots = [r for r in roots if r.upper().startswith(letter)] if os.name == "nt" else roots
        if not roots:
            raise FileNotFoundError(f"Drive {letter}: is not available.")
    lines = []
    for root in roots:
        try:
            usage = shutil.disk_usage(root)
            lines.append(f"{root}  free={usage.free / GB:.1f} GB  total={usage.total / GB:.1f} GB  "
                         f"({100 * usage.used / usage.total:.0f}% used)")
        except OSError as exc:
            lines.append(f"{root}  unavailable ({exc})")
    return "\n".join(lines)


def battery_section() -> str:
    import psutil
    battery = psutil.sensors_battery()
    if battery is None:
        return "Battery: none detected"
    state = "charging" if battery.power_plugged else "on battery"
    return f"Battery: {battery.percent:.0f}% ({state})"


SECTIONS: dict[str, Callable[[], str]] = {
    "cpu": cpu_section, "ram": ram_section, "gpu": gpu_section,
    "disk": disk_section, "battery": battery_section,
}


def collect(parts: list[str]) -> CapabilityResult:
    """Collect the named sections; a failing section becomes a warning, not a failure."""
    lines: list[str] = []
    warnings: list[str] = []
    data: dict[str, str] = {}
    for part in parts:
        fn = SECTIONS.get(part)
        if fn is None:
            warnings.append(f"Unknown section: {part}")
            continue
        try:
            text = fn()
            data[part] = text
            lines.append(text)
        except Exception as exc:
            warnings.append(f"{part.upper()} unavailable: {exc}")
    if not lines:
        return CapabilityResult(False, "\n".join(warnings) or "Nothing could be read.", None,
                                "; ".join(warnings), 0.0, False, warnings)
    message = "\n".join(lines)
    if warnings:
        message += "\n" + "\n".join("⚠ " + w for w in warnings)
    return CapabilityResult(True, message, data, None, 0.0, True, warnings)


# ------------------------------------------------------------------ processes and ports
def top_processes(by: str = "cpu", count: int = 10) -> str:
    import psutil
    count = max(1, min(int(count), 50))
    procs = list(psutil.process_iter(["pid", "name"]))
    for proc in procs:
        try:
            proc.cpu_percent(None)
        except psutil.Error:
            pass
    time.sleep(0.3)
    rows = []
    for proc in procs:
        try:
            with proc.oneshot():
                rows.append((proc.cpu_percent(None), proc.memory_info().rss, proc.pid, proc.info.get("name") or "?"))
        except (psutil.Error, OSError):
            continue
    rows.sort(key=lambda r: r[1] if by == "memory" else r[0], reverse=True)
    header = f"Top {count} processes by {'memory' if by == 'memory' else 'CPU'}:"
    body = [f"{pid:>7}  {name[:32]:<32} CPU {cpu:5.1f}%   RAM {rss / (1024 ** 2):8.1f} MB"
            for cpu, rss, pid, name in rows[:count]]
    return header + "\n" + "\n".join(body)


def list_processes(limit: int = 100) -> str:
    try:
        import psutil
        rows = []
        for proc in psutil.process_iter(["pid", "name"]):
            try:
                rows.append((proc.info["name"] or "?", proc.info["pid"], proc.memory_info().rss))
            except (psutil.Error, OSError):
                continue
        rows.sort(key=lambda r: r[0].casefold())
        lines = [f"{pid:>7}  {name[:40]:<40} {rss / (1024 ** 2):8.1f} MB" for name, pid, rss in rows[:limit]]
        extra = f"\n… {len(rows) - limit} more" if len(rows) > limit else ""
        return f"Running processes ({len(rows)}):\n" + "\n".join(lines) + extra
    except ImportError:
        result = subprocess.run(["tasklist", "/FO", "CSV", "/NH"], capture_output=True, text=True,
                                timeout=15, shell=False, errors="replace")
        if result.returncode != 0:
            raise RuntimeError(result.stderr.strip() or "tasklist failed")
        return "Running processes:\n" + "\n".join(result.stdout.splitlines()[:limit])


def process_on_port(port: int) -> str:
    import psutil
    port = int(port)
    if not 1 <= port <= 65535:
        raise ValueError("Port must be between 1 and 65535.")
    owners: dict[int | None, list[str]] = {}
    try:
        connections = psutil.net_connections(kind="inet")
    except (psutil.AccessDenied, OSError) as exc:
        raise RuntimeError(f"Windows refused the connection table query: {exc}") from exc
    for conn in connections:
        if conn.laddr and conn.laddr.port == port and conn.status in (psutil.CONN_LISTEN, "NONE", psutil.CONN_ESTABLISHED):
            owners.setdefault(conn.pid, []).append(f"{conn.laddr.ip}:{port} {conn.status}")
    if not owners:
        return f"Port {port} is free — nothing is listening on it."
    lines = []
    for pid, endpoints in owners.items():
        detail = "unknown process (access denied or system process)"
        if pid:
            try:
                proc = psutil.Process(pid)
                cmd = " ".join(proc.cmdline())[:160]
                detail = f"{proc.name()} (PID {pid})" + (f"\n    {cmd}" if cmd else "")
            except (psutil.Error, OSError):
                detail = f"PID {pid} (details unavailable)"
        lines.append(f"Port {port} is in use by {detail}\n    {', '.join(sorted(set(endpoints)))}")
    return "\n".join(lines)


PROTECTED_PROCESSES = {"system", "system idle process", "registry", "smss.exe", "csrss.exe", "wininit.exe",
                       "winlogon.exe", "services.exe", "lsass.exe", "svchost.exe", "dwm.exe", "explorer.exe",
                       "fontdrvhost.exe", "memory compression", "nemoshell"}


def find_processes(pid: int | None = None, name: str | None = None, port: int | None = None) -> list[dict]:
    import psutil
    found: list[dict] = []
    own = os.getpid()
    if port is not None:
        pids = {c.pid for c in psutil.net_connections(kind="inet") if c.laddr and c.laddr.port == int(port) and c.pid}
    elif pid is not None:
        pids = {int(pid)}
    else:
        pids = None
    for proc in psutil.process_iter(["pid", "name"]):
        try:
            if pids is not None and proc.pid not in pids:
                continue
            if name and (proc.info["name"] or "").casefold() not in {name.casefold(), name.casefold() + ".exe"}:
                continue
            found.append({"pid": proc.pid, "name": proc.info["name"] or "?", "self": proc.pid == own})
        except (psutil.Error, OSError):
            continue
    return found


def terminate_processes(pid: int | None = None, name: str | None = None, port: int | None = None,
                        timeout: float = 5.0) -> str:
    """Politely terminate matching processes; refuses protected and self processes."""
    import psutil
    matches = find_processes(pid=pid, name=name, port=port)
    if not matches:
        raise ProcessLookupError("No matching process was found.")
    refused: list[str] = []
    targets = []
    for m in matches:
        if m["self"] or m["pid"] <= 4 or m["name"].casefold() in PROTECTED_PROCESSES:
            refused.append(f"{m['name']} (PID {m['pid']})")
            continue
        try:
            targets.append(psutil.Process(m["pid"]))
        except psutil.Error:
            continue
    for proc in targets:
        try:
            proc.terminate()
        except psutil.Error as exc:
            refused.append(f"{proc.pid}: {exc}")
    gone, alive = psutil.wait_procs(targets, timeout=max(0.5, timeout))
    done = [str(p.pid) for p in gone]
    for proc in alive:
        try:
            proc.kill()
            done.append(str(proc.pid))
        except psutil.Error:
            refused.append(f"{proc.pid}: could not be killed")
    message = f"Terminated {len(done)} process(es): {', '.join(done) or 'none'}."
    if refused:
        message += f" Not touched: {', '.join(refused)}."
    return message


# ------------------------------------------------------------------ tools, software, services
def tool_version(tool: str) -> str:
    argv = TOOL_VERSION_COMMANDS.get(tool.casefold())
    if argv is None:
        raise ValueError(f"'{tool}' is not in the supported tool list: {', '.join(sorted(TOOL_VERSION_COMMANDS))}")
    exe = shutil.which(argv[0])
    if not exe:
        return f"{tool}: not found on PATH."
    result = subprocess.run([exe, *argv[1:]], capture_output=True, timeout=15, shell=False)
    text = (_decode(result.stdout) or _decode(result.stderr)).strip().splitlines()
    first = " | ".join(line.strip() for line in text[:3] if line.strip())
    if result.returncode != 0 and not first:
        raise RuntimeError(f"{tool} exited with code {result.returncode}")
    return f"{tool}: {first}  ({exe})"


def installed_software(name_filter: str = "", limit: int = 60) -> str:
    from nemoshell.applications import _uninstall_candidates
    names = sorted({c["name"] for c in _uninstall_candidates()}, key=str.casefold)
    if name_filter:
        needle = name_filter.casefold()
        names = [n for n in names if needle in n.casefold()]
    if os.name != "nt":
        return "Installed-software inventory reads the Windows registry and is only available on Windows."
    if not names:
        return f"No installed software matched '{name_filter}'." if name_filter else "No installed software found."
    shown = names[:limit]
    more = f"\n… {len(names) - limit} more" if len(names) > limit else ""
    return f"Installed software ({len(names)}):\n" + "\n".join(shown) + more


def windows_service_status(name: str) -> str:
    if os.name != "nt":
        return "Windows service inspection is only available on Windows."
    import psutil
    needle = name.casefold()
    rows = []
    for svc in psutil.win_service_iter():
        try:
            info = svc.as_dict()
        except (psutil.Error, OSError):
            continue
        if needle in info["name"].casefold() or needle in (info.get("display_name") or "").casefold():
            rows.append(f"{info.get('display_name') or info['name']} ({info['name']}): {info['status']}, start={info['start_type']}")
        if len(rows) >= 20:
            break
    return "\n".join(rows) if rows else f"No Windows service matched '{name}'."


def temp_cleanup_preview(time_budget: float = 15.0, cancel: Callable[[], bool] | None = None) -> str:
    """Report what a temp cleanup would touch. Deletes nothing."""
    import tempfile
    base = Path(tempfile.gettempdir())
    total = count = 0
    deadline = time.monotonic() + time_budget
    partial = False
    for current, _dirs, files in os.walk(base, onerror=lambda _: None, followlinks=False):
        for name in files:
            try:
                total += os.lstat(os.path.join(current, name)).st_size
                count += 1
            except OSError:
                continue
        if time.monotonic() > deadline or (cancel and cancel()):
            partial = True
            break
    note = " (scan stopped early; totals are partial)" if partial else ""
    return (f"Preview only — nothing was deleted.\nTemp folder: {base}\n"
            f"{count:,} files, {total / (1024 ** 2):,.1f} MB reclaimable at most{note}.")


def _run(argv: list[str], timeout: float) -> str:
    result = subprocess.run(argv, capture_output=True, timeout=timeout, shell=False)
    if result.returncode != 0:
        raise RuntimeError((_decode(result.stderr) or f"exit code {result.returncode}").strip()[:300])
    return _decode(result.stdout)
