# NemoShell 0.7.0 ("Next") — changelog

Engineering upgrade of 0.6.1. Not a rewrite: the planner, policy, executor, index, services and credential code are kept and extended.
**Windows validation status: nothing in this build has been run on Windows yet.** See "Verification status".

## Why
0.6.1 sent almost every request to the LLM first, asked for confirmation on paths the user typed exactly, had no CPU/GPU/port/analytics capabilities,
no global command bar, and always lived in the tray. 0.7.0 makes simple requests local and instant and adds the missing surfaces.

## Added
- **Deterministic router (`router.py`)** runs before any LLM call. Exact/clipboard paths, apps, browsers, CPU/RAM/GPU/disk/battery/ports/processes, tool versions,
  largest/smallest/recent files, size/extension filters, duplicates, folder sizes, content search, project discovery, registered services, custom commands and
  app control are resolved locally. Multi-step requests split on `;`, `then`, `after that`. Everything it does not recognise goes to the LLM, unchanged.
- **Metrics (`metrics.py`)**: every request records route (local/AI), intent, classify/LLM/exec/total latency and LLM call count to `history.jsonl`
  (trimmed at 1 MB). Shown as a badge in the UI and summarised in Diagnostics. Logs are redacted (API keys/tokens) and written to `logs/nemoshell.log`.
- **Typed results (`result.py`)**: `CapabilityResult(success, message, data, error, duration_ms, verified, warnings)`.
- **System capabilities (`sysinfo.py`)**: CPU, RAM, GPU (nvidia-smi, then CIM), disk, battery, top processes, process on port, safe process termination
  (protected-process list, never self, always confirmed), tool versions from a fixed allowlist (python, node, git, docker, wsl, nvcc…), installed software,
  Windows service status, temp-cleanup *preview* (deletes nothing), fixed read-only PowerShell templates (event errors, scheduled tasks, registry query;
  parameters validated, Security log refused). Missing pieces return partial results with warnings.
- **File analytics (`analytics.py`)**: indexed (SQLite) or bounded live-scan (60 s budget, cancellable) largest/smallest/recent/oldest, extension and size filters,
  duplicate names, folder sizes, bounded text-content search. LIKE wildcards in paths are escaped.
- **Fuzzy / typo-tolerant search** fallback in `FileIndex` and the executor.
- **Custom commands (`commands.py`)** with a Commands page: app/path/url/service/operation/script/powershell/sequence, aliases, `{arg}` placeholders
  (URL values are URL-encoded; placeholders are refused in PowerShell), optional global shortcut, optional confirmation. Validated against name rules,
  reserved words, alias collisions and the action policy. Not a shell: steps are the typed actions the executor already understands.
  Stored atomically in `commands.json`; a corrupt file is kept as `.bak`. See `commands.example.json`.
- **App aliases and resolution cache**: Settings → App Aliases; verified resolutions cached 10 min in memory and persisted (re-verified on use).
- **Global command bar (`cmdbar.py`)**: frameless floating bar; default **Ctrl+Alt+Space** (configurable); Enter runs, Esc closes, Up/Down history,
  autocomplete of custom commands, inline confirm for sensitive actions, numbered choice lists, expandable details (Ctrl+Down), latency badge.
- **Hotkeys (`hotkey.py`)**: Win32 `RegisterHotKey` on its own thread. Conflicts are reported (Diagnostics + status), never fatal.
- **Background mode** (Settings → General, off by default): closing the window keeps NemoShell running *only if* the shortcut registered (or a tray icon is on);
  otherwise closing quits. No tray icon by default; the tray is forced on if background mode is on but the shortcut failed. `--background`, `--show`, `--bar`
  flags; a second launch forwards `show`/`bar` to the running instance (single-instance guard). Exit: type `exit` in the bar/assistant, tray menu if enabled, or
  `scripts\stop_nemoshell.ps1` as a last resort. Other commands: `show main window`, `hide`, `status`.
