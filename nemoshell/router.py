"""Deterministic-first intent router.

    input -> normalize -> classify -> resolve entities -> typed actions

`route()` returns a plan for every request it can understand without a language model and
`None` for the rest. Only the `None` case is sent to the LLM. Every plan carries `intent`
(one of INTENTS) and `route: "local"` so callers can log and display where it came from.
"""
from __future__ import annotations

import os
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable
from urllib.parse import quote_plus

from nemoshell.applications import BUILTIN_APP_ALIASES

INTENTS = (
    "OPEN_FILE", "OPEN_FOLDER", "SEARCH_FILES", "SEARCH_FOLDERS", "SEARCH_CONTENT", "FILE_ANALYTICS",
    "LAUNCH_APPLICATION", "LAUNCH_GAME", "BROWSER_SEARCH", "SYSTEM_MONITORING", "PROCESS_MANAGEMENT",
    "SERVICE_MANAGEMENT", "NETWORK_OPERATIONS", "POWERSHELL_OPERATION", "PROJECT_MANAGEMENT",
    "CUSTOM_COMMAND", "MULTI_STEP_TASK", "CLARIFICATION_REQUIRED", "APP_CONTROL",
)

BROWSERS = {"brave": "brave", "chrome": "chrome", "google chrome": "chrome", "edge": "edge",
            "microsoft edge": "edge", "firefox": "firefox"}
_BROWSER_NAMES = "|".join(sorted(BROWSERS, key=len, reverse=True))

_PATH = (r'(?:[A-Za-z]:[\\/][^\n"<>|?*]*|[A-Za-z]:(?![\w])|\\\\[\w.$-]+\\[^\n"<>|?*]*'
         r'|%[A-Za-z_]+%(?:[\\/][^\n"<>|?*]*)?|~(?:[\\/][^\n"<>|?*]*)?)')
_VERB = r"(?:open|launch|show|go\s+to|goto|browse|explore|reveal|start)"

EXT_WORDS: dict[str, list[str]] = {
    "video": [".mp4", ".mkv", ".avi", ".mov", ".wmv", ".webm", ".flv"], "movie": [".mp4", ".mkv", ".avi", ".mov"],
    "image": [".jpg", ".jpeg", ".png", ".gif", ".bmp", ".webp", ".tiff", ".heic"],
    "photo": [".jpg", ".jpeg", ".png", ".heic"], "picture": [".jpg", ".jpeg", ".png", ".gif"],
    "audio": [".mp3", ".wav", ".flac", ".aac", ".m4a", ".ogg"], "music": [".mp3", ".wav", ".flac", ".m4a"],
    "document": [".pdf", ".doc", ".docx", ".txt", ".md", ".ppt", ".pptx", ".xls", ".xlsx"],
    "pdf": [".pdf"], "word": [".doc", ".docx"], "excel": [".xls", ".xlsx", ".csv"], "powerpoint": [".ppt", ".pptx"],
    "python": [".py"], "cpp": [".cpp", ".cc", ".h", ".hpp", ".c"], "c++": [".cpp", ".cc", ".h", ".hpp"],
    "javascript": [".js", ".mjs"], "typescript": [".ts", ".tsx"], "java": [".java"], "text": [".txt"],
    "zip": [".zip", ".rar", ".7z"], "archive": [".zip", ".rar", ".7z", ".tar", ".gz"], "iso": [".iso"],
    "log": [".log"], "exe": [".exe"], "installer": [".exe", ".msi"], "csv": [".csv"], "json": [".json"],
    "notebook": [".ipynb"], "model": [".gguf", ".safetensors", ".bin", ".pt", ".pth", ".onnx"],
    "markdown": [".md"], "html": [".html", ".htm"], "database": [".db", ".sqlite", ".sqlite3", ".mdb"],
}
_MONITOR_WORDS = set("""show check get display what whats is my the current usage status utilization utilisation load how much used
in use and cpu processor ram memory gpu vram nvidia graphics card disk storage battery of me tell percent performance stats
info information details free available space left am i using do have long high now right a s for on""".split())
_VERBS_START = r"(?:open|launch|start|run|find|search|show|check|list|play|stop|restart|kill|close|get|what|which|is)"


@dataclass
class RouterContext:
    services: Callable[[], dict] = lambda: {}
    commands: object | None = None                    # CommandStore
    app_candidates: Callable[[str], list[dict]] = lambda name: []
    user_aliases: Callable[[], dict] = lambda: {}
    index_has: Callable[[str], bool] = lambda name: False
    clipboard: Callable[[], str] = lambda: ""
    legacy: Callable[[str], dict | None] = lambda text: None
    home: Path = field(default_factory=Path.home)


# ----------------------------------------------------------------- helpers
def plan(intent: str, summary: str, *actions: dict) -> dict:
    return {"summary": summary, "actions": list(actions), "intent": intent, "route": "local"}


