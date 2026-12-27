# Security and execution boundaries

- The LLM is an untrusted planner; it does not supply executable paths for app launch.
- Application/game launch targets are resolved from local Windows discovery sources (Start Menu, registry metadata, Steam manifests and Epic manifests).
- Action types are allowlisted and validated locally.
- File/script paths are checked against configured roots where applicable; operations outside approved roots require explicit approval or are not available to the typed executor.
- Registered service commands are supplied by the user in a local registry, launched with `shell=False`, and tracked by process identity. Stop operations are limited to NemoShell-managed processes.
- Read-only actions can run automatically. Mutations, service lifecycle changes, closing applications and all general PowerShell commands require confirmation.
- PowerShell is run as the current Windows user without automatic elevation. Review the exact command; confirmation is not a sandbox.
- Selected credential-access, obfuscation, security-disable and log-wiping patterns are blocked.
- API keys are stored through the OS credential store; they are not written to `settings.json`.
- Conversation context is stored locally and can be cleared from the GUI. The conversation store does not contain provider credentials by design.
- File indexing stores metadata only. Full document text extraction is not part of this release.

## 0.7.0 additions
- Model output is reduced by `sanitize_plan`; `_trusted` markers and local-only action types cannot come from the model.
- Typed absolute paths from the user are trusted but executable file types (.exe, .bat, .ps1 …) still require confirmation.
- Process termination always requires confirmation, refuses protected system processes and NemoShell itself.
- Read-only PowerShell templates (event errors, scheduled tasks, registry query) validate their parameters; the Security event log is refused.
- Custom commands are validated and cannot hold unrestricted shell text except `powershell` commands, which are always confirmed and cannot use placeholders.
- Voice is opt-in and uploads audio to Google's recognizer; logs redact API keys.

## 0.7.3 additions
- AI-first: model output always passes `sanitize_plan` and `policy.validate_action`; `run_powershell` is classified by `pscheck` (allow-list: auto / confirm / block). Blocked: Invoke-Expression, encoded commands, credential dumping, event-log wiping, execution-policy and Defender changes, user-account changes, dynamic invocation. Unknown commands need confirmation. NemoShell never elevates.
- PowerShell is started without a shell string: the command is written to a temporary script and run with `-NoProfile -NonInteractive -File`, with stdout/stderr captured separately (8 MB cap), a timeout and process-tree kill on timeout/cancel.
- The command cache stores sanitized plans only (never output) and is re-validated on every use.
- Command output stays local: only the first 700 characters are kept as conversation context, history stores 300 redacted characters, and file contents/previews are never sent to the model.
- A model-supplied path is trusted only if it literally appears in the user's request; otherwise policy still confirms paths outside approved folders.
