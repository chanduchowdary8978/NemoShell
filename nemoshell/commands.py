"""User-defined custom commands.

A custom command is data, not code. It compiles to the same typed actions the rest of
NemoShell uses, so every step still passes through the action policy. There is no field
that accepts free-form shell text except an explicit `powershell` command, which always
requires confirmation and cannot contain argument placeholders.
"""
from __future__ import annotations

import json
import os
import re
import tempfile
from dataclasses import asdict, dataclass, field
from pathlib import Path
from urllib.parse import quote_plus

from platformdirs import user_config_dir

NAME_PATTERN = re.compile(r"^[a-z0-9][a-z0-9_-]{0,31}$")
RESERVED = {"exit", "quit", "help", "history", "status", "settings", "main", "window", "show", "hide", "open",
            "find", "search", "run", "start", "stop", "close", "launch", "cancel", "clear"}
EXECUTION_TYPES = ("app", "path", "url", "service", "operation", "script", "powershell", "sequence")
STEP_TYPES = {"open_app", "open_relative_path", "open_url", "start_service", "stop_service", "restart_service",
              "service_status", "windows_operation", "run_powershell", "run_script", "search_files",
              "open_matching_file", "file_analytics", "powershell_template"}
SHORTCUT_PATTERN = re.compile(r"^(?:(?:ctrl|alt|shift|win)\+)+[a-z0-9]$|^(?:(?:ctrl|alt|shift|win)\+)+(?:f(?:[1-9]|1[0-2])|space)$", re.I)
_PLACEHOLDER = re.compile(r"\{([a-z][a-z0-9_]*)\}")


class CommandError(ValueError):
    pass


@dataclass
class CustomCommand:
    name: str
    execution_type: str = "sequence"
    description: str = ""
    aliases: list[str] = field(default_factory=list)
    target: str = ""                       # app name / path / url / service / operation / script / powershell text
    action: str = "start"                  # service: start | stop | restart | status
    params: dict = field(default_factory=dict)  # extra fields for operation steps
    steps: list[dict] = field(default_factory=list)  # for execution_type == "sequence"
    args: list[str] = field(default_factory=list)    # names usable as {name} placeholders
    shortcut: str = ""
    confirm: bool = False

    def to_json(self) -> dict:
        return asdict(self)


def commands_path() -> Path:
    return Path(user_config_dir("NemoShell")) / "commands.json"


def _substitute(value, values: dict[str, str], quote: bool):
    if isinstance(value, str):
        def repl(match: re.Match) -> str:
            raw = values.get(match.group(1), "")
            return quote_plus(raw) if quote else raw
        return _PLACEHOLDER.sub(repl, value)
    if isinstance(value, list):
        return [_substitute(v, values, quote) for v in value]
    if isinstance(value, dict):
        return {k: _substitute(v, values, quote) for k, v in value.items()}
    return value


def compile_command(cmd: CustomCommand, values: dict[str, str] | None = None, raw: bool = False) -> list[dict]:
    """Turn a command into typed actions. Placeholders use {name}; values are never evaluated."""
    values = values or {}
    kind = cmd.execution_type
    if kind == "app":
        steps = [{"type": "open_app", "app": cmd.target}]
    elif kind == "path":
        steps = [{"type": "open_relative_path", "path": cmd.target, "_trusted": True}]
    elif kind == "url":
        steps = [{"type": "open_url", "url": cmd.target, "browser": cmd.params.get("browser", "default")}]
    elif kind == "service":
        steps = [{"type": f"{cmd.action}_service" if cmd.action != "status" else "service_status", "service": cmd.target}]
    elif kind == "operation":
        steps = [{"type": "windows_operation", "operation": cmd.target, **cmd.params}]
    elif kind == "script":
        steps = [{"type": "run_script", "script": cmd.target, "args": list(cmd.params.get("args", []))}]
    elif kind == "powershell":
        steps = [{"type": "run_powershell", "command": cmd.target}]
    else:
        steps = [dict(step) for step in cmd.steps]
    compiled = []
    for step in steps:
        out = {}
        for key, val in step.items():
            quote = step.get("type") == "open_url" and key == "url"
            keep = raw or step.get("type") == "run_powershell"
            out[key] = val if keep else _substitute(val, values, quote)
        # Anything the user typed into their own command file is trusted data, but the
        # underscore marker is only ever set here, never copied from a model response.
        compiled.append(out)
    return compiled