def normalize(text: str) -> str:
    """Lowercase, collapse spaces, drop greeting/politeness and trailing punctuation."""
    value = re.sub(r"\s+", " ", (text or "").strip())
    value = re.sub(r"^(?:(?:hey|hi|ok|okay)\s+)?nemo\s*[,:]?\s+", "", value, flags=re.I)
    value = re.sub(r"^(?:(?:please|pls|plz|kindly)\s+)+", "", value, flags=re.I)
    value = re.sub(r"^(?:(?:can|could|would|will)\s+you\s+(?:please\s+)?)", "", value, flags=re.I)
    value = re.sub(r"^(?:i\s+(?:want|need|would like)\s+(?:you\s+)?to\s+|let'?s\s+)", "", value, flags=re.I)
    value = re.sub(r"\s+(?:please|pls|plz)$", "", value, flags=re.I)
    return re.sub(r"[!?,;]+$", "", value).strip()


def tenglish(q: str) -> str:
    """Rewrite common Telugu-English phrasings into the English forms the rules understand."""
    m = re.fullmatch(r"(.+?)\s+(?:ni\s+|ki\s+)?(open|launch|start|run|stop|close)\s+(?:cheyyi|cheyandi|cheyyandi|cheyyu|chey)", q, re.I)
    if m:
        return f"{m.group(2)} {m.group(1)}"
    m = re.fullmatch(r"(.+?)\s+(?:ni\s+)?(?:on|start)\s+(?:cheyyi|cheyandi|cheyyandi|cheyyu|chey)", q, re.I)
    if m:
        return f"start {m.group(1)}"
    m = re.fullmatch(r"(.+?)\s+(?:ekkada\s+(?:undi|undo|vundi)\s*)?(?:vetuku|vethuku|vetukandi)", q, re.I) or \
        re.fullmatch(r"(.+?)\s+ekkada\s+(?:undi|undo|vundi)(?:\s+vetuku)?", q, re.I)
    if m:
        return f"find {m.group(1)}"
    m = re.fullmatch(r"(.+?)\s+(?:chupinchu|chupinchandi|chupinchu)", q, re.I)
    if m:
        return f"show {m.group(1)}"
    return q


def _looks_like_path(value: str) -> bool:
    return bool(re.fullmatch(_PATH, value.strip().strip("\"'")))


def _clean_path(value: str) -> str:
    return os.path.expandvars(value.strip().strip("\"'").rstrip()).replace("/", "\\") if re.match(r"^[A-Za-z]:|^\\\\|^%", value.strip().strip("\"'")) \
        else os.path.expanduser(os.path.expandvars(value.strip().strip("\"'")))


def resolve_scope(phrase: str, ctx: RouterContext) -> str | None:
    """Scope phrase -> path ('ALL' for every drive). None when the phrase is not understood."""
    p = phrase.strip().strip("\"'").rstrip(".")
    p = re.sub(r"\s+(?:folder|directory|drive)$", lambda m: " drive" if m.group(0).strip() == "drive" else "", p, flags=re.I).strip()
    if re.fullmatch(r"(?:all\s+(?:my\s+)?drives|everywhere|my\s+computer|this\s+pc|the\s+whole\s+pc|entire\s+pc)", p, re.I):
        return "ALL"
    m = re.fullmatch(r"(?:the\s+)?([a-z])(?:\s+drive|:\\?|\s*:)?", p, re.I) or re.fullmatch(r"(?:the\s+)?drive\s+([a-z])", p, re.I)
    if m and (len(p) <= 2 or "drive" in p.lower() or ":" in p):
        return f"{m.group(1).upper()}:\\"
    if _looks_like_path(p):
        return _clean_path(p)
    known = {"desktop": "Desktop", "documents": "Documents", "my documents": "Documents", "downloads": "Downloads",
             "pictures": "Pictures", "videos": "Videos", "music": "Music", "home": "", "my home": ""}
    key = re.sub(r"^(?:my|the)\s+", "", p.lower())
    key = {"documents": "documents"}.get(key, key)
    if p.lower() in known or key in known:
        return str(ctx.home / known.get(p.lower(), known.get(key, "")))
    return None


# ----------------------------------------------------------------- rule groups
def _app_control(q: str) -> dict | None:
    table = {
        "exit": "exit", "quit": "exit", "exit nemoshell": "exit", "quit nemoshell": "exit", "close nemoshell": "exit",
        "shut down nemoshell": "exit", "stop nemoshell": "exit",
        "open nemoshell": "show", "show nemoshell": "show", "open main window": "show", "show main window": "show",
        "main window": "show", "main": "show", "open settings": "show", "nemoshell settings": "show",
        "hide": "hide", "hide nemoshell": "hide",
        "status": "status", "nemoshell status": "status", "nemo status": "status",
    }
    command = table.get(q)
    if not command:
        return None
    labels = {"exit": "Exiting NemoShell.", "show": "Opening the NemoShell window.", "hide": "Hiding NemoShell.",
              "status": "NemoShell status."}
    return plan("APP_CONTROL", labels[command], {"type": "app_control", "command": command, "_trusted": True})


