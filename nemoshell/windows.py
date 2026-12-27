from __future__ import annotations

import os
import shutil
import subprocess
import sys
from pathlib import Path

from nemoshell.security import is_within_roots

APP_ALIASES = {
    "code": "vscode", "vs code": "vscode", "visual studio code": "vscode",
    "google chrome": "chrome", "microsoft edge": "edge", "file explorer": "explorer",
    "windows terminal": "terminal", "brave browser": "brave",
}

APP_FILES = {
    "vscode": ["Code.exe"], "chrome": ["chrome.exe"], "edge": ["msedge.exe"],
    "brave": ["brave.exe"], "firefox": ["firefox.exe"], "terminal": ["WindowsTerminal.exe", "wt.exe"],
    "notepad": ["notepad.exe"], "explorer": ["explorer.exe"], "powershell": ["powershell.exe"],
    "taskmgr": ["Taskmgr.exe"], "devmgmt": ["mmc.exe"], "calc": ["calc.exe"], "paint": ["mspaint.exe"],
    "cmd": ["cmd.exe"], "control": ["control.exe"], "snipping": ["SnippingTool.exe"],
}
SYSTEM_APPS = {"explorer", "notepad", "powershell", "taskmgr", "devmgmt", "calc", "paint", "cmd", "control", "snipping"}


def open_path(path: str) -> None:
    p = Path(path).expanduser()
    if not p.exists():
        raise FileNotFoundError(str(p))
    if os.name == "nt":
        os.startfile(str(p))  # type: ignore[attr-defined]
    elif sys.platform == "darwin":
        subprocess.Popen(["open", str(p)])
    else:
        subprocess.Popen(["xdg-open", str(p)])


def reveal_path(path: str) -> None:
    """Show a file selected in its folder (Explorer); other platforms open the parent folder."""
    p = Path(path).expanduser()
    if not p.exists():
        raise FileNotFoundError(str(p))
    if os.name == "nt":
        subprocess.Popen(["explorer.exe", f"/select,{p}"])
    else:
        open_path(str(p.parent))


def _registry_app_path(executable: str) -> str | None:
    if os.name != "nt":
        return None
    try:
        import winreg
        for hive in (winreg.HKEY_CURRENT_USER, winreg.HKEY_LOCAL_MACHINE):
            for view in (getattr(winreg, "KEY_WOW64_64KEY", 0), getattr(winreg, "KEY_WOW64_32KEY", 0)):
                key_path = rf"SOFTWARE\Microsoft\Windows\CurrentVersion\App Paths\{executable}"
                try:
                    with winreg.OpenKey(hive, key_path, 0, winreg.KEY_READ | view) as key:
                        value, _ = winreg.QueryValueEx(key, None)
                        candidate = Path(value.strip('"'))
                        if candidate.is_file():
                            return str(candidate)
                except OSError:
                    pass
    except ImportError:
        pass
    return None


def discover_app(app: str) -> list[str] | None:
    """Resolve an application through PATH, App Paths registry and standard install locations."""
    key = APP_ALIASES.get(app.strip().casefold(), app.strip().casefold())
    if key not in APP_FILES:
        return shutil.which(app)
    if key in SYSTEM_APPS:
        return APP_FILES[key][0]

    for filename in APP_FILES[key]:
        located = shutil.which(filename)
        if located:
            return located
        registered = _registry_app_path(filename)
        if registered:
            return registered

    if os.name == "nt":
        local = Path(os.environ.get("LOCALAPPDATA", ""))
        pf = Path(os.environ.get("ProgramFiles", r"C:\Program Files"))
        pf86 = Path(os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)"))
        candidates = {
            "vscode": [local / "Programs/Microsoft VS Code/Code.exe", pf / "Microsoft VS Code/Code.exe", pf86 / "Microsoft VS Code/Code.exe"],
            "chrome": [pf / "Google/Chrome/Application/chrome.exe", pf86 / "Google/Chrome/Application/chrome.exe"],
            "edge": [pf / "Microsoft/Edge/Application/msedge.exe", pf86 / "Microsoft/Edge/Application/msedge.exe"],
            "brave": [pf / "BraveSoftware/Brave-Browser/Application/brave.exe", pf86 / "BraveSoftware/Brave-Browser/Application/brave.exe"],
            "firefox": [pf / "Mozilla Firefox/firefox.exe", pf86 / "Mozilla Firefox/firefox.exe"],
            "terminal": [local / "Microsoft/WindowsApps/wt.exe"],
        }
        for candidate in candidates.get(key, []):
            if candidate.is_file():
                return str(candidate)

        # Start-menu shortcuts cover per-user and machine-wide installs not in PATH.
        start_menu_roots = [
            Path(os.environ.get("APPDATA", "")) / "Microsoft/Windows/Start Menu/Programs",
            Path(os.environ.get("ProgramData", r"C:\ProgramData")) / "Microsoft/Windows/Start Menu/Programs",
        ]
        labels = {"vscode": ("visual studio code",), "chrome": ("google chrome",),
                  "edge": ("microsoft edge",), "brave": ("brave",), "firefox": ("firefox",),
                  "terminal": ("terminal",)}.get(key, ())
        for start_root in start_menu_roots:
            if start_root.is_dir():
                try:
                    for shortcut in start_root.rglob("*.lnk"):
                        if any(label in shortcut.stem.casefold() for label in labels):
                            return str(shortcut)
                except OSError:
                    pass
    return None


