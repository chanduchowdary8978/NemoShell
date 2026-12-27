from __future__ import annotations
import os
from pathlib import Path
from nemoshell.security import is_within_roots

ALLOWED = {"search_files", "open_path", "open_relative_path", "open_app", "run_script", "close_app",
           "arrange_window", "list_directory", "ask_user", "no_action", "start_service", "stop_service",
           "restart_service", "service_status", "open_url", "open_matching_file", "windows_operation", "run_powershell",
           "open_app_candidate", "file_analytics", "powershell_template", "app_control", "run_custom_command"}

# Action types a language model may emit. Everything else exists only for local code paths.
LLM_ALLOWED = ALLOWED - {"open_app_candidate", "powershell_template"}
MAX_ACTIONS = 8
READONLY_OPERATIONS = {"list_processes", "top_processes", "disk_space", "system_info", "memory_info", "cpu_info",
                       "gpu_info", "system_status", "network_info", "battery_status", "list_ports", "process_on_port",
                       "tool_version", "installed_software", "windows_service_status", "temp_cleanup_preview"}
# Files that run code when opened. A typed path to one of these needs a confirmation.
EXECUTABLE_SUFFIXES = {".exe", ".bat", ".cmd", ".com", ".ps1", ".msi", ".scr", ".vbs", ".vbe", ".js", ".jse",
                       ".wsf", ".wsh", ".hta", ".reg", ".jar", ".cpl", ".msc", ".pif", ".application", ".gadget"}
_ALLOWED_KEYS = {
    "type", "summary", "query", "path", "app", "kind", "script", "args", "row", "column", "target", "question",
    "choices", "service", "url", "browser", "operation", "name", "parent", "source", "destination", "command",
    "timeout_seconds", "limit", "sort", "pid", "port", "tool", "filter", "drive", "parts", "by", "count", "mode",
    "scope", "extensions", "min_size", "max_size", "modified_within_days", "candidate",
    "output_type", "description", "open_single",
}


def sanitize_plan(plan: object) -> dict:
    """Reduce model output to the typed shape the executor understands.

    Unknown keys, underscore-prefixed (trusted) markers and action types that only local code
    may create are removed. This is the single choke point for model output.
    """
    if not isinstance(plan, dict):
        return {"summary": "The model returned an unusable plan.", "actions": []}
    actions = []
    for raw in plan.get("actions", []) if isinstance(plan.get("actions"), list) else []:
        if not isinstance(raw, dict) or raw.get("type") not in LLM_ALLOWED:
            continue
        clean = {}
        for key, value in raw.items():
            if key.startswith("_") or key not in _ALLOWED_KEYS:
                continue
            if isinstance(value, str):
                value = value[:20000]
            elif isinstance(value, list):
                value = value[:50]
            elif isinstance(value, dict):
                continue
            clean[key] = value
        clean.pop("candidate", None)  # app candidates come from local discovery only
        actions.append(clean)
        if len(actions) >= MAX_ACTIONS:
            break
    return {"summary": str(plan.get("summary", ""))[:1000], "actions": actions}


def _executable_path(path: Path) -> bool:
    return path.suffix.lower() in EXECUTABLE_SUFFIXES