def _paths(q: str, orig: str, ctx: RouterContext) -> dict | None:
    text = orig.strip()
    cleaned = re.sub(r"^(?:(?:please|pls)\s+)+", "", text, flags=re.I)
    cleaned = re.sub(r"[!?]+$", "", cleaned).strip()

    # Clipboard path: "open clipboard", "open the path in my clipboard".
    if re.fullmatch(r"(?:open|go to|show)\s+(?:the\s+)?(?:path\s+(?:in|from)\s+)?(?:my\s+)?clipboard(?:\s+path)?", q):
        clip = (ctx.clipboard() or "").strip().strip("\"'")
        if clip and _looks_like_path(clip) and "\n" not in clip:
            return plan("OPEN_FILE", f"Opening the path from your clipboard.",
                        {"type": "open_relative_path", "path": _clean_path(clip), "_trusted": True})
        return plan("CLARIFICATION_REQUIRED", "The clipboard does not contain a Windows path.",
                    {"type": "ask_user", "question": "The clipboard does not contain a file or folder path. Copy one and try again."})

    # "open <path> [in <app>]"
    m = re.fullmatch(rf"{_VERB}\s+(?:the\s+)?(?:(?:folder|file|directory)\s+)?(?P<path>\"[^\"]+\"|'[^']+'|{_PATH})",
                     cleaned, re.I)
    if m:
        raw = m.group("path")
        app = None
        # " in <app>" is a launcher only when the full text is not itself an existing path.
        inner = re.fullmatch(r"(?P<p>.+?)\s+in\s+(?P<app>[A-Za-z][\w .+-]{1,40})", raw.strip("\"'"), re.I)
        if inner and not os.path.exists(_clean_path(raw)):
            raw_path, app = inner.group("p"), inner.group("app").strip().lower()
            if _looks_like_path(raw_path) and app in BUILTIN_APP_ALIASES | BROWSERS:
                path = _clean_path(raw_path)
                return plan("LAUNCH_APPLICATION", f"Opening {path} in {app}.",
                            {"type": "open_app", "app": app, "target": path})
        path = _clean_path(raw)
        intent = "OPEN_FOLDER" if (os.path.isdir(path) or path.endswith(("\\", ":")) or not os.path.splitext(path)[1]) else "OPEN_FILE"
        return plan(intent, f"Opening {path}.", {"type": "open_relative_path", "path": path, "_trusted": True})

    # A bare path pasted on its own.
    if _looks_like_path(cleaned):
        path = _clean_path(cleaned)
        intent = "OPEN_FOLDER" if (os.path.isdir(path) or not os.path.splitext(path)[1]) else "OPEN_FILE"
        return plan(intent, f"Opening {path}.", {"type": "open_relative_path", "path": path, "_trusted": True})
    return None


def _browser(q: str) -> dict | None:
    m = re.fullmatch(rf"(?:open|launch|start)\s+({_BROWSER_NAMES})\s+and\s+(?:search|google|look up)(?:\s+for)?\s+(.+)", q)
    if m:
        browser, term = BROWSERS[m.group(1)], m.group(2).strip()
        return plan("BROWSER_SEARCH", f"Searching for {term} in {browser}.",
                    {"type": "open_url", "url": "https://www.google.com/search?q=" + quote_plus(term), "browser": browser})
    m = re.fullmatch(rf"(?:search|google|look up)\s+(?:the\s+web\s+)?(?:for\s+)?(.+?)\s+(?:in|on|using|with)\s+({_BROWSER_NAMES})", q)
    if m and " youtube" not in m.group(1):
        browser, term = BROWSERS[m.group(2)], m.group(1).strip()
        return plan("BROWSER_SEARCH", f"Searching for {term} in {browser}.",
                    {"type": "open_url", "url": "https://www.google.com/search?q=" + quote_plus(term), "browser": browser})
    m = re.fullmatch(rf"(?:open|launch)\s+(https?://\S+)\s+(?:in|on|with)\s+({_BROWSER_NAMES})", q)
    if m:
        return plan("BROWSER_SEARCH", f"Opening {m.group(1)}.", {"type": "open_url", "url": m.group(1), "browser": BROWSERS[m.group(2)]})
    return None


