# Starts NemoShell hidden (no window, no taskbar button). Open the command bar with your shortcut
# (default Ctrl+Alt+Space). To quit: open the bar and type "exit", or run:  .\scripts\stop_nemoshell.ps1
$root = Split-Path -Parent $PSScriptRoot
$py = Join-Path $root ".venv\Scripts\pythonw.exe"
if (-not (Test-Path $py)) { Write-Error "Not found: $py. Create the virtual environment first (see docs/INSTALL_WINDOWS.md)."; exit 1 }
Start-Process -FilePath $py -ArgumentList @((Join-Path $root "run_nemoshell.py"), "--background") -WorkingDirectory $root -WindowStyle Hidden
Write-Host "NemoShell started in the background."
