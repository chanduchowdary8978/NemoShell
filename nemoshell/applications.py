from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import threading
import time
from difflib import SequenceMatcher
from pathlib import Path

from platformdirs import user_config_dir, user_data_dir

# Spoken/typed names for built-in Windows tools and common apps. Resolved without any scan.
BUILTIN_APP_ALIASES = {
    "vscode": "vscode", "vs code": "vscode", "visual studio code": "vscode", "code": "vscode",
    "notepad": "notepad", "chrome": "chrome", "google chrome": "chrome",
    "edge": "edge", "microsoft edge": "edge", "brave": "brave", "brave browser": "brave",
    "firefox": "firefox", "explorer": "explorer", "file explorer": "explorer", "file manager": "explorer",
    "windows explorer": "explorer", "terminal": "terminal", "windows terminal": "terminal",
    "powershell": "powershell", "task manager": "taskmgr", "device manager": "devmgmt",
    "calculator": "calc", "calc": "calc", "paint": "paint", "mspaint": "paint",
    "cmd": "cmd", "command prompt": "cmd", "control panel": "control", "snipping tool": "snipping",
    "settings": "settings", "windows settings": "settings",
}

GAME_ALIASES = {
    "gta v": ("grand theft auto v", "grand theft auto v legacy", "grand theft auto v enhanced"),
    "gta 5": ("grand theft auto v", "grand theft auto v legacy", "grand theft auto v enhanced"),
    "rdr2": ("red dead redemption 2",),
    "rdr 2": ("red dead redemption 2",),
    "fh5": ("forza horizon 5",),
}


def normalize_name(value: str) -> str:
    value = str(value or "").casefold().replace("_", " ").replace("-", " ")
    return " ".join(re.findall(r"[a-z0-9]+", value))


def score_application(query: str, candidate: str) -> float:
    """Score an installed-app name against a natural-language entity."""
    q = normalize_name(query)
    c = normalize_name(candidate)
    if not q or not c:
        return 0.0
    aliases = GAME_ALIASES.get(q, ())
    if c == q or c in aliases:
        return 1.0
    if any(c == normalize_name(alias) for alias in aliases):
        return 1.0
    qt, ct = set(q.split()), set(c.split())
    if qt and qt.issubset(ct):
        return 0.92 + 0.06 * (len(qt) / max(len(ct), 1))
    token_score = len(qt & ct) / max(len(qt), 1)
    sequence_score = SequenceMatcher(None, q, c).ratio()
    alias_score = max((SequenceMatcher(None, normalize_name(a), c).ratio() for a in aliases), default=0.0)
    return max(token_score * 0.82, sequence_score, alias_score)


def _windows_start_menu_roots() -> list[Path]:
    return [
        Path(os.environ.get("APPDATA", "")) / "Microsoft/Windows/Start Menu/Programs",
        Path(os.environ.get("PROGRAMDATA", r"C:\ProgramData")) / "Microsoft/Windows/Start Menu/Programs",
    ]


def _steam_roots() -> list[Path]:
    roots: list[Path] = []
    for raw in (
        os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)") + r"\Steam",
        os.environ.get("PROGRAMFILES", r"C:\Program Files") + r"\Steam",
        str(Path.home() / "Games/Steam"),
    ):
        p = Path(raw)
        if p.is_dir() and p not in roots:
            roots.append(p)
    if os.name == "nt":
        try:
            import winreg
            for hive in (winreg.HKEY_CURRENT_USER, winreg.HKEY_LOCAL_MACHINE):
                for key_path in (r"Software\Valve\Steam", r"Software\WOW6432Node\Valve\Steam"):
                    try:
                        with winreg.OpenKey(hive, key_path) as key:
                            for name in ("SteamPath", "InstallPath"):
                                try:
                                    value, _ = winreg.QueryValueEx(key, name)
                                    p = Path(value)
                                    if p.is_dir() and p not in roots:
                                        roots.append(p)
                                except OSError:
                                    pass
                    except OSError:
                        pass
        except ImportError:
            pass
    return roots


