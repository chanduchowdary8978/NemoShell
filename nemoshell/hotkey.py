"""Windows global hotkey via RegisterHotKey on a dedicated message-loop thread.

The Win32 calls sit behind a small adapter so the parsing, conflict handling and thread
lifecycle can be tested on any OS with a fake adapter.
"""
from __future__ import annotations

import ctypes
import re
import sys
import threading
from ctypes import wintypes
from typing import Callable

MOD_ALT, MOD_CONTROL, MOD_SHIFT, MOD_WIN, MOD_NOREPEAT = 0x1, 0x2, 0x4, 0x8, 0x4000
WM_HOTKEY, WM_QUIT = 0x0312, 0x0012
ERROR_HOTKEY_ALREADY_REGISTERED = 1409

_MODS = {"ctrl": MOD_CONTROL, "control": MOD_CONTROL, "alt": MOD_ALT, "shift": MOD_SHIFT, "win": MOD_WIN, "meta": MOD_WIN}
_NAMED = {"space": 0x20, "enter": 0x0D, "tab": 0x09, "esc": 0x1B, "escape": 0x1B, "backspace": 0x08, "insert": 0x2D,
          "delete": 0x2E, "home": 0x24, "end": 0x23, "pageup": 0x21, "pagedown": 0x22,
          "left": 0x25, "up": 0x26, "right": 0x27, "down": 0x28, "`": 0xC0, ";": 0xBA, ",": 0xBC, ".": 0xBE, "/": 0xBF}


def parse_hotkey(text: str) -> tuple[int, int]:
    """'Ctrl+Alt+Space' -> (modifiers, virtual key). Requires at least one modifier."""
    parts = [p.strip().lower() for p in re.split(r"\s*\+\s*", text.strip()) if p.strip()]
    if len(parts) < 2:
        raise ValueError("A shortcut needs at least one modifier and one key, for example Ctrl+Alt+Space.")
    *mods, key = parts
    modifiers = 0
    for m in mods:
        if m not in _MODS:
            raise ValueError(f"Unknown modifier '{m}'. Use Ctrl, Alt, Shift or Win.")
        modifiers |= _MODS[m]
    if not modifiers & (MOD_CONTROL | MOD_ALT | MOD_WIN):
        raise ValueError("Shift alone is not enough; combine it with Ctrl, Alt or Win.")
    if key in _NAMED:
        vk = _NAMED[key]
    elif re.fullmatch(r"f([1-9]|1[0-9]|2[0-4])", key):
        vk = 0x70 + int(key[1:]) - 1
    elif re.fullmatch(r"[a-z0-9]", key):
        vk = ord(key.upper())
    else:
        raise ValueError(f"Unknown key '{key}'.")
    return modifiers, vk


class _Win32:
    def __init__(self):
        self.user32 = ctypes.windll.user32      # type: ignore[attr-defined]
        self.kernel32 = ctypes.windll.kernel32  # type: ignore[attr-defined]

    def register(self, hotkey_id: int, mods: int, vk: int) -> bool:
        return bool(self.user32.RegisterHotKey(None, hotkey_id, mods | MOD_NOREPEAT, vk))

    def unregister(self, hotkey_id: int) -> None:
        self.user32.UnregisterHotKey(None, hotkey_id)

    def last_error(self) -> int:
        return self.kernel32.GetLastError()

    def thread_id(self) -> int:
        return self.kernel32.GetCurrentThreadId()

    def get_message(self):
        """Block for the next message. Returns (message, wparam) or None when the loop must end."""
        msg = wintypes.MSG()
        ret = self.user32.GetMessageW(ctypes.byref(msg), None, 0, 0)
        if ret in (0, -1):
            return None
        return msg.message, msg.wParam

    def post_quit(self, thread_id: int) -> None:
        self.user32.PostThreadMessageW(thread_id, WM_QUIT, 0, 0)


class HotkeyManager:
    """Owns the hotkey thread. `on_trigger(hotkey_id)` is called from that thread."""

    def __init__(self, on_trigger: Callable[[int], None], api=None):
        self.on_trigger = on_trigger
        self._api = api
        self._thread: threading.Thread | None = None
        self._ready = threading.Event()
        self._thread_id = 0
        self.results: dict[int, str] = {}       # id -> "ok" or an explanation
        self._requests: list[tuple[int, str]] = []

    def start(self, bindings: dict[int, str]) -> dict[int, str]:
        """Register {id: 'Ctrl+Alt+Space'}. Returns {id: 'ok' | error text}; never raises for conflicts."""
        if self._thread and self._thread.is_alive():
            self.stop()
        self._requests = list(bindings.items())
        self.results = {}
        self._ready.clear()
        if self._api is None and sys.platform != "win32":
            return {i: "Global shortcuts are only available on Windows." for i in bindings}
        self._thread = threading.Thread(target=self._loop, name="nemoshell-hotkey", daemon=True)
        self._thread.start()
        self._ready.wait(5)
        return dict(self.results)

    def _loop(self) -> None:
        api = self._api or _Win32()
        registered: list[int] = []
        self._thread_id = api.thread_id()
        for hotkey_id, text in self._requests:
            try:
                mods, vk = parse_hotkey(text)
            except ValueError as exc:
                self.results[hotkey_id] = str(exc)
                continue
            if api.register(hotkey_id, mods, vk):
                registered.append(hotkey_id)
                self.results[hotkey_id] = "ok"
            else:
                code = api.last_error()
                self.results[hotkey_id] = (f"{text} is already used by another program. Choose a different shortcut in Settings."
                                           if code == ERROR_HOTKEY_ALREADY_REGISTERED else f"Windows refused {text} (error {code}).")
        self._ready.set()
        try:
            while True:
                item = api.get_message()
                if item is None:
                    break
                message, wparam = item
                if message == WM_HOTKEY:
                    try:
                        self.on_trigger(int(wparam))
                    except Exception:
                        pass
        finally:
            for hotkey_id in registered:
                api.unregister(hotkey_id)

    def stop(self) -> None:
        thread = self._thread
        if thread and thread.is_alive():
            api = self._api or (_Win32() if sys.platform == "win32" else None)
            if api:
                api.post_quit(self._thread_id)
            thread.join(2)
        self._thread = None