def _system(q: str) -> dict | None:
    # Port ownership: "which process is using port 8000", "what's on port 3000", "is port 8000 in use".
    m = (re.search(r"\bport\s+(\d{1,5})\b", q) if re.search(r"\b(?:using|uses|on|listening|holding|occupying|in use|used|free|open|check|status|who|which|what)\b", q) else None)
    if m and not re.search(r"\b(?:kill|stop|terminate|end|free up|close)\b", q) and not re.search(r"\bopen\s+ports\b", q):
        return plan("NETWORK_OPERATIONS", f"Checking what is using port {m.group(1)}.",
                    {"type": "windows_operation", "operation": "process_on_port", "port": int(m.group(1))})
    m = re.fullmatch(r"(?:kill|stop|terminate|end|free up|close)\s+(?:the\s+)?(?:process(?:es)?\s+)?(?:using|on|listening on|holding)\s+port\s+(\d{1,5})", q)
    if m:
        return plan("PROCESS_MANAGEMENT", f"Ending the process using port {m.group(1)}.",
                    {"type": "windows_operation", "operation": "terminate_process", "port": int(m.group(1))})
    m = re.fullmatch(r"(?:kill|terminate|end)\s+(?:the\s+)?(?:process\s+)?(?:pid\s+)?(\d{2,7})", q)
    if m:
        return plan("PROCESS_MANAGEMENT", f"Ending process {m.group(1)}.",
                    {"type": "windows_operation", "operation": "terminate_process", "pid": int(m.group(1))})
    m = re.fullmatch(r"(?:kill|terminate|end)\s+(?:the\s+)?(?:process\s+)?([a-z0-9_.\-]{2,40})", q)
    if m and m.group(1) not in {"it", "all", "everything", "nemoshell"}:
        return plan("PROCESS_MANAGEMENT", f"Ending processes named {m.group(1)}.",
                    {"type": "windows_operation", "operation": "terminate_process", "name": m.group(1)})

    if re.search(r"\b(?:what|which)\b.*\b(?:using|eating|hogging|taking)\b.*\b(?:cpu|memory|ram)\b", q) or \
            re.fullmatch(r"(?:show|list|get)\s+(?:the\s+)?top\s+(?:\d+\s+)?(?:processes|apps|programs)(?:\s+by\s+(?:cpu|memory|ram))?", q) or \
            re.fullmatch(r"(?:show|list)\s+(?:the\s+)?(?:heaviest|hungriest)\s+(?:processes|apps)", q):
        by = "memory" if re.search(r"\b(memory|ram)\b", q) and not re.search(r"\bcpu\b", q) else "cpu"
        return plan("PROCESS_MANAGEMENT", f"Listing the top processes by {by}.",
                    {"type": "windows_operation", "operation": "top_processes", "by": by, "count": 10})

    m = re.search(r"\b(python|pip|node(?:js)?|npm|git|docker|java|dotnet|\.net|wsl|cuda|nvcc|go|rust|rustc|cargo|uv|pwsh)\b.*\b(?:version|installed)\b|"
                  r"\b(?:version|installed)\b.*\b(python|pip|node(?:js)?|npm|git|docker|java|dotnet|wsl|cuda|nvcc|golang|rust|cargo|uv|pwsh)\b", q)
    if m and re.search(r"^(?:what|which|show|check|get|is|do i have|print|tell|my)\b|version\s*$", q):
        tool = next(g for g in m.groups() if g)
        tool = {"nodejs": "node", "nvcc": "cuda", ".net": "dotnet", "rustc": "rust", "golang": "go"}.get(tool, tool)
        return plan("SYSTEM_MONITORING", f"Checking the installed {tool} version.",
                    {"type": "windows_operation", "operation": "tool_version", "tool": tool})
    m = re.fullmatch(r"(python|pip|node|npm|git|docker|java|dotnet|wsl|cuda|go|cargo|uv)\s*(?:--?version|-v)", q)
    if m:
        return plan("SYSTEM_MONITORING", f"Checking the installed {m.group(1)} version.",
                    {"type": "windows_operation", "operation": "tool_version", "tool": m.group(1)})

    m = re.fullmatch(r"(?:show|list|get)\s+(?:my\s+)?installed\s+(?:software|programs|apps|applications)(?:\s+(?:matching|named|called|with)\s+(.+))?", q) or \
        re.fullmatch(r"is\s+(.+?)\s+installed", q)
    if m and not re.fullmatch(r"(?:python|pip|node|npm|git|docker|java|dotnet|wsl|cuda|go|cargo|uv)", (m.group(1) or "").strip()):
        return plan("SYSTEM_MONITORING", "Checking installed software.",
                    {"type": "windows_operation", "operation": "installed_software", "filter": (m.group(1) or "").strip()})

    m = re.fullmatch(r"(?:is\s+)?(?:the\s+)?(?:windows\s+)?service\s+(.+?)\s+(?:running|started|stopped)|(?:check|status of)\s+(?:the\s+)?windows\s+service\s+(.+)", q)
    if m:
        name = (m.group(1) or m.group(2)).strip()
        return plan("SERVICE_MANAGEMENT", f"Checking the Windows service {name}.",
                    {"type": "windows_operation", "operation": "windows_service_status", "name": name})

    if re.fullmatch(r"(?:show|check|get)\s+(?:my\s+)?(?:disk\s+space|free\s+space|storage)\s+(?:on|of|for)\s+(?:the\s+)?(?:drive\s+)?([a-z])(?::|\s+drive)?", q) \
            or re.fullmatch(r"how\s+much\s+(?:free\s+)?(?:space|storage)\s+(?:is\s+)?(?:left\s+)?(?:on|in)\s+(?:the\s+)?(?:drive\s+)?([a-z])(?::|\s+drive)?", q):
        letter = re.search(r"(?:drive\s+)?\b([a-z])(?::|\s+drive)?$", q).group(1)
        return plan("SYSTEM_MONITORING", f"Checking free space on {letter.upper()}:.",
                    {"type": "windows_operation", "operation": "disk_space", "drive": letter.upper()})

    if re.fullmatch(r"(?:show|list|get)\s+(?:the\s+)?(?:wsl|linux)\s+(?:distros|distributions|distro list)", q):
        return plan("SYSTEM_MONITORING", "Checking WSL.", {"type": "windows_operation", "operation": "tool_version", "tool": "wsl"})

    m = re.fullmatch(r"(?:show|list|check|get)\s+(?:my\s+)?(?:recent\s+)?(?:system|application)\s+(?:event\s+log\s+)?errors?(?:\s+in\s+(?:the\s+)?event\s+log)?|"
                     r"(?:show|check)\s+(?:the\s+)?(?:recent\s+)?(system|application)\s+event\s+log(?:\s+errors?)?", q)
    if m:
        log = "Application" if "application" in q else "System"
        return plan("POWERSHELL_OPERATION", f"Reading the latest {log} event-log errors.",
                    {"type": "powershell_template", "template": "event_errors", "params": {"log": log, "count": 20}, "_trusted": True})
    if re.fullmatch(r"(?:show|list)\s+(?:my\s+)?scheduled\s+tasks", q):
        return plan("POWERSHELL_OPERATION", "Listing scheduled tasks.",
                    {"type": "powershell_template", "template": "scheduled_tasks", "params": {"count": 50}, "_trusted": True})
    m = re.fullmatch(r"(?:show|read|query|get)\s+(?:the\s+)?registry\s+(?:key\s+|value\s+)?(.+)", q)
    if m and re.match(r"^(?:hklm|hkcu|hkcr|hku|hkcc)", m.group(1), re.I):
        return plan("POWERSHELL_OPERATION", "Reading the registry key.",
                    {"type": "powershell_template", "template": "registry_query", "params": {"path": m.group(1).strip()}, "_trusted": True})

    if re.fullmatch(r"(?:preview\s+)?(?:temp(?:orary)?\s+(?:file\s+)?cleanup|clean\s*up\s+temp(?:\s+files)?)(?:\s+preview)?", q):
        return plan("SYSTEM_MONITORING", "Previewing the temp-file cleanup (nothing is deleted).",
                    {"type": "windows_operation", "operation": "temp_cleanup_preview"})

    # CPU / RAM / GPU / disk, one or several: "cpu", "cpu ram and gpu usage", "system status".
    if re.fullmatch(r"(?:how(?:'s| is)\s+my\s+(?:pc|computer|system|laptop)\s+doing|(?:system|pc|computer)\s+(?:status|health|performance|resources|usage)|"
                    r"(?:show|check|get)\s+(?:my\s+)?(?:system|pc|computer)\s+(?:status|health|performance|resources|usage)|"
                    r"(?:resource|performance)\s+usage|performance)", q):
        return plan("SYSTEM_MONITORING", "Checking CPU, RAM and GPU.",
                    {"type": "windows_operation", "operation": "system_status", "parts": ["cpu", "ram", "gpu"]})
    words = set(re.findall(r"[a-z]+", q))
    asks = {"cpu": bool(words & {"cpu", "processor"}), "ram": bool(words & {"ram", "memory"}),
            "gpu": bool(words & {"gpu", "vram", "nvidia", "graphics"}), "disk": bool(words & {"disk", "storage"}),
            "battery": "battery" in words}
    wanted = [k for k, v in asks.items() if v]
    if wanted and words <= _MONITOR_WORDS and len(q.split()) <= 12:
        if wanted == ["disk"]:
            return plan("SYSTEM_MONITORING", "Checking available disk space.", {"type": "windows_operation", "operation": "disk_space"})
        if len(wanted) == 1:
            op = {"cpu": "cpu_info", "ram": "memory_info", "gpu": "gpu_info", "battery": "battery_status"}[wanted[0]]
            return plan("SYSTEM_MONITORING", f"Checking {wanted[0].upper() if wanted[0] != 'battery' else 'battery'} status.",
                        {"type": "windows_operation", "operation": op})
        parts = [p for p in wanted if p != "battery"]
        return plan("SYSTEM_MONITORING", f"Checking {', '.join(p.upper() for p in parts)}.",
                    {"type": "windows_operation", "operation": "system_status", "parts": parts})
    return None