def _steam_candidates() -> list[dict]:
    found: list[dict] = []
    for steam_root in _steam_roots():
        libraries = {steam_root}
        library_file = steam_root / "steamapps/libraryfolders.vdf"
        if library_file.is_file():
            try:
                content = library_file.read_text(encoding="utf-8", errors="replace")
                for raw in re.findall(r'"path"\s*"([^"]+)"', content):
                    libraries.add(Path(raw.replace("\\\\", "\\")))
            except OSError:
                pass
        for library in libraries:
            apps_dir = library / "steamapps"
            if not apps_dir.is_dir():
                continue
            for manifest in apps_dir.glob("appmanifest_*.acf"):
                try:
                    text = manifest.read_text(encoding="utf-8", errors="replace")
                    name_m = re.search(r'"name"\s*"([^"]+)"', text)
                    id_m = re.search(r'"appid"\s*"(\d+)"', text)
                    if name_m and id_m:
                        found.append({"name": name_m.group(1), "kind": "uri",
                                      "target": f"steam://rungameid/{id_m.group(1)}",
                                      "source": "Steam library"})
                except OSError:
                    continue
    return found


def _epic_candidates() -> list[dict]:
    base = Path(os.environ.get("PROGRAMDATA", r"C:\ProgramData")) / "Epic/EpicGamesLauncher/Data/Manifests"
    found: list[dict] = []
    if not base.is_dir():
        return found
    for manifest in base.glob("*.item"):
        try:
            data = json.loads(manifest.read_text(encoding="utf-8", errors="replace"))
            name = data.get("DisplayName") or data.get("AppName")
            app_name = data.get("AppName")
            install = Path(data.get("InstallLocation") or "")
            launch = str(data.get("LaunchExecutable") or "")
            target = install / launch if launch else Path()
            if name and target.is_file():
                found.append({"name": name, "kind": "exe", "target": str(target), "source": "Epic Games"})
            elif name and app_name:
                found.append({"name": name, "kind": "uri",
                              "target": f"com.epicgames.launcher://apps/{app_name}?action=launch&silent=true",
                              "source": "Epic Games"})
        except (OSError, json.JSONDecodeError, TypeError):
            continue
    return found


def _start_menu_candidates() -> list[dict]:
    found: list[dict] = []
    for root in _windows_start_menu_roots():
        if not root.is_dir():
            continue
        try:
            for shortcut in root.rglob("*.lnk"):
                # Recent items are not installed-app shortcuts and create noisy false matches.
                if "recent" in {part.casefold() for part in shortcut.parts}:
                    continue
                found.append({"name": shortcut.stem, "kind": "shortcut",
                              "target": str(shortcut), "source": "Start Menu"})
        except OSError:
            continue
    return found


def _uninstall_candidates() -> list[dict]:
    found: list[dict] = []
    if os.name != "nt":
        return found
    try:
        import winreg
    except ImportError:
        return found
    locations = (
        (winreg.HKEY_CURRENT_USER, r"Software\Microsoft\Windows\CurrentVersion\Uninstall"),
        (winreg.HKEY_LOCAL_MACHINE, r"Software\Microsoft\Windows\CurrentVersion\Uninstall"),
        (winreg.HKEY_LOCAL_MACHINE, r"Software\WOW6432Node\Microsoft\Windows\CurrentVersion\Uninstall"),
    )
    for hive, base in locations:
        try:
            with winreg.OpenKey(hive, base) as root:
                count = winreg.QueryInfoKey(root)[0]
                for i in range(count):
                    try:
                        sub = winreg.EnumKey(root, i)
                        with winreg.OpenKey(root, sub) as key:
                            vals = {}
                            for field in ("DisplayName", "DisplayIcon", "InstallLocation"):
                                try:
                                    vals[field], _ = winreg.QueryValueEx(key, field)
                                except OSError:
                                    pass
                        name = str(vals.get("DisplayName") or "").strip()
                        icon = str(vals.get("DisplayIcon") or "").strip()
                        install = str(vals.get("InstallLocation") or "").strip()
                        target = ""
                        if icon:
                            icon = icon.strip().strip('"').split(",", 1)[0].strip('"')
                            if Path(icon).is_file():
                                target = icon
                        if not target and install and Path(install).is_dir():
                            # InstallLocation alone is not executable; keep it as discovery metadata only.
                            continue
                        if name and target:
                            found.append({"name": name, "kind": "exe", "target": target, "source": "Windows installed-app registry"})
                    except OSError:
                        continue
        except OSError:
            continue
    return found


