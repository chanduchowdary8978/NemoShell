# NemoShell 0.7.3

**NemoShell is a natural-language Windows desktop and development assistant.** It turns English/Tenglish requests into typed actions, resolves targets against local Windows state, validates the requested operation, executes it in the background, and reports the actual result.

It is deliberately broader than a file opener: file/folder intelligence, application and game launch, backend lifecycle management, browser automation, Windows diagnostics, and a general PowerShell capability path are first-class features.

## Core architecture

```text
Natural language (English / Tenglish)
                 |
                 v
        Intent classification (LLM)
                 |
                 v
          Entity resolution
       /       |        |       \
      v        v        v        v
   Files    Apps/Games Services Browser
      \        |        |       /
       \       |        |      /
        +------v--------v-----+
               Action policy
                    |
                    v
          Background execution
                    |
                    v
          Verified user feedback
```

**0.7 routing:** a deterministic router (`nemoshell/router.py`) handles exact paths, known apps, CPU/RAM/GPU/disk/process/port questions, file analytics, registered services and custom commands locally with no LLM call. Only requests it cannot classify go to the model, and model output is sanitised before use. Each request shows a `local` or `AI` latency badge; Diagnostics summarises the split. Details: [`CHANGELOG-v0.7.0.md`](CHANGELOG-v0.7.0.md).

The model chooses the intended action when the router does not. Local components resolve files, installed applications and registered services. The executor does not trust model-generated executable paths. Every operation goes through an action policy; mutations and arbitrary PowerShell are confirmed in the GUI.

## 1. File and folder intelligence