def _days(q: str) -> float | None:
    if re.search(r"\b(?:modified|changed|edited|created|updated)?\s*today\b", q):
        return 0
    if re.search(r"\byesterday\b", q):
        return 2
    m = re.search(r"\b(?:in\s+the\s+)?(?:last|past)\s+(\d+)\s+(hour|day|week|month)s?\b", q)
    if m:
        n = int(m.group(1)); unit = m.group(2)
        return {"hour": n / 24, "day": n, "week": 7 * n, "month": 30 * n}[unit]
    if re.search(r"\b(?:this|last|past)\s+week\b", q):
        return 7
    if re.search(r"\b(?:this|last|past)\s+month\b", q):
        return 30
    return None


_SIZE = re.compile(r"\b(\d+(?:\.\d+)?)\s*(kb|mb|gb|tb)\b", re.I)
_UNIT = {"kb": 1024, "mb": 1024 ** 2, "gb": 1024 ** 3, "tb": 1024 ** 4}


def _extensions(q: str) -> list[str]:
    exts: list[str] = []
    for m in re.finditer(r"(?<![\w])\*?\.([a-z0-9]{1,5})\b", q):
        exts.append("." + m.group(1))
    for word in re.findall(r"[a-z+]+", q):
        base = word[:-1] if word.endswith("s") and word[:-1] in EXT_WORDS else word
        if base in EXT_WORDS:
            for e in EXT_WORDS[base]:
                if e not in exts:
                    exts.append(e)
    return exts