def open_app(app: str, target_path: str | None = None) -> str:
    key = APP_ALIASES.get(app.strip().casefold(), app.strip().casefold())
    if not key:
        raise ValueError("No application name was provided.")
    message = f"Launched {app.strip()}" + (f" with {target_path}" if target_path else "") + "."
    if os.name == "nt":
        if key == "devmgmt":
            subprocess.Popen(["mmc.exe", "devmgmt.msc"], shell=False, close_fds=True)
            return message
        if key == "settings":
            os.startfile("ms-settings:")  # type: ignore[attr-defined]
            return message
        executable = discover_app(key)
        if not executable:
            raise FileNotFoundError(
                f"Could not locate {app}. Check whether it is installed; NemoShell searched PATH, App Paths and standard install locations."
            )
        target = None
        if target_path:
            target = Path(target_path).expanduser()
            if not target.exists():
                raise FileNotFoundError(f"Target path does not exist: {target}")
        if executable.lower().endswith(".lnk"):
            if target:
                os.startfile(executable, "open", str(target))  # type: ignore[attr-defined]
            else:
                os.startfile(executable)  # type: ignore[attr-defined]
            return message
        command = [executable]
        if target:
            command.append(str(target))
        subprocess.Popen(command, shell=False, close_fds=True)
        return message

    commands = {"vscode": "code", "notepad": "gedit", "terminal": "x-terminal-emulator",
                "chrome": "google-chrome", "firefox": "firefox", "brave": "brave", "edge": "microsoft-edge"}
    executable = shutil.which(commands.get(key, key))
    if not executable:
        raise FileNotFoundError(f"Could not find application: {app}")
    command = [executable]
    if target_path:
        target = Path(target_path).expanduser()
        if not target.exists():
            raise FileNotFoundError(str(target))
        command.append(str(target))
    subprocess.Popen(command, shell=False, close_fds=True)
    return message


def run_script(script: str, args: list[str], roots: list[str], timeout: int = 120) -> tuple[str, str, int]:
    p = Path(script).expanduser().resolve()
    if not p.exists() or not p.is_file():
        raise FileNotFoundError(str(p))
    if p.suffix.lower() not in {".py", ".ps1", ".bat", ".cmd"}:
        raise ValueError("Only .py, .ps1, .bat and .cmd scripts are supported.")
    if not is_within_roots(p, roots):
        raise PermissionError("Script is outside the indexed/approved folders.")
    if p.suffix.lower() == ".py":
        command = [sys.executable, str(p), *args]
    elif p.suffix.lower() == ".ps1":
        command = ["powershell.exe", "-NoProfile", "-ExecutionPolicy", "RemoteSigned", "-File", str(p), *args]
    else:
        command = ["cmd.exe", "/c", str(p), *args]
    result = subprocess.run(command, cwd=str(p.parent), capture_output=True, text=True,
                            timeout=timeout, shell=False, errors="replace")
    return result.stdout[-20000:], result.stderr[-20000:], result.returncode


