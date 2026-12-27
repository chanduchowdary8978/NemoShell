$ErrorActionPreference = "Stop"
python -m pip install -r requirements-build.txt
python -m PyInstaller --noconfirm --clean --windowed --name NemoShell --onedir run_nemoshell.py `
  --collect-all PySide6
Write-Host "Build complete: dist\NemoShell\NemoShell.exe"