def _analytics(q: str, orig: str, ctx: RouterContext) -> dict | None:
    sup = re.search(r"\b(largest|biggest|heaviest|smallest|tiniest|oldest|newest|most recent|recently (?:modified|changed|edited|updated))\b", q)
    dup = re.search(r"\bduplicate\s+(?:file\s*)?names?\b|\bduplicate\s+files?\b|\bduplicated\s+files?\b|\bsame\s+name\b.*\bfiles?\b", q)
    hog = re.search(r"\b(?:taking|using|eating|hogging)\s+(?:up\s+)?(?:the\s+)?(?:most\s+)?(?:space|storage|disk)\b", q)
    recent_scoped = re.search(r"\b(?:recent|latest|new)\w*\s+(?:\w+\s+)?(?:files?|downloads)\b.*\b(?:in|on|under|inside)\s+\S", q) or \
        re.search(r"\b(?:files?)\b.*\b(?:modified|changed|edited|created|updated)\s+(?:today|yesterday|this|last|in|within)\b", q)
    size_filter = re.search(r"\b(?:larger|bigger|greater|smaller|over|above|under|below|at least)\b[^\d]{0,12}\d+(?:\.\d+)?\s*(?:kb|mb|gb|tb)\b", q) and \
        (re.search(r"\bfiles?\b", q) or _extensions(q))
    if not (sup or dup or hog or recent_scoped or size_filter):
        return None
    if re.search(r"\b(?:open|launch|play|run)\b", q.split()[0]) and not sup:
        return None

    # Pull the scope off the end ("... in D drive", "... under D:\Projects").
    scope_phrase = None
    work = q
    pm = re.search(rf"\b(?:in|on|under|inside|from|of)\s+(?:the\s+)?({_PATH})\s*$", orig.strip().rstrip("!?.,"), re.I)
    if pm:
        scope_phrase = pm.group(1)
        work = q[: q.lower().rfind(scope_phrase.lower()[:3])] if scope_phrase.lower()[:3] in q else q
        work = re.sub(r"\b(?:in|on|under|inside|from|of)\s+(?:the\s+)?$", "", work).strip()
    else:
        sm = re.search(r"\b(?:in|on|under|inside|from|of)\s+((?:the\s+|my\s+)?(?:[a-z]\s+drive|drive\s+[a-z]|[a-z]:\\?|all\s+(?:my\s+)?drives|everywhere|"
                       r"desktop|documents|downloads|pictures|videos|music|home|this\s+pc|my\s+computer)(?:\s+folder)?)\s*$", q)
        if sm:
            scope_phrase = sm.group(1)
            work = q[: sm.start()].strip()
    scope = None
    if scope_phrase:
        scope = resolve_scope(scope_phrase, ctx)
        if scope is None:
            return None
    elif re.search(r"\b(?:in|on|under|inside)\s+\w+", q) and not (hog or dup):
        # An unrecognised location such as "in my projects": ask the model rather than guess.
        if re.search(r"\b(?:in|on|under|inside)\s+(?!the\s+(?:last|past)\b|(?:last|past)\b)(?!\d)\w+", q) and not re.search(r"\bin\s+(?:the\s+)?(?:last|past)\b", q):
            return None

    size_text = work
    min_size = max_size = None
    for m in re.finditer(r"\b(larger|bigger|greater|more|over|above|at least)\s+than\s+(\d+(?:\.\d+)?)\s*(kb|mb|gb|tb)\b|\b(?:over|above)\s+(\d+(?:\.\d+)?)\s*(kb|mb|gb|tb)\b", work):
        value = m.group(2) or m.group(4); unit = (m.group(3) or m.group(5)).lower()
        min_size = int(float(value) * _UNIT[unit])
    for m in re.finditer(r"\b(smaller|less|under|below)\s+than\s+(\d+(?:\.\d+)?)\s*(kb|mb|gb|tb)\b", work):
        max_size = int(float(m.group(2)) * _UNIT[m.group(3).lower()])
    size_text = _SIZE.sub(" ", work)
    n = re.search(r"\b(?:top\s+)?(\d{1,3})\b", re.sub(r"\b(?:last|past)\s+\d+\s+\w+", " ", size_text))
    limit = max(1, min(int(n.group(1)), 100)) if n else 10
    exts = _extensions(size_text)
    days = _days(work)
    base = {"type": "file_analytics", "limit": limit}
    if scope:
        base["scope"] = scope
    if exts:
        base["extensions"] = exts
    if min_size is not None:
        base["min_size"] = min_size
    if max_size is not None:
        base["max_size"] = max_size
    if days is not None:
        base["modified_within_days"] = days
    where = f" in {scope}" if scope else ""

    if dup:
        return plan("FILE_ANALYTICS", f"Looking for duplicate file names{where}.", {**base, "mode": "duplicates"})
    wants_folders = bool(re.search(r"\b(?:folders?|directories)\b", work)) or bool(hog)
    if wants_folders and (hog or (sup and sup.group(1) in {"largest", "biggest", "heaviest"})):
        return plan("FILE_ANALYTICS", f"Finding the largest folders{where}.", {**base, "mode": "folders"})
    word = sup.group(1) if sup else ("largest" if min_size is not None else "smallest" if max_size is not None else "recent")
    mode = {"largest": "largest", "biggest": "largest", "heaviest": "largest", "smallest": "smallest",
            "tiniest": "smallest", "oldest": "oldest"}.get(word, "recent")
    label = {"largest": "largest", "smallest": "smallest", "oldest": "oldest", "recent": "most recently modified"}[mode]
    return plan("FILE_ANALYTICS", f"Finding the {limit} {label} files{where}.", {**base, "mode": mode})