- Add a folder or a drive root such as `D:\` in **Settings → File Cache**.
- Each configured root is walked recursively. Nested files and folders do not need separate configuration.
- Metadata is stored persistently in SQLite: name, normalized name, path, parent, extension, size, modified time and directory/file type.
- Search uses SQLite first, then searches approved roots on a miss, and finally searches accessible drives when necessary.
- Exact basename, prefix and multi-token matching are ranked ahead of weaker partial matches.
- Windows Recent shortcuts are suppressed in ordinary filename results to reduce noisy matches.
- An exact relative or absolute path bypasses fuzzy search and is resolved as a path.
- A unique high-confidence match opens directly. Ambiguous results are numbered; replies such as `1`, `first one`, or `open the second one` continue the pending selection.
- Deleted/stale records are removed when encountered during open resolution.
- A recursive filesystem watcher maintains metadata for changes it receives; use **Index now** for a full reconciliation scan.

**Drive indexing rule:** adding `D:\` indexes its nested user/project trees recursively. Protected OS-managed directories, reparse/symlink directories and inaccessible locations are skipped. Adding a drive root does not require adding each child folder. Indexing metadata is not the same as extracting every PDF/Word file's contents: full document-content indexing is not included in this build.

## 2. Application and game management

`open GTA V` means launch the game, not search for folders. `open GTA V folder` explicitly means find a folder; `find GTA V files` means search files.

On Windows the local application resolver checks Start Menu shortcuts, installed-app registry metadata, Steam library manifests and Epic Games manifests. Built-in aliases cover common Windows applications and tools, including VS Code, Brave, Chrome, Edge, Firefox, Explorer, Terminal, Notepad, Task Manager and Device Manager.

Examples:

```text
open code
open brave
open GTA V
launch Spotify
open Task Manager
open File Manager
open my NemoShell project in VS Code
```

If several installed launch targets match, NemoShell asks you to select one. If an application cannot be resolved locally, it reports that rather than silently opening a similarly named folder.

## 3. Backend and development management

Register each project under **Settings → Services**. The registry is stored per-user in the NemoShell configuration directory; the GUI shows its exact path. An entry contains:

- executable path or executable name
- argument array (not a shell command string)
- working directory
- optional health-check URL
- optional browser/frontend URL

NemoShell supports start, status, stop and restart for registered services. It launches with `shell=False`, tracks the started process identity, checks the configured health URL, and opens the configured URL in Brave/default browser. It only terminates processes it launched and still recognizes as the same process; it does not kill arbitrary PIDs just because a name matches.

Examples:

```text
start ChanduRAGSearcher
is TripMate running
restart ChanduRAGSearcher
stop TripMate
run the app called Mediguide Agent
```

Unregistered services must be configured first. Do not ask the model to invent a project's Python executable, port, startup arguments or URL.

See [`services.example.json`](services.example.json) for the registry shape.

## 4. Windows applications, desktop and diagnostics

Typed local actions include:

- launch common apps and Windows tools
- close a window by title (confirmation required)
- arrange a window on the configured screen grid
- inspect running processes
- inspect system/OS information, RAM, network addresses, battery and listening ports
- inspect free disk space
- create folders, copy/move files and delete paths (confirmation required)

Examples:

```text
show running processes
check disk space
show RAM usage
show my IP addresses
list listening ports
create a folder called ML Projects on Desktop
```

## 5. General PowerShell capability

For a Windows task that has no dedicated typed action, the LLM can translate the natural-language request into a concise `run_powershell` action. The GUI displays the **exact command** and requires explicit confirmation before it executes. The command runs in Windows PowerShell 5.1 as the current NemoShell user, without automatic elevation. It is non-interactive, has a bounded timeout (up to five minutes), and returns a bounded tail of output so very large command output does not fill application RAM.

This provides a broad route to PowerShell's existing Windows/.NET and installed-module capabilities, for example:

| Area | Example requests |
|---|---|
| Filesystem | rename files, find large files, compare directories, calculate folder sizes, create archives |
| Processes | inspect CPU/memory use, start a process, stop a process (confirmation) |
| Services | inspect/start/stop Windows services (confirmation for changes) |
| Registry | query keys/values; modify only after command preview and confirmation |
| Networking | inspect adapters, DNS, routes, connections, ports and connectivity |
| Scheduled tasks | list, inspect, create, enable/disable or remove tasks (confirmation for changes) |
| Event logs | inspect recent application/system events and errors |
| Packages | inspect installed apps/modules; install/update/uninstall only after review |
| Developer tools | Git, Python, Node.js, Docker, WSL, CUDA and project commands when installed |
| Windows configuration | inspect settings and perform permitted changes after review |
| Automation | run reviewed PowerShell scripts and multi-step command sequences |

PowerShell itself is the general execution surface; NemoShell does not reimplement every cmdlet. A command can fail if the requested module/tool is absent, the Windows edition does not support it, the user lacks permission, or the command requires an interactive prompt. Admin-only work requires an explicitly elevated session or another deliberate authorization path; NemoShell never silently elevates.

**Safety:** all generated PowerShell is shown before execution. File changes, process/service changes, registry edits, package installs, scheduled-task changes and system configuration require approval. Certain credential-access, obfuscation, security-disable and event-log-wiping patterns are blocked. Confirmation is not a sandbox: only approve a command after reviewing it.

## 6. AI provider and conversation context

- Provider credentials are retrieved from the OS credential store through `keyring`; API keys are not written to `settings.json`.
- The planner uses local context such as configured roots, matching file metadata, installed-app candidates, registered services and recent conversation turns.
- Recent conversation context is stored locally in the per-user data directory. It supports short follow-ups and clarification; it is not an unlimited transcript or a substitute for explicitly registering services and file roots.
- The GUI includes **Clear context**. This clears the local assistant context only; it does not remove the SQLite index, settings, service registry or credentials.

## 7. Command bar, custom commands and background mode (0.7)

- **Command bar:** press `Ctrl+Alt+Space` (changeable in Settings → General). Enter runs, Esc closes, Up/Down recall history, `Ctrl+Down` shows details. If the shortcut is taken by another program, Diagnostics says so; use `python run_nemoshell.py --bar` instead.
- **Custom commands:** the Commands page (see `commands.example.json`). They only use NemoShell's typed actions; PowerShell commands are always confirmed and cannot take placeholders.
- **Background mode** (off by default): closing the window keeps NemoShell running only if the shortcut works or the tray icon is on. Type `exit` to quit, `show main window` to bring the window back. `scripts\run_background.ps1` starts it hidden.
- **Voice** (off by default): one clip per activation with a visible indicator; recognition uses Google's online service, so the audio is uploaded.

Full Windows install, test and troubleshooting steps: [`docs/INSTALL_WINDOWS.md`](docs/INSTALL_WINDOWS.md).

## 8. AI-first execution and the result matrix (0.7.3)

- **Every request goes to your configured AI provider first** (Settings → General → Request handling; `local_first` restores the 0.7.0 behaviour). The local router is only a fallback when no provider is configured or the call fails.
- The model returns a typed plan: for PowerShell it supplies the exact command, an `output_type` and a description. NemoShell validates it with an allow-list policy (`pscheck`): read-only commands run immediately, state-changing ones need confirmation, dangerous ones (Invoke-Expression, encoded commands, credential dumping, log wiping, execution-policy changes …) are refused. Nothing is auto-elevated.
- Commands run through Windows PowerShell 5.1 with separate stdout/stderr, exit code, duration, a timeout (default 60 s) and cancellation. Real output is shown; nothing is invented.
- **Command cache** (`command_cache.json`, optional): remembers validated request→command mappings only. Output is never cached, the command is re-run every time, the cache is invalidated when provider/model/roots/services/commands change, and it never skips validation.
- **Matrix**: file, folder, application and project choices open in a 5×6 card grid with local previews (images, PDF first page, code, text/Markdown, Word text), lazy loading for thousands of results, keyboard navigation and multi-select. File contents are never sent to the model. Typed numbers still select from the chat list.
- **Exact paths** are verified to exist and opened through the Shell; a similar file is never substituted.

## Install/update

Extract the ZIP over the existing NemoShell project directory. Preserve `.venv`, `.env`, Windows Credential Manager entries and the per-user application data directory. Then run:

```powershell
Set-Location "$HOME\Documents\Custom_Projects\BeComAI\Projects\NemoShell"
.\.venv\Scripts\python.exe -m pip install -r requirements.txt pytest
.\.venv\Scripts\python.exe -m compileall -q .\nemoshell
.\.venv\Scripts\python.exe -m pytest -q
.\.venv\Scripts\python.exe -m nemoshell
```

(Authoritative steps, including preserving your data, are in `docs/INSTALL_WINDOWS.md`.)

## Verification boundary

This source build is syntax-checked and automated tests cover intent routing, search/index behaviour, path resolution, conversation selection, policy, service intents and action execution. Windows-specific GUI behavior, Credential Manager, installed-app discovery, Steam/Epic launching, filesystem permissions, Brave, service startup and PowerShell commands must still be exercised on the target Windows PC. This release does not claim that every possible app or PowerShell cmdlet has been pre-registered or end-to-end tested.

## Project documentation
See docs/ for architecture, implementation, development, testing and roadmap.

## Project documentation
See docs/PROJECT_AUDIT.md for the source inventory and docs/ for architecture, implementation, development and testing documentation.