def validate_action(action: dict, roots: list[str], rows: int, columns: int) -> tuple[str, str]:
    if not isinstance(action, dict):
        return "block", "Action must be an object."
    typ = action.get("type")
    if typ not in ALLOWED:
        return "block", f"Unsupported action type: {typ}"
    if typ == "ask_user":
        return "clarify", str(action.get("question") or "Please clarify your request.")
    if typ in {"search_files", "list_directory", "no_action", "open_matching_file", "open_url", "service_status",
               "file_analytics"}:
        return "auto", "Read-only local action."
    if typ == "app_control":
        command = action.get("command")
        if command not in {"exit", "show", "hide", "status", "bar"}:
            return "block", "Unknown application control command."
        if command == "exit" and not action.get("_trusted"):
            return "confirm", "This closes NemoShell, including its background mode and global shortcut."
        return "auto", "Control the NemoShell application."
    if typ == "run_custom_command":
        return "block", "Custom commands must be expanded locally before they can run."
    if typ == "powershell_template":
        if not action.get("_trusted"):
            return "block", "Fixed PowerShell templates are only available to local routing."
        from nemoshell.sysinfo import build_powershell_template
        try:
            build_powershell_template(str(action.get("template", "")), action.get("params") or {})
        except (ValueError, TypeError) as exc:
            return "block", str(exc)
        return "auto", "Read-only fixed PowerShell template."
    if typ == "open_relative_path":
        raw = str(action.get("path", "")).strip()
        if not raw:
            return "block", "A non-empty relative or absolute path is required."
        candidate = Path(os.path.expandvars(raw)).expanduser()
        if action.get("_trusted") and candidate.is_absolute():
            # The path was typed by the user (never produced by a model), so it needs no root check.
            if not candidate.exists():
                return "clarify", f"The exact path does not exist: {candidate}"
            if candidate.is_file() and _executable_path(candidate):
                return "confirm", "This file runs code when opened."
            return "auto", "Open the exact path you typed."
        if candidate.is_absolute():
            if candidate.exists():
                return ("auto", "Open the exact existing path.") if is_within_roots(candidate, roots) else ("confirm", "The exact path is outside configured roots.")
            return "clarify", "The exact path does not exist. Check its spelling and configured drive/folder."
        for root in roots:
            base = Path(root).expanduser()
            attempts = [base / raw.replace("\\", os.sep).replace("/", os.sep)]
            parts = [x for x in raw.replace("\\", "/").split("/") if x]
            if parts and parts[0].casefold() == base.name.casefold():
                attempts.insert(0, base.joinpath(*parts[1:]))
            for item in attempts:
                if item.exists() and is_within_roots(item, [str(base)]):
                    return "auto", "Open the exact configured-root path."
        return "clarify", "The path was not found under configured roots."
    if typ == "open_path":
        path = Path(str(action.get("path",""))).expanduser()
        if not path.exists():
            return "clarify", "The requested path does not exist. Search the indexed folders?"
        if path.is_file() and _executable_path(path):
            return "confirm", "This file runs code when opened."
        if not is_within_roots(path, roots):
            return "confirm", "This path is outside your approved folders."
        return "auto", "Open an existing file or folder."
    if typ in {"open_app", "open_app_candidate"}:
        return "auto", "Launch a locally resolved application/game target."
    if typ in {"start_service", "stop_service", "restart_service"}:
        service = action.get("service")
        if not isinstance(service, str) or not service.strip():
            return "block", "A registered service name is required."
        return "confirm", "This changes the lifecycle of a registered backend. Only NemoShell-tracked processes can be stopped."
    if typ == "run_powershell":
        from nemoshell.pscheck import classify
        return classify(action.get("command"))
    if typ == "windows_operation":
        op = action.get("operation")
        if op in READONLY_OPERATIONS:
            return "auto", "Read-only Windows diagnostic."
        if op == "terminate_process":
            if not any(action.get(k) is not None for k in ("pid", "name", "port")):
                return "block", "Specify a PID, process name or port."
            return "confirm", "This ends running programs; unsaved work in them is lost. System and NemoShell processes are refused."
        if op == "create_folder":
            parent = Path(str(action.get("parent", ""))).expanduser()
            name = str(action.get("name", ""))
            if not name or Path(name).name != name or name in {".", ".."}:
                return "block", "Invalid folder name."
            if not parent.exists() or not parent.is_dir():
                return "clarify", "The destination folder does not exist."
            return "confirm", "Create a new folder in the selected Windows location."
        if op in {"copy_file", "move_file", "delete_path"}:
            source = Path(str(action.get("source") or action.get("path") or "")).expanduser()
            if not source.exists():
                return "clarify", "The source path does not exist."
            if op in {"copy_file", "move_file"}:
                destination = Path(str(action.get("destination") or "")).expanduser()
                if not destination.parent.exists():
                    return "clarify", "The destination parent directory does not exist."
            return "confirm", "This operation modifies or removes filesystem data. Confirm the exact paths."
        return "block", f"Unsupported Windows operation: {op}"
    if typ == "arrange_window":
        try:
            r, c = int(action.get("row")), int(action.get("column"))
            if not (1 <= r <= rows and 1 <= c <= columns):
                return "clarify", f"Choose a grid cell within 1-{rows} rows and 1-{columns} columns."
        except Exception:
            return "clarify", "A valid row and column are required."
        return "auto", "Move a window within the configured screen grid."
    if typ == "close_app":
        return "confirm", "Closing an application may discard unsaved work."
    if typ == "run_script":
        p = Path(str(action.get("script",""))).expanduser()
        if p.suffix.lower() not in {".py",".ps1",".bat",".cmd"}:
            return "block", "Only Python, PowerShell, BAT and CMD scripts are supported."
        if not p.exists() or not is_within_roots(p, roots):
            return "confirm", "Script is missing or outside approved folders."
        return "confirm", "Running a script can modify files or the system."
    return "block", "No policy defined for this action."