def _search(ql: str, q: str, ctx: RouterContext) -> dict | None:
    # Content search: bounded text scan inside a scope. No index of file contents is kept.
    m = re.fullmatch(r"(?:find|search|grep|look)\s+(?:for\s+)?(?:files?\s+)?(?:containing|that\s+contain|with\s+text|inside\s+files?\s+for|in\s+files?\s+for)\s+[\"']?(.+?)[\"']?(?:\s+in\s+(.+))?", q, re.I) or \
        re.fullmatch(r"(?:search|grep)\s+inside\s+files?\s+for\s+[\"']?(.+?)[\"']?(?:\s+in\s+(.+))?", q, re.I) or \
        re.fullmatch(r"grep\s+[\"']?(.+?)[\"']?(?:\s+in\s+(.+))?", q, re.I)
    if m:
        scope = resolve_scope(m.group(2), ctx) if m.group(2) else None
        if m.group(2) and scope is None:
            return None
        action = {"type": "file_analytics", "mode": "content", "query": m.group(1).strip(), "limit": 30}
        if scope:
            action["scope"] = scope
        return plan("SEARCH_CONTENT", f"Searching text files for '{m.group(1).strip()}'.", action)

    # Folders only.
    m = re.fullmatch(r"(?:find|search\s+for|search|locate|show)\s+(?:my\s+)?(?:all\s+)?(?:folders?|directories)\s+(?:named|called|for|with|matching)?\s*(.+)", q, re.I) or \
        re.fullmatch(r"(?:find|locate)\s+(?:my\s+)?(.+?)\s+(?:folders?|directories)", q, re.I)
    if m:
        term = m.group(1).strip()
        if term and not re.search(r"\b(largest|biggest|size)\b", term):
            return plan("SEARCH_FOLDERS", f"Searching indexed folders for {term}.",
                        {"type": "search_files", "query": term, "kind": "directory", "limit": 20})

    # "all python projects": folders that contain a project marker.
    if re.fullmatch(r"(?:find|show|list)\s+(?:all\s+)?(?:my\s+)?python\s+projects", q, re.I):
        return plan("SEARCH_FILES", "Finding Python projects (folders with pyproject.toml, requirements.txt or setup.py).",
                    {"type": "file_analytics", "mode": "projects", "extensions": [".py"], "limit": 40})
    return None


def _services(q: str, ctx: RouterContext) -> dict | None:
    services = ctx.services()
    if not services:
        return None
    for name in services:
        n = re.escape(name.casefold())
        if re.fullmatch(rf"(?:(?:start|run|launch|boot|turn on|switch on)\s+(?:the\s+|my\s+)?(?:project\s+|app\s+)?){n}(?:\s+(?:backend|server|service|app))?", q):
            return plan("PROJECT_MANAGEMENT", f"Starting registered project {name}.", {"type": "start_service", "service": name})
        if re.fullmatch(rf"(?:(?:is|check)\s+{n}\s+(?:running|active|up|on)|(?:status|health)\s+(?:of\s+)?{n}|{n}\s+status)", q):
            return plan("PROJECT_MANAGEMENT", f"Checking {name}.", {"type": "service_status", "service": name})
        if re.fullmatch(rf"(?:stop|shutdown|shut down|turn off|kill)\s+(?:the\s+|my\s+)?{n}(?:\s+(?:backend|server|service|app))?", q):
            return plan("PROJECT_MANAGEMENT", f"Stopping {name}.", {"type": "stop_service", "service": name})
        if re.fullmatch(rf"(?:restart|reboot)\s+(?:the\s+|my\s+)?{n}(?:\s+(?:backend|server|service|app))?", q):
            return plan("PROJECT_MANAGEMENT", f"Restarting {name}.", {"type": "restart_service", "service": name})
    return None


