from __future__ import annotations

import argparse
import logging
import sys

from PySide6.QtCore import QObject, Qt, QTimer, Signal
from PySide6.QtNetwork import QLocalServer, QLocalSocket
from PySide6.QtWidgets import QApplication

from nemoshell import __version__
from nemoshell.cmdbar import CommandBar
from nemoshell.config import AppConfig
from nemoshell.gui import MainWindow
from nemoshell.hotkey import HotkeyManager, parse_hotkey
from nemoshell.metrics import setup_logging

log = logging.getLogger("nemoshell.app")
SERVER_NAME = "NemoShell-single-instance"
BAR_HOTKEY_ID = 1
COMMAND_HOTKEY_BASE = 100


class SingleInstance(QObject):
    """First instance listens; later launches forward a message ('show' / 'bar') and exit."""
    message = Signal(str)

    def __init__(self, name: str = SERVER_NAME):
        super().__init__()
        self.name = name
        self.server: QLocalServer | None = None

    def send_to_existing(self, message: str) -> bool:
        sock = QLocalSocket()
        sock.connectToServer(self.name)
        if not sock.waitForConnected(400):
            return False
        sock.write(message.encode("utf-8"))
        sock.waitForBytesWritten(400)
        sock.waitForReadyRead(1500)  # the running instance acknowledges; closing first can drop the message on Windows pipes
        sock.disconnectFromServer()
        if sock.state() != QLocalSocket.UnconnectedState:
            sock.waitForDisconnected(400)
        return True

    def listen(self) -> bool:
        QLocalServer.removeServer(self.name)  # clears a stale socket left by a crash
        self.server = QLocalServer(self)
        self.server.newConnection.connect(self._on_connection)
        return self.server.listen(self.name)

    def _on_connection(self):
        while self.server and self.server.hasPendingConnections():
            sock = self.server.nextPendingConnection()
            sock.readyRead.connect(lambda s=sock: self._drain(s))
            sock.disconnected.connect(lambda s=sock: (self._drain(s), s.deleteLater()))
            self._drain(sock)

    def _drain(self, sock):
        data = bytes(sock.readAll()).decode("utf-8", "ignore").strip()
        if data:
            sock.write(b"ok")
            sock.flush()
            self.message.emit(data)


