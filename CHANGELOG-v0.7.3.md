# NemoShell 0.7.3 — AI-first command execution and matrix file selection

## Intentional behaviour change
- Requests now go to the configured AI provider first (`routing_mode = "ai_first"`, default). `"local_first"` restores 0.7.0 routing. The local router is kept as a fallback when the AI cannot be consulted.

## Added
- `pscheck.py` (PowerShell policy), `pwsh.py` (runner: separate stdout/stderr, exit code, timeout, cancel, process-tree kill, output parsing), `cmdcache.py` (optional command cache), `previews.py` + `matrix.py` (5×6 result grid, lazy previews, keyboard/mouse, multi-select, reveal in folder).
- Settings: request handling, command cache on/off, clear cache, quit completely. CLI: `--quit`.
- New config keys: `routing_mode`, `command_cache_enabled`. New file: `command_cache.json` (data dir).
- Tests: 110 new (AI-first, cache, execution, matrix, previews, end-to-end GUI with a mocked provider).

## Fixed
- Opening a nonexistent exact path reported success; it now fails and opens nothing.
- Test-only: single-instance test crashed intermittently at teardown (QObject created on a worker thread).

## Preserved
Credentials, settings, index, services, custom commands, hotkey (e.g. Ctrl+Alt+Y stays as configured), background mode.

## Not verified (no Windows/real provider here)
Real PowerShell 5.1 execution of the `-File` wrapper and exit codes (3 Windows-only tests will run on your machine), real AI provider output quality, hotkey/background behaviour, matrix rendering and scrolling on Windows with large results. The earlier 0.7.1/0.7.2 fixes are also still unconfirmed on Windows.

## Update note
Your setup script may check for the version string `0.7.2`; change it to `0.7.3`. No EXE/installer is produced.