def close_app(target: str) -> int:
    if os.name != "nt":
        raise OSError("Window closing is currently supported on Windows only.")
    import ctypes
    from ctypes import wintypes
    user32 = ctypes.windll.user32
    matches = []
    callback_type = ctypes.WINFUNCTYPE(ctypes.c_bool, wintypes.HWND, wintypes.LPARAM)
    def callback(hwnd, _):
        if user32.IsWindowVisible(hwnd):
            length = user32.GetWindowTextLengthW(hwnd)
            buf = ctypes.create_unicode_buffer(length + 1)
            user32.GetWindowTextW(hwnd, buf, length + 1)
            if target.casefold() in buf.value.casefold():
                matches.append(hwnd)
        return True
    user32.EnumWindows(callback_type(callback), 0)
    for hwnd in matches:
        user32.PostMessageW(hwnd, 0x0010, 0, 0)
    return len(matches)


def arrange_window(target: str, row: int, column: int, rows: int, columns: int) -> None:
    if os.name != "nt":
        raise OSError("Window positioning is currently supported on Windows only.")
    if not (1 <= row <= rows and 1 <= column <= columns):
        raise ValueError(f"Grid coordinates must be within rows 1-{rows}, columns 1-{columns}.")
    import ctypes
    from ctypes import wintypes
    user32 = ctypes.windll.user32
    class RECT(ctypes.Structure):
        _fields_ = [("left", wintypes.LONG), ("top", wintypes.LONG), ("right", wintypes.LONG), ("bottom", wintypes.LONG)]
    rect = RECT()
    if not user32.SystemParametersInfoW(0x0030, 0, ctypes.byref(rect), 0):
        raise OSError("Could not read the monitor work area.")
    width, height = rect.right - rect.left, rect.bottom - rect.top
    left = rect.left + round((column - 1) * width / columns)
    top = rect.top + round((row - 1) * height / rows)
    right = rect.left + round(column * width / columns)
    bottom = rect.top + round(row * height / rows)
    found = []
    callback_type = ctypes.WINFUNCTYPE(ctypes.c_bool, wintypes.HWND, wintypes.LPARAM)
    def callback(hwnd, _):
        if user32.IsWindowVisible(hwnd):
            n = user32.GetWindowTextLengthW(hwnd)
            buf = ctypes.create_unicode_buffer(n + 1)
            user32.GetWindowTextW(hwnd, buf, n + 1)
            if target.casefold() in buf.value.casefold():
                found.append(hwnd)
        return True
    user32.EnumWindows(callback_type(callback), 0)
    if not found:
        raise RuntimeError(f"No visible window found matching '{target}'.")
    hwnd = found[0]
    user32.ShowWindow(hwnd, 9)
    if not user32.SetWindowPos(hwnd, 0, left, top, right-left, bottom-top, 0x0040):
        raise RuntimeError("Windows could not position the requested window.")