class AppController(QObject):
    """Owns the window, command bar and hotkeys; the only place lifecycle decisions are made."""
    _hotkey_fired = Signal(int)
    _exit_signal = Signal()
    _show_signal = Signal()
    _hide_signal = Signal()

    def __init__(self, app: QApplication, config: AppConfig):
        super().__init__()
        self.app, self.config = app, config
        self.window = MainWindow(config)
        self.engine = self.window.engine
        self.bar = CommandBar(self.engine, config)
        self.hotkeys = HotkeyManager(lambda hid: self._hotkey_fired.emit(hid))
        self.command_keys: dict[int, str] = {}
        self._hotkey_fired.connect(self._on_hotkey, Qt.QueuedConnection)
        self._exit_signal.connect(self.exit, Qt.QueuedConnection)
        self._show_signal.connect(self.show_window, Qt.QueuedConnection)
        self._hide_signal.connect(self.hide_window, Qt.QueuedConnection)
        self.engine.executor.app_control = self.control
        self.window.exit_requested.connect(self.exit)
        self.window.theme_changed.connect(self._bar_theme)
        self.window.hotkey_changed.connect(lambda _k: self.register_hotkeys())
        self.window.commands_changed.connect(self.register_hotkeys)
        self.register_hotkeys()

    # -------------------------------------------------------------- hotkeys
    def _bar_theme(self, name: str):
        from nemoshell.theme import bar_stylesheet
        self.bar.setStyleSheet(bar_stylesheet(name))

    def register_hotkeys(self):
        bindings = {BAR_HOTKEY_ID: self.config.hotkey}
        self.command_keys = {}
        self.engine.commands.load()
        for i, (name, cmd) in enumerate(sorted(self.engine.commands.commands.items())):
            if cmd.shortcut.strip():
                hid = COMMAND_HOTKEY_BASE + i
                bindings[hid] = cmd.shortcut.strip()
                self.command_keys[hid] = name
        valid = {}
        problems = []
        for hid, text in bindings.items():
            try:
                parse_hotkey(text)
                valid[hid] = text
            except ValueError as exc:
                problems.append(f"{text}: {exc}")
        results = self.hotkeys.start(valid)
        for hid, res in results.items():
            if res != "ok":
                problems.append(f"{valid[hid]}: {res.rstrip('.')}")
        bar_state = results.get(BAR_HOTKEY_ID, "invalid shortcut")
        self.window.hotkey_ok = bar_state == "ok"
        status = "registered" if self.window.hotkey_ok else f"NOT available — {bar_state}"
        if len(bindings) > 1:
            status += f" · {len(bindings) - 1} command shortcut(s)"
        if problems:
            status += " · problems: " + "; ".join(problems)
        self.window.hotkey_status = status
        if not self.window.hotkey_ok:
            log.warning("Command bar shortcut unavailable: %s", bar_state)
            if self.config.background_mode:
                self.window.set_tray_visible(True)  # never leave the user without a way back
        else:
            self.window.set_tray_visible(self.config.show_tray_icon)

    def _on_hotkey(self, hid: int):
        if hid == BAR_HOTKEY_ID:
            self.bar.toggle()
        elif hid in self.command_keys:
            self.bar.show_bar()
            self.bar.input.setText(self.command_keys[hid])
            self.bar._submit()

    # -------------------------------------------------------------- lifecycle
    def control(self, command: str) -> str:
        """Called from an executor thread: only signals, never touches widgets."""
        if command == "exit":
            self._exit_signal.emit()
            return "NemoShell is shutting down."
        if command == "show":
            self._show_signal.emit()
            return "Opened the NemoShell window."
        if command == "hide":
            if not self.window.can_hide_safely():
                return "Not hidden: no working shortcut or tray icon to bring it back. Fix the shortcut in Settings → General first."
            self._hide_signal.emit()
            return "Hidden. Use your shortcut to open the command bar."
        if command == "status":
            return (f"NemoShell {__version__} running. Shortcut {self.config.hotkey}: {self.window.hotkey_status}. "
                    f"Background mode: {'on' if self.config.background_mode else 'off'}. "
                    f"Main window: {'visible' if self.window.isVisible() else 'hidden'}.")
        return f"Unknown control command: {command}"

    def show_window(self):
        self.window.bring_to_front()

    def hide_window(self):
        self.bar.hide_bar()
        self.window.hide()

    def show_bar(self):
        self.bar.show_bar()

    def exit(self):
        if getattr(self, "_exiting", False):
            return
        self._exiting = True
        self.hotkeys.stop()
        self.bar.shutdown()
        self.window._shutdown_workers()
        self.window.set_tray_visible(False)
        self.app.quit()


def parse_args(argv):
    p = argparse.ArgumentParser(prog="nemoshell")
    p.add_argument("--background", action="store_true", help="start without showing the main window")
    p.add_argument("--show", action="store_true", help="show the main window (also forwarded to a running instance)")
    p.add_argument("--quit", action="store_true", help="ask a running NemoShell to exit (works without any AI or shortcut)")
    p.add_argument("--bar", action="store_true", help="open the command bar (also forwarded to a running instance)")
    args, _unknown = p.parse_known_args(argv)
    return args


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    args = parse_args(argv)
    if sys.platform != "win32":
        print("NemoShell is designed for Windows 10/11. The GUI can be explored on other platforms, but Windows actions will not work.")
    app = QApplication([sys.argv[0]])
    app.setApplicationName("NemoShell")
    app.setQuitOnLastWindowClosed(False)  # the controller decides when to quit
    single = SingleInstance()
    if args.quit:
        return 0 if single.send_to_existing("quit") else 1
    wanted = "bar" if args.bar else ("show" if args.show or not args.background else "")
    if single.send_to_existing(wanted or "ping"):
        return 0  # another NemoShell is already running and has been told what to do
    single.listen()
    config = AppConfig.load()
    setup_logging(config.data_dir / "logs")
    log.info("NemoShell %s starting (background=%s)", __version__, args.background)
    ctl = AppController(app, config)

    def on_message(msg: str):
        if msg == "bar":
            ctl.show_bar()
        elif msg == "show":
            ctl.show_window()
        elif msg == "quit":
            ctl.exit()
    single.message.connect(on_message)
    if args.bar:
        QTimer.singleShot(200, ctl.show_bar)
    if not args.background or args.show:
        ctl.window.show()
    elif not ctl.window.hotkey_ok:
        ctl.window.show()  # background start with no working shortcut would be unreachable
    code = app.exec()
    ctl.hotkeys.stop()
    return code