def _open_entity(q: str, ctx: RouterContext) -> dict | None:
    """'open X': user alias -> built-in app -> installed app/game -> exact indexed name -> None."""
    m = re.fullmatch(r"(?:open|launch|start|run)\s+(?:the\s+)?(?:(?:app|application|game|program)\s+(?:called|named)\s+)?(.+?)(?:\s+(?:app|application|game|program))?", q, re.I)
    if not m or re.search(r"\b(?:file|folder|directory|document|pdf)\b", q, re.I):
        return None
    entity = m.group(1).strip().strip("\"'")
    if not entity or len(entity) > 80 or _looks_like_path(entity):
        return None
    if entity.casefold() in {k.casefold() for k in ctx.user_aliases()}:
        return plan("LAUNCH_APPLICATION", f"Launching {entity} (your alias).", {"type": "open_app", "app": entity})
    if entity.casefold() in BUILTIN_APP_ALIASES:
        return plan("LAUNCH_APPLICATION", f"Opening {entity}.", {"type": "open_app", "app": entity})
    try:
        candidates = ctx.app_candidates(entity)
    except Exception:
        candidates = []
    if candidates and candidates[0].get("score", 0) >= 0.88:
        best = candidates[0]
        game = str(best.get("source", "")) in {"Steam library", "Epic Games"}
        return plan("LAUNCH_GAME" if game else "LAUNCH_APPLICATION",
                    f"I identified {best['name']} as an installed {'game' if game else 'application'}. Launching it.",
                    {"type": "open_app", "app": entity})
    if ctx.index_has(entity):  # only a strong app match (handled above) outranks an exact indexed name
        return plan("OPEN_FILE", f"Opening {entity} from your index.",
                    {"type": "open_matching_file", "query": entity, "limit": 15})
    return None


# ----------------------------------------------------------------- entry point
_STEP_SPLIT = re.compile(r"\s*(?:;|\bthen\b|\band then\b|\bafter that\b)\s*", re.I)


def _single(orig: str, ctx: RouterContext) -> dict | None:
    q = tenglish(normalize(orig))
    if not q:
        return None
    ql = q.lower()
    for fn in (lambda: _app_control(ql), lambda: _paths(ql, q, ctx), lambda: _browser(ql), lambda: _system(ql),
               lambda: _analytics(ql, q, ctx), lambda: _search(ql, q, ctx), lambda: _services(ql, ctx)):
        result = fn()
        if result:
            return result
    legacy = ctx.legacy(q)
    if legacy:
        return _label(legacy)
    return _open_entity(q, ctx)


def _label(plan_: dict) -> dict:
    """Attach intent/route to a plan produced by the legacy stateless rules."""
    acts = plan_.get("actions", [])
    typ = acts[0].get("type") if acts else None
    op = acts[0].get("operation") if acts else None
    intent = {
        "open_relative_path": "OPEN_FILE", "open_path": "OPEN_FILE", "search_files": "SEARCH_FILES",
        "open_url": "BROWSER_SEARCH", "open_app": "LAUNCH_APPLICATION", "start_service": "PROJECT_MANAGEMENT",
        "stop_service": "PROJECT_MANAGEMENT", "restart_service": "PROJECT_MANAGEMENT",
        "service_status": "PROJECT_MANAGEMENT", "run_powershell": "POWERSHELL_OPERATION",
        "ask_user": "CLARIFICATION_REQUIRED", "no_action": "CLARIFICATION_REQUIRED",
    }.get(typ, "SYSTEM_MONITORING" if typ == "windows_operation" else "OPEN_FILE")
    if typ == "open_matching_file":
        intent = "OPEN_FOLDER" if acts[0].get("kind") == "directory" else "OPEN_FILE"
    if op in {"list_processes"}:
        intent = "PROCESS_MANAGEMENT"
    if op in {"list_ports", "network_info"}:
        intent = "NETWORK_OPERATIONS"
    plan_.setdefault("intent", intent)
    plan_.setdefault("route", "local")
    return plan_


def route(text: str, ctx: RouterContext) -> dict | None:
    """Classify and plan without an LLM. Returns None when a language model is required."""
    original = (text or "").strip()
    if not original:
        return plan("CLARIFICATION_REQUIRED", "Please enter a command.", {"type": "no_action"})

    if ctx.commands is not None:
        hit = ctx.commands.match(original)
        if hit:
            from nemoshell.commands import compile_command
            cmd, values = hit
            steps = compile_command(cmd, values)
            result = plan("CUSTOM_COMMAND", f"Running custom command '{cmd.name}'.", *steps)
            result["confirm_all"] = bool(cmd.confirm)
            result["command"] = cmd.name
            return result

    # Explicit multi-step requests: ';', 'then', 'after that', and 'X and <verb> Y'.
    normalized = normalize(original)
    parts = [p for p in _STEP_SPLIT.split(normalized) if p.strip()]
    if len(parts) == 1:
        and_parts = re.split(r"\s+and\s+(?=" + _VERBS_START + r"\b)", normalized, flags=re.I)
        if len(and_parts) > 1 and not _browser(tenglish(normalized).lower()):
            parts = and_parts
    if 1 < len(parts) <= 5:
        plans = [_single(part, ctx) for part in parts]
        if all(plans) and not any(p["actions"][0]["type"] in {"ask_user", "no_action"} for p in plans):
            actions = [a for p in plans for a in p["actions"]]
            summary = " Then ".join(p["summary"].rstrip(".") + "." for p in plans)
            return {"summary": summary, "actions": actions, "intent": "MULTI_STEP_TASK", "route": "local"}
        if not any(plans):
            return None
        # Some steps are local and some need the model: let the model plan the whole request.
        return None
    return _single(original, ctx)