- **Voice (`voice.py`)** — **off by default**, one clip per activation, visible REC indicator, push-to-talk, never continuous. Recognition uses Google's online
  service (audio is uploaded); this is disclosed in Settings → Voice.
- **GUI rewrite** on the same PySide6 stack: sidebar with Assistant, History, Commands, Projects, Monitor, Settings (AI Provider, General, Voice, File Cache,
  App Aliases, Services), Diagnostics; dark/light theme.
- Startup entry uses `pythonw.exe` when present (no console window at sign-in).

## Fixed
- `open <app>` printed `✓ None` (launcher returned nothing); it now returns a message.
- Exact absolute paths typed by the user no longer ask for confirmation (executable types such as `.exe/.bat/.ps1` still do).
- `find my largest 10 files in D drive` was mis-parsed as a filename search.
- A corrupt `settings.json` silently reset everything; it is now backed up and unknown provider keys no longer discard the file. Settings saves are atomic.
- Older index DBs lacking the `parent` column are upgraded in place.
- Whole-inventory scan on every app launch (now cached).

## Security
LLM output passes `sanitize_plan`: unknown keys, `_`-prefixed trust markers and local-only action types (`app_control`, `open_app_candidate`, `powershell_template`)
are stripped. `_trusted` is only set by local code. API keys stay in Windows Credential Manager and are never logged. No auto-elevation; subprocesses use argument
lists; operations have timeouts. `.venv`, `.env`, databases, settings, custom commands and service registrations are never touched by upgrade or ZIP.

## Intentional behaviour changes
- "open custom projects" and similar plain phrases now resolve locally (index/entity lookup) instead of via the LLM.
- Without an API key, unrecognised requests return a guidance message instead of an error. Local commands work with no provider at all.
- Closing the window quits the app unless background mode is on and a way back exists (0.6.1 always hid to tray).
- The tray icon is off by default.

## Migration
- Index DB: `PRAGMA user_version` 1 → 2 (adds size/mtime indexes, adds `parent` if missing). Automatic, data kept. Old rows without `parent` are refreshed by **Index now**.
- New settings keys get defaults. No API-key re-entry. New files `commands.json`, `app_aliases.json`, `app_resolution_cache.json`, `history.jsonl`, `logs/` are created on demand.
- New dependency: none (psutil was already listed). Voice extras remain optional (`requirements-voice.txt`).

## Known limitations / not done
- **Not validated on Windows.** See below.
- Stale index rows are not bulk-pruned; they are removed when a verification fails. "Index now" adds/updates but does not delete vanished entries in bulk.
- No document-content index; content search is a bounded live text scan.
- Per-command global shortcuts are implemented but untested beyond the fake-API unit test.
- Voice depends on the online recognizer and PyAudio.
- GPU info needs `nvidia-smi` (NVIDIA) or falls back to CIM names only.
- `open_app_candidate` choices made in the GUI bypass policy (they come from local discovery, not the LLM).
- No EXE/MSI/installer, auto-start registration beyond the existing optional setting, code signing or auto-update (deferred to the next phase by request).

## Verification status
| Area | Unit/integration (Linux, offscreen Qt) | Windows run | Notes |
|---|---|---|---|
| Router, policy, sanitize, custom commands, analytics, migration, config hardening, metrics | 136 tests pass | not run | pure logic |
| psutil CPU/RAM/ports/terminate | passes on Linux | not run | |
| GPU, installed software, services, event/registry templates | not testable on Linux | **not run** | PowerShell/CIM paths |
| Global hotkey | fake Win32 adapter only | **not run** | real `RegisterHotKey` unverified |
| Command bar, main window, themes | offscreen render + keyboard-flow tests | **not run** | Windows focus-stealing behaviour unverified |
| Background mode, single instance, tray, startup | logic tested | **not run** | |
| App/game launching (Start Menu, Steam, Epic) | 0.6.1 unit tests | **not run** | |
| Credential Manager | unchanged code | **not run** | |
| Voice | not tested (no mic) | **not run** | |
