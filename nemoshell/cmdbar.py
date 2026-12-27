"""The compact global command bar: a small floating, keyboard-first input.

It shares the Engine with the main window, so every capability works here too. The bar is
a tool window (no taskbar button), closes on Escape or when it loses focus, and keeps the
chat window out of the way.
"""
from __future__ import annotations

import asyncio
import json

from PySide6.QtCore import (QEasingCurve, QEvent, QPoint, QPropertyAnimation, QStringListModel, Qt, QThread, QTimer,
                            Signal)
from PySide6.QtGui import QColor, QCursor, QGuiApplication, QKeyEvent
from PySide6.QtWidgets import (QApplication, QCompleter, QFrame, QGraphicsDropShadowEffect, QHBoxLayout, QLabel,
                               QLineEdit, QPlainTextEdit, QPushButton, QVBoxLayout, QWidget)

from nemoshell.executor import CHOICE_PREFIX
from nemoshell.matrix import show_matrix
from nemoshell.memory import parse_choice_reply
from nemoshell.theme import bar_stylesheet
from nemoshell.voice import VoiceWorker

BASE_SUGGESTIONS = [
    "open ", "find ", "cpu", "ram", "gpu", "system status", "disk space", "top processes", "which process is using port ",
    "largest 10 files in D drive", "largest folders in D drive", "python version", "open clipboard", "list installed software",
    "show recent system errors", "status", "exit",
]
WIDTH = 700


class PlanWorker(QThread):
    done = Signal(int, dict, object)
    failed = Signal(int, str)

    def __init__(self, engine, text, rid):
        super().__init__()
        self.engine, self.text, self.rid = engine, text, rid

    def run(self):
        try:
            trace = self.engine.new_trace(self.text)
            plan = asyncio.run(self.engine.plan(self.text, trace))
            self.done.emit(self.rid, plan, trace)
        except Exception as exc:  # noqa: BLE001
            self.failed.emit(self.rid, str(exc))


class ExecWorker(QThread):
    done = Signal(int, object)

    def __init__(self, engine, action, trace, rid):
        super().__init__()
        self.engine, self.action, self.trace, self.rid = engine, action, trace, rid

    def run(self):
        self.done.emit(self.rid, self.engine.execute(self.action, self.trace))


class BarInput(QLineEdit):
    history_step = Signal(int)   # -1 older, +1 newer
    detail_toggle = Signal(bool)
    escape = Signal()

    def keyPressEvent(self, event: QKeyEvent):
        popup = self.completer().popup() if self.completer() else None
        popup_open = bool(popup and popup.isVisible())
        if event.key() == Qt.Key_Escape and not popup_open:
            self.escape.emit()
            return
        if event.key() in (Qt.Key_Up, Qt.Key_Down):
            if event.modifiers() & Qt.ControlModifier:
                self.detail_toggle.emit(event.key() == Qt.Key_Down)
                return
            if not popup_open:
                self.history_step.emit(-1 if event.key() == Qt.Key_Up else 1)
                return
        super().keyPressEvent(event)