def validate_command(cmd: CustomCommand, existing: dict[str, CustomCommand] | None = None,
                     check_policy=None) -> list[str]:
    """Return a list of problems; empty means the command can be saved."""
    problems: list[str] = []
    existing = existing or {}
    if not NAME_PATTERN.match(cmd.name or ""):
        problems.append("Name must be 1-32 characters: lowercase letters, digits, '-' or '_', starting with a letter or digit.")
    if cmd.name in RESERVED:
        problems.append(f"'{cmd.name}' is reserved by NemoShell.")
    if cmd.execution_type not in EXECUTION_TYPES:
        problems.append(f"Execution type must be one of: {', '.join(EXECUTION_TYPES)}.")
        return problems
    taken = {}
    for other in existing.values():
        if other.name == cmd.name:
            continue
        for label in [other.name, *other.aliases]:
            taken[label.casefold()] = other.name
    for label in [cmd.name, *cmd.aliases]:
        if label != cmd.name and not NAME_PATTERN.match(label.casefold()):
            problems.append(f"Alias '{label}' is not a valid name.")
        if label.casefold() in RESERVED and label != cmd.name:
            problems.append(f"Alias '{label}' is reserved.")
        if label.casefold() in taken:
            problems.append(f"'{label}' is already used by the command '{taken[label.casefold()]}'.")
    if cmd.shortcut and not SHORTCUT_PATTERN.match(cmd.shortcut.strip()):
        problems.append("Shortcut must look like Ctrl+Alt+K (modifiers plus one letter, digit, F-key or Space).")
    for name in cmd.args:
        if not re.fullmatch(r"[a-z][a-z0-9_]*", name):
            problems.append(f"Argument name '{name}' is invalid.")
    if cmd.execution_type == "sequence" and not cmd.steps:
        problems.append("A sequence needs at least one step.")
    if cmd.execution_type != "sequence" and not cmd.target.strip():
        problems.append("A target is required.")
    if cmd.execution_type == "service" and cmd.action not in {"start", "stop", "restart", "status"}:
        problems.append("Service action must be start, stop, restart or status.")
    if len(cmd.steps) > 10:
        problems.append("A sequence can have at most 10 steps.")
    if problems:
        return problems
    dummy = {name: "x" for name in cmd.args}
    try:
        compiled = compile_command(cmd, dummy)
    except Exception as exc:  # defensive: malformed hand-edited JSON
        return [f"Could not compile the command: {exc}"]
    declared = set(cmd.args)
    for i, step in enumerate(compiled, 1):
        if not isinstance(step, dict) or step.get("type") not in STEP_TYPES:
            problems.append(f"Step {i}: type '{step.get('type') if isinstance(step, dict) else step}' is not allowed.")
            continue
        for key, val in step.items():
            if key.startswith("_") and cmd.execution_type == "sequence":
                problems.append(f"Step {i}: field '{key}' is reserved.")
    for i, step in enumerate(compile_command(cmd, raw=True), 1):
        if isinstance(step, dict) and step.get("type") == "run_powershell" and _PLACEHOLDER.search(str(step.get("command", ""))):
            problems.append(f"Step {i}: PowerShell commands cannot contain {{placeholders}}; that would allow injection.")
    raw_text = json.dumps([cmd.target, cmd.params, cmd.steps])
    for used in _PLACEHOLDER.findall(raw_text):
        if used not in declared:
            problems.append(f"Placeholder {{{used}}} is not declared in 'args'.")
    if check_policy and not problems:
        for i, step in enumerate(compiled, 1):
            mode, reason = check_policy(step)
            if mode == "block":
                problems.append(f"Step {i} is blocked by policy: {reason}")
    return problems


class CommandStore:
    def __init__(self, path: Path | None = None):
        self.path = Path(path) if path else commands_path()
        self.commands: dict[str, CustomCommand] = {}
        self.load_error: str | None = None
        self.load()

    def load(self) -> None:
        self.commands = {}
        self.load_error = None
        if not self.path.exists():
            return
        try:
            raw = json.loads(self.path.read_text(encoding="utf-8"))
            items = raw.get("commands", raw) if isinstance(raw, dict) else raw
            if isinstance(items, dict):
                items = [{"name": k, **v} for k, v in items.items() if isinstance(v, dict)]
            for item in items if isinstance(items, list) else []:
                fields = {k: v for k, v in item.items() if k in CustomCommand.__dataclass_fields__}
                cmd = CustomCommand(**fields)
                self.commands[cmd.name] = cmd
        except Exception as exc:
            self.load_error = f"commands.json could not be read: {exc}"
            try:
                import shutil
                shutil.copy2(self.path, self.path.with_suffix(".json.bak"))
            except OSError:
                pass

    def save(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        payload = json.dumps({"version": 1, "commands": [c.to_json() for c in self.commands.values()]},
                             indent=2, ensure_ascii=False)
        fd, temporary = tempfile.mkstemp(prefix="commands-", suffix=".tmp", dir=str(self.path.parent))
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as handle:
                handle.write(payload)
            os.replace(temporary, self.path)
        finally:
            try:
                os.unlink(temporary)
            except OSError:
                pass

    def upsert(self, cmd: CustomCommand, check_policy=None) -> list[str]:
        problems = validate_command(cmd, self.commands, check_policy)
        if not problems:
            self.commands[cmd.name] = cmd
            self.save()
        return problems

    def delete(self, name: str) -> bool:
        if name in self.commands:
            del self.commands[name]
            self.save()
            return True
        return False

    def names(self) -> list[str]:
        out = []
        for cmd in self.commands.values():
            out.append(cmd.name)
            out.extend(cmd.aliases)
        return sorted(set(out))

    def match(self, text: str) -> tuple[CustomCommand, dict[str, str]] | None:
        """Match `name`, `/name`, `cmd name` or `name arg...`. Extra words fill the declared args in order."""
        words = text.strip().split()
        if not words:
            return None
        if words[0].lower() in {"cmd", "command"} and len(words) > 1:
            words = words[1:]
        head = words[0].lstrip("/").casefold()
        for cmd in self.commands.values():
            if head == cmd.name.casefold() or head in {a.casefold() for a in cmd.aliases}:
                rest = words[1:]
                values: dict[str, str] = {}
                for i, arg in enumerate(cmd.args):
                    if i == len(cmd.args) - 1:
                        values[arg] = " ".join(rest[i:])
                    elif i < len(rest):
                        values[arg] = rest[i]
                if rest and not cmd.args:
                    return None  # "gpu is slow today" must not trigger the `gpu` command
                return cmd, values
        return None
