# NemoShell — Testing and Verification

## Test inventory

The repository contains pytest coverage for:
- intent classification and action planning;
- AI-first request handling and local routing;
- application discovery and command handling;
- file indexing, migration and path resolution;
- conversation memory and follow-up selection;
- policy and PowerShell validation;
- executor behaviour and fallback paths;
- service intents;
- Windows discovery and operations;
- GUI, matrix and end-to-end flows.

See the individual modules under \`tests/\` for the exact assertions.

## Run locally

\`\`\`powershell
.\\.venv\\Scripts\\python.exe -m compileall -q .\\nemoshell
.\\.venv\\Scripts\\python.exe -m pytest -q
\`\`\`

## Verification boundary

The repository contains an automated test suite and the source history includes test-oriented fixes. This documentation does not assert a fresh full-suite pass on every Windows configuration. The following require testing on the actual target machine:

- PySide6 GUI rendering, DPI and multi-monitor behaviour;
- Windows Credential Manager/keyring integration;
- Start Menu, registry, Steam and Epic application discovery;
- filesystem permissions, reparse points and large-drive indexing;
- global hotkey and tray lifecycle;
- PowerShell confirmation, timeout, cancellation and process behaviour;
- service startup, health checks and safe process termination;
- optional online voice recognition.

## Suggested release gate

1. Run compileall and pytest.
2. Exercise exact-path and ambiguous-file workflows.
3. Test app/game launch separately from folder search.
4. Test service lifecycle using a disposable local service.
5. Test read-only and state-changing PowerShell commands; verify confirmation and actual exit codes.
6. Test interruption, timeout, cancellation and provider failures.
7. Confirm credentials and user data are not committed.
8. Record OS build, Python version and test output for each release.

Do not describe an unexecuted test as passed.