class CommandBar(QWidget):
    def __init__(self, engine, config, theme: str | None = None):
        super().__init__(None, Qt.Tool | Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint)
        self.engine, self.config = engine, config
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.setWindowTitle("NemoShell command bar")
        self._rid = 0
        self._workers: set[QThread] = set()
        self._steps: list[dict] = []
        self._plan: dict = {}
        self._trace = None
        self._confirm_action: dict | None = None
        self._choices: dict | None = None
        self._history: list[str] = []
        self._history_pos = -1
        self._draft = ""
        self._voice: VoiceWorker | None = None
        self._busy_tick = 0
        self._choices_query = ""
        self._step_index = 0
        self._outputs: list[str] = []
        self._closing = False
        self._build()
        self.setStyleSheet(bar_stylesheet(theme or config.theme))
        self._busy_timer = QTimer(self, interval=350)
        self._busy_timer.timeout.connect(self._tick)
        self._fade = QPropertyAnimation(self, b"windowOpacity", self, duration=130)
        self._fade.setEasingCurve(QEasingCurve.OutCubic)
        self._fade.finished.connect(self._fade_finished)

    # ------------------------------------------------------------ construction
    def _build(self):
        outer = QVBoxLayout(self)
        outer.setContentsMargins(2, 2, 2, 2)
        self.frame = QFrame(objectName="bar")
        # No QGraphicsDropShadowEffect: on a translucent top-level window it makes Windows log
        # "UpdateLayeredWindowIndirect failed" whenever the bar resizes. The 1px border is enough.
        outer.addWidget(self.frame)
        col = QVBoxLayout(self.frame)
        col.setContentsMargins(14, 8, 12, 8)
        col.setSpacing(4)
        row = QHBoxLayout()
        row.setSpacing(6)
        self.input = BarInput(objectName="barInput")
        self.input.setPlaceholderText("Ask NemoShell…  (open, find, cpu, port 8000, or a custom command)")
        self.input.returnPressed.connect(self._submit)
        self.input.history_step.connect(self._history_step)
        self.input.detail_toggle.connect(self._set_detail)
        self.input.escape.connect(self._escape)
        self.completer = QCompleter(BASE_SUGGESTIONS, self)
        self.completer.setCaseSensitivity(Qt.CaseInsensitive)
        self.completer.setCompletionMode(QCompleter.PopupCompletion)
        self.completer.setMaxVisibleItems(7)
        self.input.setCompleter(self.completer)
        self.rec = QLabel("● REC", objectName="barRec")
        self.rec.hide()
        self.mic = QPushButton("🎙", objectName="barMic")
        self.mic.setToolTip("Voice input (off until enabled in Settings → Voice)")
        self.mic.setFocusPolicy(Qt.NoFocus)
        self.mic.pressed.connect(self._mic_pressed)
        self.mic.released.connect(self._mic_released)
        self.badge = QLabel("", objectName="barBadge")
        self.badge.hide()
        row.addWidget(self.input, 1)
        row.addWidget(self.rec)
        row.addWidget(self.mic)
        row.addWidget(self.badge)
        col.addLayout(row)
        self.status = QLabel("", objectName="barStatus")
        self.status.setWordWrap(True)
        self.status.hide()
        col.addWidget(self.status)
        self.detail = QPlainTextEdit(objectName="barDetail")
        self.detail.setReadOnly(True)
        self.detail.setMaximumHeight(300)
        self.detail.hide()
        col.addWidget(self.detail)
        self.setFixedWidth(WIDTH + 36)

    # ------------------------------------------------------------ show / hide
    def show_bar(self):
        self._closing = False
        self._refresh_suggestions()
        self._reset()
        screen = QGuiApplication.screenAt(QCursor.pos()) or QGuiApplication.primaryScreen()
        area = screen.availableGeometry()
        width = min(WIDTH + 36, int(area.width() * 0.92))
        self.setFixedWidth(width)
        self.adjustSize()
        self.move(QPoint(area.x() + (area.width() - width) // 2, area.y() + int(area.height() * 0.18)))
        self.setWindowOpacity(0.0)
        self.show()
        self.raise_()
        self.activateWindow()
        self.input.setFocus()
        self._force_foreground()
        self._fade.stop()
        self._fade.setStartValue(0.0)
        self._fade.setEndValue(1.0)
        self._fade.start()
        if self.config.voice_enabled and self.config.voice_auto_listen:
            QTimer.singleShot(250, self._start_voice)

    def _force_foreground(self):
        # A global hotkey grants the right to take focus; Windows still needs a nudge for tool windows.
        import sys
        if sys.platform == "win32":
            try:
                import ctypes
                ctypes.windll.user32.SetForegroundWindow(int(self.winId()))  # type: ignore[attr-defined]
            except Exception:
                pass

    def hide_bar(self):
        if not self.isVisible() or self._closing:
            return
        self._closing = True
        self._stop_voice()
        self._fade.stop()
        self._fade.setStartValue(self.windowOpacity())
        self._fade.setEndValue(0.0)
        self._fade.start()

    def _fade_finished(self):
        if self._closing:
            self.hide()
            self._closing = False

    def toggle(self):
        if self.isVisible() and not self._closing:
            self.hide_bar()
        else:
            self.show_bar()

    def event(self, e):
        if e.type() == QEvent.WindowDeactivate and self.config.bar_close_on_blur and self.isVisible():
            busy = self._busy_timer.isActive() or self._voice is not None or self._confirm_action is not None
            popup = self.completer.popup()
            if not busy and not (popup and popup.isVisible()):
                QTimer.singleShot(120, self._close_if_still_inactive)
        return super().event(e)

    def _close_if_still_inactive(self):
        if self.isVisible() and not self.isActiveWindow():
            self.hide_bar()

    def _escape(self):
        if self._confirm_action is not None:
            self._confirm_action = None
            self._steps = []
            self._set_status("Cancelled.", "warn")
            self.input.setEnabled(True)
            self.input.setFocus()
            return
        if self._busy_timer.isActive():
            self._rid += 1  # drop the result of the request that is still running
            self.engine.cancel()
            self._busy_timer.stop()
            self.input.setEnabled(True)
            self._set_status("Cancelled.", "warn")
            return
        if self._voice is not None:
            self._stop_voice()
            return
        self.hide_bar()

    def keyPressEvent(self, e):
        if e.key() == Qt.Key_Escape:
            self._escape()
            return
        super().keyPressEvent(e)

    # ------------------------------------------------------------ state helpers
    def _reset(self):
        self._rid += 1
        self._steps, self._confirm_action, self._choices = [], None, None
        self.input.setEnabled(True)
        self.input.clear()
        self.input.setPlaceholderText("Ask NemoShell…  (open, find, cpu, port 8000, or a custom command)")
        self.status.hide()
        self.detail.hide()
        self.badge.hide()
        self._history_pos = -1
        self._busy_timer.stop()
        self.adjustSize()

    def _refresh_suggestions(self):
        names = self.engine.commands.names() if self.engine.commands else []
        self._history = self.engine.metrics.inputs(100)
        items = list(dict.fromkeys(names + self._history + BASE_SUGGESTIONS))
        self.completer.setModel(QStringListModel(items, self.completer))

    def _set_status(self, text: str, kind: str = ""):
        self.status.setText(text)
        self.status.setVisible(bool(text))
        self.adjustSize()

    def _set_detail(self, show: bool):
        if show and self.detail.toPlainText():
            self.detail.show()
        else:
            self.detail.hide()
        self.adjustSize()

    def _show_output(self, text: str, expand: bool = False):
        text = str(text)
        lines = [ln for ln in text.splitlines() if ln.strip()]
        first = lines[0][:140] if lines else "Done."
        more = f"  (+{len(lines) - 1} more lines — Ctrl+↓ for details)" if len(lines) > 1 else ""
        self.detail.setPlainText(text[:20000])
        self._set_status(first + (more if not expand else ""), "ok")
        self._set_detail(expand or (0 < len(lines) <= 8 and len(lines) > 1))

    def _tick(self):
        self._busy_tick = (self._busy_tick + 1) % 4
        self._set_status("Working" + "." * self._busy_tick)

    def _history_step(self, direction: int):
        if not self._history:
            return
        if self._history_pos == -1 and direction < 0:
            self._draft = self.input.text()
        pos = self._history_pos + (1 if direction < 0 else -1)
        pos = max(-1, min(pos, len(self._history) - 1))
        self._history_pos = pos
        self.input.setText(self._draft if pos == -1 else self._history[pos])

    # ------------------------------------------------------------ run pipeline
    def _submit(self):
        text = self.input.text().strip()
        if self._confirm_action is not None:
            action, self._confirm_action = self._confirm_action, None
            self.input.setEnabled(False)
            self.input.setText(text)
            self._execute(action)
            return
        if not text:
            return
        if self._choices:
            picked = parse_choice_reply(text, len(self._choices.get("choices", [])))
            if picked is not None:
                item = self._choices["choices"][picked]
                self._choices = None
                self._steps = []
                self.input.clear()
                action = ({"type": "open_app_candidate", "candidate": item["candidate"], "query": self._choices_query}
                          if item.get("type") == "app" else {"type": "open_path", "path": item["path"]})
                self._begin_trace(text)
                self._execute(action, direct=True)
                return
            self._choices = None
        self._rid += 1
        self.engine.cancel()
        rid = self._rid
        self.input.setEnabled(False)
        self.badge.hide()
        self.detail.hide()
        self._busy_timer.start()
        self._tick()
        worker = PlanWorker(self.engine, text, rid)
        worker.done.connect(self._plan_done)
        worker.failed.connect(self._plan_failed)
        self._track(worker).start()

    def _begin_trace(self, text):
        self._trace = self.engine.new_trace(text)
        self._trace.intent = "OPEN_FILE"

    def _plan_failed(self, rid: int, error: str):
        if rid != self._rid:
            return
        self._busy_timer.stop()
        self.input.setEnabled(True)
        self.input.setFocus()
        self._set_status("✗ " + error, "error")

    def _plan_done(self, rid: int, plan: dict, trace):
        if rid != self._rid:
            return  # a newer request replaced this one
        self._plan, self._trace = plan, trace
        self._steps = list(plan.get("actions", []))
        self._step_index = 0
        self._outputs = []
        if not self._steps:
            self._finish(False, str(plan.get("summary") or "No action was returned."))
            return
        self._next_step()

    def _next_step(self):
        if self._step_index >= len(self._steps):
            return
        action = self._steps[self._step_index]
        mode, reason = self.engine.check(action, self._plan)
        typ = action.get("type")
        if mode == "block":
            self._finish(False, "Blocked: " + reason)
        elif mode == "clarify" or typ in {"ask_user", "no_action"}:
            self._finish(False, str(action.get("question") or reason or self._plan.get("summary") or "Nothing to do."))
        elif mode == "confirm":
            self._busy_timer.stop()
            self._confirm_action = action
            detail = str(action.get("command")) if typ == "run_powershell" else json.dumps(
                {k: v for k, v in action.items() if not k.startswith("_")}, indent=2, ensure_ascii=False)
            self.detail.setPlainText(detail)
            self.detail.show()
            self._set_status(f"⚠ {reason}  Press Enter to run, Esc to cancel.", "warn")
            self.input.setEnabled(True)
            self.input.setFocus()
            self.input.clear()
            self.input.setPlaceholderText("Enter = run · Esc = cancel")
        else:
            self._execute(action)

    def _execute(self, action: dict, direct: bool = False):
        self._busy_timer.start()
        self.input.setEnabled(False)
        worker = ExecWorker(self.engine, action, self._trace, self._rid)
        worker.done.connect(self._exec_done)
        self._track(worker).start()

    def _exec_done(self, rid: int, result):
        if rid != self._rid:
            return
        data = result.data if isinstance(result.data, dict) else None
        if data and data.get("auto_open") and len(data.get("choices", [])) == 1:
            self._outputs.append(result.message)
            self._steps.insert(self._step_index + 1, {"type": "open_path", "path": data["choices"][0]["path"]})
            self._step_index += 1
            self._next_step()
            return
        if data and data.get("mode") in {"search_results", "app_choices"} and data.get("choices"):
            self._busy_timer.stop()
            self._choices = data
            self._choices_query = data.get("query", "")
            n = len(data["choices"])
            self.detail.setPlainText("\n".join(f"{i}. " + (c.get("path") or str(c.get("name"))) for i, c in enumerate(data["choices"][:50], 1))
                                     + (f"\n… and {n - 50:,} more in the selection window" if n > 50 else ""))
            self.detail.show()
            note = f" {data['note']}" if data.get("note") else ""
            self._set_status(f"{n:,} results for '{data.get('query', '')}'. Pick one in the selection window, or type a number here.{note}", "ok")
            self._matrix = show_matrix(self.engine, data, self.config.theme, None, lambda t: self._set_status(t, "ok"))
            self.input.setEnabled(True)
            self.input.setFocus()
            self.input.setPlaceholderText("Type a result number…")
            self.input.clear()
            if self._trace:
                self._trace.message = f"{len(data['choices'])} results"
                self.engine.finish(self._trace, True, self._trace.message)
                self._show_badge()
            return
        if not result.success:
            self._finish(False, result.message)
            return
        self._outputs.append(result.message)
        self._step_index += 1
        if self._steps and self._step_index < len(self._steps):
            self._next_step()
            return
        self._finish(True, "\n".join(self._outputs), result.warnings)

    def _finish(self, ok: bool, message: str, warnings: list | None = None):
        self._busy_timer.stop()
        self.input.setEnabled(True)
        self.input.setFocus()
        self.input.clear()
        self.input.setPlaceholderText("Ask NemoShell…")
        if self._trace is not None:
            self.engine.finish(self._trace, ok, message)
            self._show_badge()
        self.engine.remember_result(message)
        if ok:
            self._show_output(message)
        else:
            self.detail.setPlainText(message)
            self._set_status("✗ " + (message.splitlines()[0][:160] if message else "Failed"), "error")
            self._set_detail(len(message.splitlines()) > 1)
        self._refresh_suggestions()

    def _show_badge(self):
        if self._trace is not None:
            self.badge.setText(self._trace.badge())
            self.badge.show()

    def _track(self, worker: QThread) -> QThread:
        self._workers.add(worker)
        worker.finished.connect(lambda w=worker: self._workers.discard(w))
        return worker

    # ------------------------------------------------------------ voice
    def _mic_pressed(self):
        if not self.config.voice_enabled:
            self._set_status("Voice input is off. Enable it in Settings → Voice (it sends audio to Google for recognition).", "warn")
            return
        if self._voice is not None:
            self._stop_voice()
            return
        self._start_voice(push_to_talk=self.config.voice_push_to_talk)

    def _mic_released(self):
        if self._voice is not None and self._voice.push_to_talk:
            self._voice.stop_recording()

    def _start_voice(self, push_to_talk: bool = False):
        if not self.config.voice_enabled or self._voice is not None:
            return
        worker = VoiceWorker(push_to_talk)
        worker.listening.connect(self._voice_listening)
        worker.recognized.connect(self._voice_heard)
        worker.failed.connect(self._voice_failed)
        worker.finished.connect(self._voice_finished)
        self._voice = worker
        self._set_status("Starting microphone…")
        self._track(worker).start()

    def _voice_listening(self):
        self.rec.show()
        self.mic.setProperty("recording", True)
        self.mic.style().unpolish(self.mic); self.mic.style().polish(self.mic)
        self._set_status("Listening… " + ("release the mic button to finish." if self._voice and self._voice.push_to_talk else "speak now."))

    def _voice_heard(self, text: str):
        self.input.setText(text)
        self.input.setFocus()
        self._set_status(f"Heard: “{text}” — press Enter to run it, or edit first.", "ok")

    def _voice_failed(self, error: str):
        self._set_status(error, "warn")

    def _voice_finished(self):
        self._voice = None
        self.rec.hide()
        self.mic.setProperty("recording", False)
        self.mic.style().unpolish(self.mic); self.mic.style().polish(self.mic)

    def _stop_voice(self):
        if self._voice is not None:
            self._voice.stop_recording()

    def shutdown(self):
        self._stop_voice()
        self.engine.cancel()
        for worker in list(self._workers):
            if worker.isRunning():
                worker.wait(3000)