def windows_operation(operation: str, **kwargs) -> str:
    """Execute a small, explicit set of local Windows operations."""
    from nemoshell import sysinfo
    if operation == "list_processes":
        return sysinfo.list_processes()
    if operation == "top_processes":
        return sysinfo.top_processes(str(kwargs.get("by", "cpu")), int(kwargs.get("count", 10)))
    if operation in {"cpu_info", "gpu_info", "memory_info", "battery_status", "system_status"}:
        parts = {"cpu_info": ["cpu"], "gpu_info": ["gpu"], "memory_info": ["ram"],
                 "battery_status": ["battery"]}.get(operation) or [p for p in kwargs.get("parts", ["cpu", "ram", "gpu"])
                                                                   if p in {"cpu", "ram", "gpu", "disk", "battery"}]
        result = sysinfo.collect(parts)
        if not result.success:
            raise RuntimeError(result.message)
        return result.message
    if operation == "system_info":
        import platform
        lines = [f"OS: {platform.platform()}", f"Computer: {platform.node()}",
                 f"Architecture: {platform.machine()}", f"Python: {sys.version.split()[0]}"]
        try:
            import psutil
            lines.append(f"CPU logical cores: {psutil.cpu_count(logical=True)}")
            lines.append(f"RAM: {psutil.virtual_memory().total / (1024**3):.1f} GB")
        except ImportError:
            pass
        if os.name == "nt":
            result = subprocess.run(["cmd.exe", "/c", "ver"], capture_output=True, text=True,
                                    timeout=10, shell=False, errors="replace")
            if result.stdout.strip():
                lines.append(result.stdout.strip())
        return "\n".join(lines)
    if operation == "network_info":
        import socket
        host = socket.gethostname()
        try:
            addresses = sorted({item[4][0] for item in socket.getaddrinfo(host, None)
                                if item[0] in (socket.AF_INET, socket.AF_INET6)})
        except OSError:
            addresses = []
        return f"Computer: {host}\nIP addresses: {', '.join(addresses) if addresses else 'not available'}"
    if operation == "list_ports":
        try:
            import psutil
            rows = []
            for conn in psutil.net_connections(kind="inet"):
                if conn.status == psutil.CONN_LISTEN and conn.laddr:
                    rows.append(f"{conn.laddr.ip}:{conn.laddr.port}  PID={conn.pid or 'unknown'}")
            return "Listening TCP/UDP endpoints:\n" + "\n".join(sorted(set(rows))[:200])
        except (ImportError, OSError) as exc:
            raise RuntimeError(f"Could not inspect listening ports: {exc}") from exc
    if operation == "process_on_port":
        return sysinfo.process_on_port(int(kwargs.get("port", 0)))
    if operation == "disk_space":
        return sysinfo.disk_section(kwargs.get("drive"))
    if operation == "tool_version":
        return sysinfo.tool_version(str(kwargs.get("tool", "")))
    if operation == "installed_software":
        return sysinfo.installed_software(str(kwargs.get("filter", "")))
    if operation == "windows_service_status":
        return sysinfo.windows_service_status(str(kwargs.get("name", "")))
    if operation == "temp_cleanup_preview":
        return sysinfo.temp_cleanup_preview()
    if operation == "terminate_process":
        pid = kwargs.get("pid")
        port = kwargs.get("port")
        return sysinfo.terminate_processes(pid=int(pid) if pid is not None else None,
                                           name=str(kwargs["name"]) if kwargs.get("name") else None,
                                           port=int(port) if port is not None else None)
    if operation == "create_folder":
        parent = Path(str(kwargs.get("parent", ""))).expanduser()
        name = str(kwargs.get("name", ""))
        if not name or Path(name).name != name or name in {".", ".."}:
            raise ValueError("Invalid folder name")
        target = parent / name
        target.mkdir(parents=False, exist_ok=False)
        return f"Created folder: {target}"
    if operation in {"copy_file", "move_file"}:
        source = Path(str(kwargs.get("source", ""))).expanduser()
        destination = Path(str(kwargs.get("destination", ""))).expanduser()
        if not source.exists() or not destination.parent.is_dir():
            raise FileNotFoundError("Source or destination parent does not exist")
        if destination.exists():
            raise FileExistsError(f"Destination already exists: {destination}")
        if operation == "copy_file":
            if source.is_dir():
                shutil.copytree(source, destination)
            else:
                shutil.copy2(source, destination)
            return f"Copied {source} to {destination}"
        shutil.move(str(source), str(destination))
        return f"Moved {source} to {destination}"
    if operation == "delete_path":
        target = Path(str(kwargs.get("path", ""))).expanduser()
        if not target.exists():
            raise FileNotFoundError(str(target))
        if target.is_dir():
            shutil.rmtree(target)
        else:
            target.unlink()
        return f"Deleted: {target}"
    raise ValueError(f"Unsupported Windows operation: {operation}")

def run_powershell(command: str, timeout: int = 120) -> tuple[str, str, int]:
    """Run a reviewed PowerShell command with bounded in-memory output capture.

    The GUI must obtain explicit confirmation before this function is called.
    Output is spooled to temporary files so a command that emits millions of rows
    cannot consume the assistant's RAM. Only the tail is returned to the chat.
    """
    if os.name != "nt":
        raise OSError("PowerShell execution is available on Windows only.")
    if not isinstance(command, str) or not command.strip():
        raise ValueError("PowerShell command is empty.")
    import tempfile
    with tempfile.TemporaryFile(mode="w+b") as stdout_file, tempfile.TemporaryFile(mode="w+b") as stderr_file:
        result = subprocess.run(
            ["powershell.exe", "-NoLogo", "-NoProfile", "-NonInteractive", "-Command", command],
            stdout=stdout_file, stderr=stderr_file, timeout=max(1, min(int(timeout), 300)),
            shell=False, cwd=str(Path.home()),
        )
        def tail(handle, limit: int = 20000) -> str:
            handle.seek(0, os.SEEK_END)
            size = handle.tell()
            handle.seek(max(0, size - limit), os.SEEK_SET)
            return handle.read(limit).decode("utf-8", errors="replace")
        return tail(stdout_file), tail(stderr_file), result.returncode
