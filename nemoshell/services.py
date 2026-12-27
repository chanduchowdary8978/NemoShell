from __future__ import annotations

import json
import os
import shutil
import subprocess
import time
import urllib.request
import webbrowser
from pathlib import Path
from platformdirs import user_config_dir, user_data_dir

APP = "NemoShell"


def registry_path() -> Path:
    return Path(user_config_dir(APP)) / "services.json"


def runtime_path() -> Path:
    return Path(user_data_dir(APP)) / "service_runtime.json"


def load_services() -> dict:
    path = registry_path()
    if not path.exists():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, json.JSONDecodeError):
        return {}


def _load_runtime() -> dict:
    try:
        data = json.loads(runtime_path().read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, json.JSONDecodeError):
        return {}


def _save_runtime(data: dict) -> None:
    path = runtime_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(".tmp")
    temporary.write_text(json.dumps(data, indent=2), encoding="utf-8")
    os.replace(temporary, path)


def _service_config(name: str) -> tuple[str, dict]:
    services = load_services()
    key = next((k for k in services if k.casefold() == name.casefold()), None)
    if not key:
        raise KeyError(f"'{name}' is not registered. Configure it in NemoShell Settings → Services.")
    cfg = services[key]
    if not isinstance(cfg, dict):
        raise ValueError(f"The registry entry for {key} must be a JSON object.")
    return key, cfg


def _health(url: str, timeout: float = 1.5) -> bool:
    if not url:
        return False
    try:
        req = urllib.request.Request(url, headers={"User-Agent": "NemoShell/0.6"})
        with urllib.request.urlopen(req, timeout=timeout) as response:
            return 200 <= response.status < 400
    except Exception:
        return False


def _process_identity(pid: int) -> tuple[bool, float | None]:
    try:
        import psutil
        process = psutil.Process(pid)
        return process.is_running() and process.status() != psutil.STATUS_ZOMBIE, process.create_time()
    except ImportError:
        try:
            os.kill(pid, 0)
            return True, None
        except OSError:
            return False, None
    except Exception:
        return False, None


def service_status(name: str) -> str:
    key, cfg = _service_config(name)
    health_url = str(cfg.get("health_url") or "").strip()
    if health_url and _health(health_url):
        return f"{key} is healthy. Health endpoint responded: {health_url}"
    runtime = _load_runtime().get(key)
    if isinstance(runtime, dict) and runtime.get("pid"):
        alive, created = _process_identity(int(runtime["pid"]))
        expected = runtime.get("create_time")
        if alive and (expected is None or created is None or abs(float(expected) - float(created)) < 1.0):
            return f"{key} process is running (PID {runtime['pid']}), but its health check is not passing."
    return f"{key} is not running or is not responding to its configured health check."


def start_service(name: str, open_browser: bool = True, wait_seconds: int = 30) -> str:
    key, cfg = _service_config(name)
    health_url = str(cfg.get("health_url") or "").strip()
    url = str(cfg.get("url") or "").strip()
    if health_url and _health(health_url):
        state = f"{key} is already running and healthy."
    else:
        executable = str(cfg.get("executable") or "").strip()
        args = cfg.get("args", [])
        cwd = str(cfg.get("cwd") or "").strip()
        if not executable:
            raise ValueError(f"No executable configured for {key}.")
        exe_path = Path(executable).expanduser()
        resolved = str(exe_path) if exe_path.is_file() else shutil.which(executable)
        if not resolved:
            raise FileNotFoundError(f"Cannot find registered executable: {executable}")
        if not isinstance(args, list) or not all(isinstance(x, str) for x in args):
            raise ValueError("Service args must be a list of strings.")
        workdir = Path(cwd).expanduser() if cwd else (exe_path.parent if exe_path.is_file() else Path.home())
        if not workdir.is_dir():
            raise FileNotFoundError(f"Service working directory does not exist: {workdir}")
        # Startup commands are trusted only because they come from the user's local registry.
        proc = subprocess.Popen([resolved, *args], cwd=str(workdir), shell=False,
                                stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                                stderr=subprocess.DEVNULL, close_fds=True)
        try:
            import psutil
            created = psutil.Process(proc.pid).create_time()
        except Exception:
            created = None
        runtime = _load_runtime()
        runtime[key] = {"pid": proc.pid, "create_time": created, "executable": resolved,
                        "cwd": str(workdir), "started_at": time.time()}
        _save_runtime(runtime)
        deadline = time.monotonic() + max(1, min(int(wait_seconds), 120))
        ready = not health_url
        while time.monotonic() < deadline and health_url:
            if _health(health_url):
                ready = True
                break
            if proc.poll() is not None:
                break
            time.sleep(0.5)
        if not ready:
            raise TimeoutError(f"{key} was launched (PID {proc.pid}), but readiness was not confirmed. Health endpoint: {health_url}")
        state = f"Launched {key} (PID {proc.pid})."
    if open_browser and url:
        brave = shutil.which("brave.exe") or shutil.which("brave")
        if os.name == "nt":
            candidates = [Path(os.environ.get("PROGRAMFILES", r"C:\Program Files")) /
                          "BraveSoftware/Brave-Browser/Application/brave.exe",
                          Path(os.environ.get("PROGRAMFILES(X86)", r"C:\Program Files (x86)")) /
                          "BraveSoftware/Brave-Browser/Application/brave.exe",
                          Path(os.environ.get("LOCALAPPDATA", "")) /
                          "BraveSoftware/Brave-Browser/Application/brave.exe"]
            brave = brave or next((str(p) for p in candidates if p.is_file()), None)
        if brave:
            subprocess.Popen([brave, url], shell=False, close_fds=True)
        else:
            webbrowser.open(url)
        state += f" Opened {url}."
    return state


def stop_service(name: str, timeout: float = 8.0) -> str:
    key, _ = _service_config(name)
    runtime = _load_runtime()
    entry = runtime.get(key)
    if not isinstance(entry, dict) or not entry.get("pid"):
        return f"{key} is not tracked as a NemoShell-launched process. It was not stopped."
    pid = int(entry["pid"])
    try:
        import psutil
        proc = psutil.Process(pid)
        expected = entry.get("create_time")
        if expected is not None and abs(proc.create_time() - float(expected)) >= 1.0:
            runtime.pop(key, None)
            _save_runtime(runtime)
            return f"The recorded PID for {key} has been reused. No process was stopped."
        children = proc.children(recursive=True)
        for child in children:
            try:
                child.terminate()
            except psutil.Error:
                pass
        proc.terminate()
        gone, alive = psutil.wait_procs([proc, *children], timeout=max(0.5, timeout))
        for process in alive:
            try:
                process.kill()
            except psutil.Error:
                pass
    except ImportError:
        raise RuntimeError("Install psutil to safely stop managed service process trees.")
    except Exception as exc:
        if exc.__class__.__name__ not in {"NoSuchProcess", "ZombieProcess"}:
            raise RuntimeError(f"Could not stop {key}: {exc}") from exc
    runtime.pop(key, None)
    _save_runtime(runtime)
    return f"Stopped NemoShell-managed process for {key}."


def restart_service(name: str, open_browser: bool = True) -> str:
    key, _ = _service_config(name)
    stop_note = stop_service(key)
    start_note = start_service(key, open_browser=open_browser)
    return f"{stop_note}\n{start_note}"