_INVENTORY_TTL = 600.0
_inventory_lock = threading.Lock()
_inventory: tuple[float, list[dict]] | None = None


def invalidate_inventory() -> None:
    global _inventory
    with _inventory_lock:
        _inventory = None


def _installed_inventory() -> list[dict]:
    """Start Menu + registry + Steam + Epic, cached for ten minutes. A scan costs far more than a lookup."""
    global _inventory
    with _inventory_lock:
        if _inventory and time.monotonic() - _inventory[0] < _INVENTORY_TTL:
            return _inventory[1]
    items = _start_menu_candidates() + _uninstall_candidates() + _steam_candidates() + _epic_candidates()
    with _inventory_lock:
        _inventory = (time.monotonic(), items)
    return items


def aliases_path() -> Path:
    return Path(user_config_dir("NemoShell")) / "app_aliases.json"


def load_app_aliases() -> dict[str, str]:
    """User-defined aliases: {"rag ui": "C:\\Tools\\ui.exe", "work": "Visual Studio Code"}."""
    try:
        data = json.loads(aliases_path().read_text(encoding="utf-8"))
        return {str(k).strip().casefold(): str(v).strip() for k, v in data.items() if str(k).strip() and str(v).strip()} \
            if isinstance(data, dict) else {}
    except (OSError, json.JSONDecodeError, AttributeError):
        return {}


def save_app_aliases(aliases: dict[str, str]) -> None:
    path = aliases_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(".tmp")
    temporary.write_text(json.dumps(dict(sorted(aliases.items())), indent=2, ensure_ascii=False), encoding="utf-8")
    os.replace(temporary, path)


def _resolution_cache_path() -> Path:
    return Path(user_data_dir("NemoShell")) / "app_resolution_cache.json"


def _load_cache() -> dict:
    try:
        data = json.loads(_resolution_cache_path().read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, json.JSONDecodeError):
        return {}


def cached_resolution(query: str) -> dict | None:
    """A previously verified launch target, re-verified now. Missing targets are dropped."""
    key = normalize_name(query)
    entry = _load_cache().get(key)
    if not isinstance(entry, dict):
        return None
    cand = entry.get("candidate")
    if not isinstance(cand, dict):
        return None
    target = str(cand.get("target") or "")
    kind = cand.get("kind")
    if kind in {"exe", "shortcut", "path"}:
        if not Path(target).exists():
            forget_resolution(query)
            return None
    elif kind == "uri":
        if time.time() - float(entry.get("ts", 0)) > 14 * 86400:
            return None
    else:
        return None
    return cand


def remember_resolution(query: str, candidate: dict) -> None:
    key = normalize_name(query)
    if not key:
        return
    cache = _load_cache()
    cache[key] = {"candidate": {k: candidate.get(k) for k in ("name", "kind", "target", "source")}, "ts": time.time()}
    try:
        path = _resolution_cache_path()
        path.parent.mkdir(parents=True, exist_ok=True)
        temporary = path.with_suffix(".tmp")
        temporary.write_text(json.dumps(cache, indent=1), encoding="utf-8")
        os.replace(temporary, path)
    except OSError:
        pass


def forget_resolution(query: str) -> None:
    cache = _load_cache()
    if cache.pop(normalize_name(query), None) is not None:
        try:
            _resolution_cache_path().write_text(json.dumps(cache, indent=1), encoding="utf-8")
        except OSError:
            pass


