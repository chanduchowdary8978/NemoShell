# NemoShell 0.7.3 — Windows install, run, test, troubleshoot

Nothing in this build has been run on Windows by its author. Part 3 is the checklist that does that.

## 1. Update an existing install (keeps your data)

Your `.venv`, `.env`, Windows Credential Manager entries, settings, SQLite index, custom commands and service registrations live outside the ZIP or are not in it, so extracting over the folder does not touch them.

```powershell
# Adjust the path if yours differs
$proj = "$HOME\Documents\Custom_Projects\BeComAI\Projects\NemoShell"
Set-Location $proj

# Optional safety copy of the code only (not the venv)
Copy-Item -Recurse -Force .\nemoshell "$proj\..\NemoShell-nemoshell-backup-$(Get-Date -Format yyyyMMdd-HHmm)"

# Extract the ZIP; it has a top-level NemoShell-0.7.3 folder
Expand-Archive -Force "$HOME\Downloads\NemoShell-Next.zip" -DestinationPath "$HOME\Downloads\NemoShell-Next-extract"
Copy-Item -Recurse -Force "$HOME\Downloads\NemoShell-Next-extract\NemoShell-0.7.3\*" $proj

.\.venv\Scripts\python.exe -m pip install -r requirements.txt pytest
.\.venv\Scripts\python.exe -m compileall -q .\nemoshell
.\.venv\Scripts\python.exe -m pytest -q
```

Fresh install: `py -3.11 -m venv .venv` first, then the same pip line.

## 2. Run

```powershell
.\.venv\Scripts\python.exe run_nemoshell.py              # normal window
.\.venv\Scripts\python.exe run_nemoshell.py --bar        # open the command bar (also works against a running instance)
.\scripts\run_background.ps1                             # hidden start; use Ctrl+Alt+Space
.\.venv\Scripts\python.exe run_nemoshell.py --show       # bring a running instance's window back
```

Quit a background instance: open the bar and type `exit`; last resort `.\scripts\stop_nemoshell.ps1`.
Optional voice: `.\.venv\Scripts\python.exe -m pip install -r requirements-voice.txt`, then Settings → Voice.

## 3. Windows test checklist (please report the failures)

1. `pytest -q` passes (Windows-only tests may skip).
2. Window opens; Diagnostics shows the shortcut as `registered`.
3. AI-first (needs a configured provider; Settings → Provider → Test): `show the top 10 processes by memory` → the badge says `AI`, a PowerShell command is echoed, and a real table of output appears. Without a provider, simple requests fall back to the local router (badge `local`) and others explain that no AI provider is configured.
3a. `find all Python files in my NemoShell project` → a matrix window (5 columns × 6 rows, scrolls) with previews. Arrow keys move, Enter or double-click opens exactly that file, Esc closes, Ctrl+F filters, Ctrl+A selects all, "Show in folder" reveals it. Try a search with hundreds or thousands of hits and watch scrolling.
3b. Repeat the same request: the badge says `cache` and the command is still re-run (output is never cached). Settings → General → "Clear command cache" empties it.
3c. Ask for something state-changing (for example delete a temp file): a confirmation appears first. Ask for a long command and press Cancel: it stops.
3d. `python run_nemoshell.py --quit` stops a running background instance (also: Settings → General → Quit NemoShell completely).
3e. Your existing global shortcut (for example `Ctrl+Alt+Y`) is kept as configured; only the built-in default is `Ctrl+Alt+Space`.
4. `open D:\SomeExactFolder` opens directly with no confirmation; an exact `.exe` path asks first.
5. `open GTA V` (or any installed game/app) launches it; an unknown name gives a clear message, not a folder.
6. Press `Ctrl+Alt+Space` from another app: bar appears focused; Esc closes; Up recalls history.
7. Commands page: create `dev` from `commands.example.json`, run it from the bar.
8. Settings → General → Background mode on, close window: app keeps running, shortcut works, `exit` quits.
9. Voice (optional): enable, click the mic, speak; red REC shown only while recording.
10. `kill process <name>` asks for confirmation before acting.

## 4. Troubleshooting

| Symptom | Fix |
|---|---|
| Diagnostics: shortcut NOT available (already used) | Pick another in Settings → General, or use `run_nemoshell.py --bar`. Window will not hide while no way back exists. |
| Window closes and app quits | Background mode is off, or the shortcut failed (by design). |
| No AI replies | Add a provider key in Settings → AI Provider. Local commands still work. |
| File search finds nothing | Add the drive/folder in Settings → File Cache and click Index now. |
| GPU shows only a name | `nvidia-smi` not on PATH (NVIDIA driver). |
| Mic error | Windows Settings → Privacy → Microphone; install `requirements-voice.txt` (PyAudio needs a wheel for your Python). |
| Something odd | Diagnostics → log tail, or the `logs` folder opened by Diagnostics → Open log folder (API keys are redacted). |
