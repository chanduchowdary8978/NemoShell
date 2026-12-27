from __future__ import annotations
import sys
from pathlib import Path

RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"
VALUE_NAME = "NemoShell"

def set_startup(enabled: bool) -> None:
    if sys.platform != "win32":
        raise OSError("Windows startup integration is available only on Windows.")
    import winreg
    with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY, 0, winreg.KEY_SET_VALUE) as key:
        if enabled:
            exe = sys.executable
            windowless = Path(exe).with_name("pythonw.exe")  # avoids a console window at sign-in
            if windowless.is_file():
                exe = str(windowless)
            script = str(Path(__file__).resolve().parent.parent / "run_nemoshell.py")
            winreg.SetValueEx(key, VALUE_NAME, 0, winreg.REG_SZ, f'"{exe}" "{script}" --background')
        else:
            try:
                winreg.DeleteValue(key, VALUE_NAME)
            except FileNotFoundError:
                pass