def resolve_user_alias(name: str) -> dict | None:
    """Turn a user-authored alias into a launch candidate. Targets are user-authored, so trusted."""
    target = load_app_aliases().get(name.strip().casefold())
    if not target:
        return None
    path = Path(os.path.expandvars(target.strip().strip('"'))).expanduser()
    if path.exists():
        kind = "exe" if path.suffix.lower() in {".exe", ".com"} else "path"
        return {"name": name, "kind": kind, "target": str(path), "source": "User alias"}
    builtin = BUILTIN_APP_ALIASES.get(target.casefold())
    if builtin:
        return {"name": name, "kind": "builtin", "target": builtin, "source": "User alias"}
    found = installed_application_candidates(target, limit=3)
    if found and found[0]["score"] >= 0.8:
        return {**found[0], "name": name, "source": "User alias"}
    raise FileNotFoundError(f"The alias '{name}' points to '{target}', which does not exist or is not installed.")


def installed_application_candidates(query: str, limit: int = 8) -> list[dict]:
    """Return locally discovered installed apps/games relevant to a natural-language name."""
    if os.name != "nt":
        return []
    all_items = _installed_inventory()
    best: dict[tuple[str, str], dict] = {}
    for item in all_items:
        score = score_application(query, item["name"])
        if score < 0.48:
            continue
        row = {**item, "score": round(score, 4)}
        key = (item["kind"], item["target"].casefold())
        if key not in best or row["score"] > best[key]["score"]:
            best[key] = row
    return sorted(best.values(), key=lambda x: (-x["score"], x["name"].casefold()))[:max(1, min(limit, 20))]


class AmbiguousApplicationError(RuntimeError):
    def __init__(self, query: str, candidates: list[dict]):
        self.query = query
        self.candidates = candidates
        super().__init__(f"More than one installed application matches '{query}'.")


def launch_candidate(candidate: dict) -> str:
    target_value = str(candidate.get("target") or "")
    kind = str(candidate.get("kind") or "")
    if not target_value:
        raise ValueError("The selected application has no launch target.")
    if kind in {"shortcut", "uri"}:
        if os.name != "nt":
            raise OSError("Windows shortcuts and app URIs can only be launched on Windows.")
        os.startfile(target_value)  # type: ignore[attr-defined]
    elif kind == "exe":
        if not Path(target_value).is_file():
            raise FileNotFoundError(f"The selected executable no longer exists: {target_value}")
        subprocess.Popen([target_value], shell=False, close_fds=True)
    elif kind == "path":
        if not Path(target_value).exists():
            raise FileNotFoundError(f"The aliased target no longer exists: {target_value}")
        if os.name != "nt":
            raise OSError("Opening aliased files is only supported on Windows.")
        os.startfile(target_value)  # type: ignore[attr-defined]
    elif kind == "builtin":
        from nemoshell.windows import open_app
        return open_app(target_value)
    else:
        raise ValueError(f"Unsupported application launch type: {kind}")
    return f"Launched {candidate.get('name') or target_value} using {candidate.get('source') or 'installed-app discovery'}."


def launch_application(name: str, target: dict | None = None, target_path: str | None = None) -> str:
    """Launch an app. Order: explicit target, user alias, built-in tool, cached resolution, installed inventory.

    The cheap, deterministic sources come first so common launches never pay for an inventory scan.
    `target_path` opens a file or folder with a built-in application such as VS Code.
    """
    from nemoshell.windows import open_app
    if isinstance(target, dict):
        return launch_candidate(target)
    wanted = name.strip()
    alias = resolve_user_alias(wanted)
    if alias:
        return launch_candidate(alias)
    if wanted.casefold() in BUILTIN_APP_ALIASES:
        try:
            return open_app(wanted, target_path)
        except FileNotFoundError:
            if target_path:
                raise  # fall through only for plain launches that the Start Menu may satisfy
    if target_path:
        return open_app(wanted, target_path)
    cached = cached_resolution(wanted)
    if cached:
        try:
            return launch_candidate(cached)
        except (OSError, ValueError):
            forget_resolution(wanted)
    candidates = installed_application_candidates(wanted, limit=10)
    if not candidates:
        return open_app(wanted)
    best = candidates[0]
    if best["score"] < 0.66:
        return open_app(wanted)
    tied = [x for x in candidates if x["score"] >= best["score"] - 0.025]
    unique_targets = {(x["kind"], x["target"]) for x in tied}
    if len(unique_targets) > 1:
        raise AmbiguousApplicationError(wanted, tied[:8])
    message = launch_candidate(best)
    remember_resolution(wanted, best)
    return message
