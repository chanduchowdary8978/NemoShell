"""Static policy for AI-generated PowerShell.

classify(command) -> (mode, reason)   mode is "auto", "confirm" or "block".

The check is allow-list based: a command runs without a prompt only when every command word it
contains is known to be read-only. Anything unknown, dynamic or state-changing needs confirmation, and a short list
of credential-theft / obfuscation / security-disabling patterns is refused outright. This is a
guard-rail against model mistakes, not a sandbox: the user still reviews anything that is not clearly read-only.
"""
from __future__ import annotations

import re

MAX_LENGTH = 20000

BLOCKED_MARKERS = (
    "invoke-expression", "iex ", "iex(", "-encodedcommand", "-enc ", "-ec ", "mimikatz", "sekurlsa", "lsass",
    "disable-mp", "set-mppreference", "add-mppreference", "wevtutil cl", "clear-eventlog", "frombase64string",
    "amsiutils", "set-executionpolicy", "vssadmin delete", "bcdedit", "net user", "net localgroup",
)

# Approved-verb families that only read or format data.
READONLY_VERBS = {"get", "select", "sort", "where", "measure", "format", "group", "compare", "test", "resolve",
                  "join", "split", "convertto", "convertfrom", "convert", "foreach", "find", "search", "show",
                  "write", "out", "tee", "read", "expand", "limit"}
# Verb-Noun pairs that look read-only by verb but are not.
NOT_READONLY = {"get-credential", "get-secret", "get-storedcredential", "get-clipboard", "out-file", "tee-object",
                "out-printer", "out-gridview", "read-host", "get-secretinfo", "write-eventlog", "convertto-securestring",
                "show-command"}
APPROVED_VERBS = {"add", "approve", "assert", "backup", "block", "build", "checkpoint", "clear", "close", "compare",
                  "complete", "compress", "confirm", "connect", "convert", "convertfrom", "convertto", "copy", "debug",
                  "deny", "disable", "disconnect", "dismount", "edit", "enable", "enter", "exit", "expand", "export",
                  "find", "format", "get", "grant", "group", "hide", "import", "initialize", "install", "invoke",
                  "join", "limit", "lock", "measure", "merge", "mount", "move", "new", "open", "optimize", "out",
                  "ping", "pop", "protect", "publish", "push", "read", "receive", "redo", "register", "remove",
                  "rename", "repair", "request", "reset", "resize", "resolve", "restart", "restore", "resume",
                  "revoke", "save", "search", "select", "send", "set", "show", "skip", "split", "start", "step",
                  "stop", "submit", "suspend", "switch", "sync", "test", "trace", "unblock", "undo", "uninstall",
                  "unlock", "unprotect", "unpublish", "unregister", "update", "use", "wait", "watch", "where",
                  "write", "foreach", "tee"}
SAFE_OUT = {"out-string", "out-host", "out-null", "out-default"}
SAFE_ALIASES = {"gci", "ls", "dir", "gc", "cat", "type", "gps", "ps", "gsv", "select", "sort", "where", "?", "%",
                "foreach", "ft", "fl", "fw", "measure", "group", "gm", "gi", "gp", "gcm", "gl", "pwd", "sls", "gwmi",
                "echo", "write", "oh", "gdr", "gcim", "gal", "ghy", "h", "gu", "gv", "gmo", "man", "help", "sleep"}
KEYWORDS = {"if", "else", "elseif", "foreach", "for", "while", "do", "switch", "try", "catch", "finally", "return",
            "param", "break", "continue", "begin", "process", "end", "until", "in", "not", "and", "or", "function",
            "filter", "trap", "throw", "exit", "true", "false", "null"}
# External programs that only report information (checked with their arguments below).
READONLY_EXES = {"ipconfig", "netstat", "tasklist", "systeminfo", "hostname", "whoami", "nvidia-smi", "ping",
                 "tracert", "nslookup", "getmac", "driverquery", "where", "where.exe", "nvcc", "arp", "route",
                 "pathping", "ver", "set", "quser", "fsutil", "wmic"}
EXES_WITH_ARG_LIMITS = {
    "python": {"--version", "-v", "-V", "-c"}, "py": {"--version", "-V", "--list", "-0"},
    "node": {"--version", "-v"}, "npm": {"--version", "-v", "ls", "list", "root", "config"}, "pip": {"--version", "list", "show", "freeze", "check"},
    "git": {"--version", "status", "log", "branch", "remote", "diff", "show", "rev-parse", "config", "describe", "tag", "stash"},
    "docker": {"--version", "version", "ps", "images", "info", "stats", "inspect", "logs", "volume", "network"},
    "wsl": {"--list", "-l", "--status", "--version", "-v"}, "dotnet": {"--version", "--info", "--list-sdks", "--list-runtimes"},
    "java": {"-version", "--version"}, "go": {"version", "env"}, "cargo": {"--version"}, "rustc": {"--version"},
}
# Arguments that turn an otherwise read-only exe into a change.
EXE_WRITE_WORDS = {"rm", "remove", "delete", "clean", "reset", "checkout", "push", "pull", "commit", "prune", "kill", "stop",
                   "rmi", "rm", "install", "uninstall", "add", "create", "set", "-x", "-xdf", "restart", "start", "run", "exec"}
