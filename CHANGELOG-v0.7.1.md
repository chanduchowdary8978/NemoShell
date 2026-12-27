# NemoShell 0.7.1 — fixes from the first Windows test run

First Windows run of 0.7.0 (Python 3.12.10, Windows): 129 passed, 1 skipped, 6 failed. Every failure is addressed below.

## Product bugs fixed
- **`open <indexed folder or file name>` went to the AI** whenever any installed app weakly matched the name (Start Menu has many). A weak app match (score < 0.88) no longer blocks an exact indexed name; a strong match still launches the app. Regression test added.
- **Command bar: `UpdateLayeredWindowIndirect failed … The parameter is incorrect.`** printed by Windows. Cause: drop-shadow graphics effect on a translucent top-level window. Removed the effect (thin border remains). *Not verified on Windows after the change — please confirm the message is gone.*
- **Single-instance message forwarding** relied on a blocking read that did not deliver on Windows named pipes; now event-driven.
- `python.exe`/`pythonw.exe` removed from the protected-process list (NemoShell's own PID is still protected; terminate always asks for confirmation). Killing a stuck dev server by name now works.

## Test-suite bugs fixed (these also touched your real profile — see below)
- Tests did not isolate `platformdirs` paths (it ignores `XDG_*` on Windows), so the GUI/commands/aliases tests **read and wrote your real NemoShell config and data**. An autouse fixture now redirects every config/data directory to a temp folder.
- Removed `test_no_secrets_or_venv_tracked_in_tree` (fails in any dev tree that has a `.venv`; the ZIP is checked at packaging time instead).
- Terminate test used `python.exe`, which was (intentionally, then) protected; now covered by separate protected-name and kill-child tests.

## Possible leftovers in your real profile from the 0.7.0 test run
The 0.7.0 suite ran against your real per-user folders. It may have: added a custom command named `dev` to `commands.json`; **replaced `app_aliases.json` with a single alias `myed → notepad`**; added a `ghost` entry to `app_resolution_cache.json`; and appended test requests ("cpu and ram", …) to `history.jsonl`. It did not change settings.json, services.json, credentials or the file index. Cleanup commands are in the release notes of the reply that delivered this build.

## Version
0.7.0 → 0.7.1 (so the two builds can be told apart). Anything pinning "0.7.0" must be updated.