SAFE_STATIC_TYPES = {"math", "string", "datetime", "convert", "timespan", "guid", "regex", "array", "int", "int32",
                     "int64", "long", "double", "decimal", "version", "uri", "char", "bool", "byte", "single",
                     "system.math", "system.string", "system.datetime", "system.convert", "system.io.path", "io.path",
                     "system.timespan", "system.guid", "system.version", "system.uri", "text.regularexpressions.regex",
                     "system.text.regularexpressions.regex", "environment", "system.environment", "console",
                     "system.net.dns", "net.dns", "net.ipaddress", "system.net.ipaddress", "ordered", "pscustomobject"}
PRIVILEGE_MARKERS = ("-verb runas", "runas ", "start-process", "sudo ", "gsudo", "psexec")
_WORD = re.compile(r"(?<![\w$.\-])([A-Za-z]+)-([A-Za-z][\w]*)")


def _strip_literals(text: str) -> str:
    """Blank out single-quoted strings (pure data) and comments so they cannot trip the pattern checks."""
    text = re.sub(r"<#.*?#>", " ", text, flags=re.S)
    out, i, n = [], 0, len(text)
    while i < n:
        ch = text[i]
        if ch == "'":
            j = i + 1
            while j < n:
                if text[j] == "'" and j + 1 < n and text[j + 1] == "'":
                    j += 2
                    continue
                if text[j] == "'":
                    break
                j += 1
            out.append("''")
            i = j + 1
        elif ch == "#" and (i == 0 or text[i - 1] in " \t\r\n;{("):
            while i < n and text[i] != "\n":
                i += 1
        else:
            out.append(ch)
            i += 1
    return "".join(out)


def _command_words(text: str) -> list[str]:
    """First word of every statement / pipeline segment / script block."""
    words = []
    for segment in re.split(r"[;|\n{}()]|&&|\|\||\$\(", text):
        segment = segment.strip()
        segment = re.sub(r"^(?:\$\w+(?::\w+)?\s*(?:[+\-*/]?=)\s*)", "", segment)  # "$x = <command>"
        segment = segment.lstrip("&. ").strip()
        if not segment or re.match(r"^\w+\s*=", segment):  # hashtable entries such as Name=... / Expression=...
            continue
        first = re.match(r"[^\s]+", segment)
        if first:
            words.append(first.group(0))
    return words


def _verb_noun_hits(text: str) -> list[tuple[str, str]]:
    return [(m.group(1).lower(), f"{m.group(1)}-{m.group(2)}") for m in _WORD.finditer(text)
            if m.group(1).lower() in APPROVED_VERBS]


def classify(command: object) -> tuple[str, str]:
    if not isinstance(command, str) or not command.strip():
        return "block", "A non-empty PowerShell command is required."
    if len(command) > MAX_LENGTH:
        return "block", "The generated PowerShell script is too long. Break the task into smaller steps."
    lowered = command.casefold()
    if any(marker in lowered for marker in BLOCKED_MARKERS):
        return "block", ("This command contains a credential-access, obfuscation, security-disable, log-wiping or "
                         "system-lockdown pattern that NemoShell will not execute.")
    text = _strip_literals(command)
    low = text.casefold()
    changes: list[str] = []

    if any(m in low for m in PRIVILEGE_MARKERS):
        return "confirm", ("This command can launch programs or request administrator rights. NemoShell never elevates "
                           "automatically; review it carefully.")
    if "`" in text:
        changes.append("escaped/obfuscated text (backtick)")
    if re.search(r"(?<![\w$])[&.]\s*[\$\(\"@\[]", text):
        changes.append("dynamic command invocation")
    if re.search(r"(?<![\d&<>-])>{1,2}\s*(?!\s*\$null|&\d)\S", text) and not re.search(r"\d>&\d|\d?>\s*\$null", text):
        changes.append("redirection to a file")
    for m in re.finditer(r"\[([\w.]+)\]\s*::", text):
        if m.group(1).lower() not in SAFE_STATIC_TYPES:
            changes.append(f"[{m.group(1)}]::")
    if re.search(r"\b(?:Add-Type|New-Object)\b", text, re.I):
        changes.append("object/type creation")

    for verb, name in _verb_noun_hits(text):
        nl = name.lower()
        if nl in SAFE_OUT:
            continue
        if verb not in READONLY_VERBS or nl in NOT_READONLY:
            changes.append(name)

    for word in _command_words(text):
        w = word.strip("\"'")
        wl = w.lower()
        if not w or wl in KEYWORDS or w[0] in "$[@-!0123456789\"'" or w in {"=", "+", "*", "/", "%", "?"}:
            if w in {"%", "?"}:
                continue
            continue
        if _WORD.fullmatch(w):
            continue  # already judged by verb above
        if wl in SAFE_ALIASES:
            continue
        base = wl[:-4] if wl.endswith(".exe") else wl
        if base in READONLY_EXES or wl in READONLY_EXES:
            if base in {"wmic", "fsutil", "route", "set"}:
                changes.append(w)  # these can change state
            continue
        if base in EXES_WITH_ARG_LIMITS:
            args_part = text[text.lower().find(wl) + len(wl):].split("|")[0].split(";")[0].split()
            first_arg = args_part[0].lower() if args_part else ""
            if first_arg in {a.lower() for a in EXES_WITH_ARG_LIMITS[base]} and not (
                    {a.lower() for a in args_part} & EXE_WRITE_WORDS):
                continue
            changes.append(f"{w} {first_arg}".strip())
            continue
        changes.append(w)

    if changes:
        unique = list(dict.fromkeys(changes))[:6]
        return "confirm", ("Review the exact PowerShell command. It is not recognised as read-only (" + ", ".join(unique) +
                           "), so it may change files, processes, services, registry or system settings.")
    return "auto", "Read-only PowerShell."
