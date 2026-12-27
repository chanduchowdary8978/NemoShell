from __future__ import annotations

import asyncio
import html
import json
import re
import threading
from pathlib import Path

from PySide6.QtCore import Qt, QThread, QTimer, Signal
from PySide6.QtGui import QAction
from PySide6.QtWidgets import (
    QApplication, QCheckBox, QComboBox, QDoubleSpinBox, QFileDialog, QFormLayout, QHBoxLayout, QInputDialog, QLabel,
    QLineEdit, QListWidget, QListWidgetItem, QMainWindow, QMenu, QMessageBox, QPlainTextEdit, QProgressBar, QPushButton,
    QSpinBox, QStackedWidget, QStyle, QSystemTrayIcon, QTabWidget, QTextEdit, QVBoxLayout, QWidget, QTableWidget,
    QTableWidgetItem, QHeaderView,
)

from nemoshell import sysinfo
from nemoshell.applications import load_app_aliases, save_app_aliases, invalidate_inventory
from nemoshell.commands import CustomCommand, EXECUTION_TYPES, validate_command
from nemoshell.config import AppConfig, ProviderConfig, normalize_roots
from nemoshell.engine import Engine
from nemoshell.executor import CHOICE_PREFIX
from nemoshell.hotkey import parse_hotkey
from nemoshell.indexer import FileIndex
from nemoshell.memory import parse_choice_reply
from nemoshell.matrix import pick_choice, show_matrix
from nemoshell.metrics import Metrics
from nemoshell.policy import validate_action
from nemoshell.providers import LLMProvider
from nemoshell.security import get_api_key, store_api_key
from nemoshell.services import load_services, registry_path
from nemoshell.startup import set_startup
from nemoshell.theme import main_stylesheet, palette
from nemoshell.voice import MIC_SETTINGS_URI, VoiceWorker
from nemoshell.watcher import FileWatcher


class PlanWorker(QThread):
    completed = Signal(dict, object)
    failed = Signal(str)

    def __init__(self, engine: Engine, text: str):
        super().__init__()
        self.engine, self.text = engine, text

    def run(self):
        try:
            trace = self.engine.new_trace(self.text)
            plan = asyncio.run(self.engine.plan(self.text, trace))
            self.completed.emit(plan, trace)
        except Exception as exc:  # noqa: BLE001
            self.failed.emit(str(exc))


class IndexWorker(QThread):
    progress = Signal(int)
    completed = Signal(int, int)
    failed = Signal(str)

    def __init__(self, index, roots):
        super().__init__()
        self.index, self.roots = index, roots
        self._stop = threading.Event()

    def cancel(self):
        self._stop.set()

    def run(self):
        try:
            count, errors = self.index.index_roots(self.roots, progress=self.progress.emit, cancel=self._stop.is_set)
            self.completed.emit(count, errors)
        except Exception as exc:  # noqa: BLE001
            self.failed.emit(str(exc))


class ExecuteWorker(QThread):
    completed = Signal(object)

    def __init__(self, engine: Engine, action: dict, trace=None):
        super().__init__()
        self.engine, self.action, self.trace = engine, action, trace

    def run(self):
        self.completed.emit(self.engine.execute(self.action, self.trace))


class MonitorWorker(QThread):
    done = Signal(str)

    def run(self):
        self.done.emit(sysinfo.collect(["gpu", "disk", "battery"]).message)


class MainWindow(QMainWindow):
    theme_changed = Signal(str)
    commands_changed = Signal()
    hotkey_changed = Signal(str)
    exit_requested = Signal()

    PAGES = ["Assistant", "History", "Commands", "Projects", "Monitor", "Settings", "Diagnostics"]

    def __init__(self, config: AppConfig, engine: Engine | None = None):
        super().__init__()
        self.config = config
        self.setWindowTitle("NemoShell")
        self.resize(1160, 780)
        if engine is None:
            index = FileIndex(config.data_dir / "cache.db")
            engine = Engine(config, index, Metrics(config.data_dir / "history.jsonl"),
                            clipboard=lambda: QApplication.clipboard().text())
        self.engine = engine
        self.index = engine.index
        self.hotkey_status = "Not started"
        self.hotkey_ok = False
        self.index_worker = None
        self._workers: set[QThread] = set()
        self._shutting_down = False
        self._steps: list[dict] = []
        self._plan: dict = {}
        self._trace = None
        self._outputs: list[str] = []
        self.pending_choices = None
        self.tray: QSystemTrayIcon | None = None
        self._build()
        self.apply_theme(config.theme)
        self.set_tray_visible(config.show_tray_icon)
        self.watcher = FileWatcher(self.index, config.indexed_roots)
        self.watcher.start()
        QApplication.instance().aboutToQuit.connect(self._shutdown_workers)
        self._welcome()
        if config.auto_index_on_start and config.indexed_roots and self.index.count() == 0:
            QTimer.singleShot(500, self.reindex)

    # ------------------------------------------------------------------ layout
    def _build(self):
        root = QWidget(objectName="root")
        outer = QHBoxLayout(root)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)
        side = QVBoxLayout()
        side.setContentsMargins(0, 0, 0, 0)
        brand = QLabel("  NemoShell", objectName="title")
        brand.setContentsMargins(12, 18, 0, 8)
        self.nav = QListWidget(objectName="nav")
        self.nav.setFixedWidth(190)
        for name in self.PAGES:
            self.nav.addItem(name)
        self.nav.currentRowChanged.connect(self._page_changed)
        side.addWidget(brand)
        side.addWidget(self.nav, 1)
        side_widget = QWidget()
        side_widget.setLayout(side)
        side_widget.setFixedWidth(190)
        side_widget.setObjectName("root")
        outer.addWidget(side_widget)
        self.stack = QStackedWidget()
        outer.addWidget(self.stack, 1)
        self.pages = {}
        for name, builder in [("Assistant", self._build_assistant), ("History", self._build_history),
                              ("Commands", self._build_commands), ("Projects", self._build_projects),
                              ("Monitor", self._build_monitor), ("Settings", self._build_settings),
                              ("Diagnostics", self._build_diagnostics)]:
            page = QWidget(objectName="page")
            lay = QVBoxLayout(page)
            lay.setContentsMargins(26, 22, 26, 20)
            builder(lay)
            self.pages[name] = page
            self.stack.addWidget(page)
        self.setCentralWidget(root)
        self.nav.setCurrentRow(0)

    def _page_changed(self, row: int):
        self.stack.setCurrentIndex(row)
        name = self.PAGES[row]
        self.monitor_timer.start() if name == "Monitor" else self.monitor_timer.stop()
        if name == "Monitor":
            self._monitor_tick(); self._monitor_slow()
        elif name == "History":
            self.refresh_history()
        elif name == "Diagnostics":
            self.refresh_diagnostics()
        elif name == "Projects":
            self.refresh_projects()
        elif name == "Commands":
            self.refresh_commands()

    def show_page(self, name: str):
        self.nav.setCurrentRow(self.PAGES.index(name))

    def _header(self, lay, title: str, subtitle: str = ""):
        row = QHBoxLayout()
        row.addWidget(QLabel(title, objectName="h2"))
        if subtitle:
            row.addWidget(QLabel(subtitle, objectName="muted"))
        row.addStretch()
        lay.addLayout(row)
        return row

    # ------------------------------------------------------------------ assistant
    def _build_assistant(self, lay):
        head = self._header(lay, "Assistant", "Type naturally. Exact paths, apps and system questions run instantly without the AI.")
        self.status = QLabel("● Ready", objectName="pill")
        self.latency = QLabel("", objectName="pill")
        self.latency.hide()
        clear = QPushButton("Clear context")
        clear.setToolTip("Clears only the assistant's short-term context. Index, settings and credentials are untouched.")
        clear.clicked.connect(self.clear_context)
        head.addWidget(clear)
        head.addWidget(self.latency)
        head.addWidget(self.status)
        self.chat_log = QTextEdit()
        self.chat_log.setReadOnly(True)
        self.chat_log.setPlaceholderText("Try: open D:\\Projects · largest 10 files in D drive · cpu ram gpu · what is using port 8000")
        lay.addWidget(self.chat_log, 1)
        row = QHBoxLayout()
        self.input = QLineEdit()
        self.input.setPlaceholderText("Ask NemoShell…")
        self.input.returnPressed.connect(self.submit)
        self.mic = QPushButton("🎙")
        self.mic.setToolTip("Capture one voice command (enable in Settings → Voice)")
        self.mic.clicked.connect(self.start_voice)
        self.send = QPushButton("Send", objectName="primary")
        self.send.clicked.connect(self.submit)
        self.cancel_btn = QPushButton("Cancel")
        self.cancel_btn.clicked.connect(self.cancel_request)
        self.cancel_btn.hide()
        row.addWidget(self.input, 1)
        row.addWidget(self.mic)
        row.addWidget(self.cancel_btn)
        row.addWidget(self.send)
        lay.addLayout(row)

    def _welcome(self):
        provider_ready = self.engine.llm_ready
        roots_ready = bool(self.config.indexed_roots)
        parts = ["NemoShell is ready."]
        parts.append(f"AI provider: {self.config.provider.provider} / {self.config.provider.model}." if provider_ready
                     else "No AI provider configured. Local commands still work; add one in Settings → AI Provider for open-ended requests.")
        parts.append(f"Search roots: {len(self.config.indexed_roots)}." if roots_ready
                     else "Add a folder or drive in Settings → File Cache to enable file search.")
        self._append(" ".join(parts))

    def _append(self, text):
        safe = html.escape(str(text))
        safe = re.sub(r"&lt;(b|/b)&gt;", lambda m: "<" + m.group(1) + ">", safe)
        self.chat_log.append(safe.replace("\n", "<br>"))

    def _append_pre(self, text: str, limit: int = 20000):
        text = str(text)
        if len(text) > limit:
            text = text[:limit] + f"\n… ({len(text) - limit:,} more characters not shown)"
        self.chat_log.append("<pre style='font-family:Consolas,Cascadia Mono,monospace; margin:2px 0'>" + html.escape(text) + "</pre>")

    def _busy(self, busy: bool, label: str = ""):
        self.send.setEnabled(not busy)
        self.cancel_btn.setVisible(busy)
        self.status.setText("● " + (label if busy else "Ready"))

    def cancel_request(self):
        self.engine.cancel()
        self._steps = []
        self._rid_bump()
        self._busy(False)
        self._append("Cancelled.")

    def _rid_bump(self):
        self._request_id = getattr(self, "_request_id", 0) + 1

    def submit(self):
        text = self.input.text().strip()
        if not text:
            return
        self.input.clear()
        self._append(f"<b>You:</b> {text}")
        if self.pending_choices:
            choices = self.pending_choices.get("choices", [])
            selected = parse_choice_reply(text, len(choices))
            if selected is not None:
                item = choices[selected]
                query = self.pending_choices.get("query", "")
                self.pending_choices = None
                self._append(f"Selected result {selected + 1}: {item.get('path') or item.get('name')}")
                self.engine.agent.record_user_message(text)
                action = ({"type": "open_app_candidate", "candidate": item["candidate"], "query": query}
                          if item.get("type") == "app" else {"type": "open_path", "path": item["path"]})
                self._plan, self._steps, self._outputs = {}, [], []
                self._trace = self.engine.new_trace(text)
                self._busy(True, "Opening…")
                self._run_action(action, direct=True)
                return
            if text.casefold() in {"cancel", "never mind", "nevermind"}:
                self.pending_choices = None
                self._append("Previous selection cancelled.")
                return
            if text.isdigit() or text.casefold() in {"first", "second", "third", "fourth", "fifth"}:
                self._append("That number is not in the result list. Choose one of the displayed numbers.")
                self.input.setText(text)
                return
            self.pending_choices = None
            self._append("Starting a new request; the previous selection was dismissed.")
        self._start_plan(text)

    def _start_plan(self, text: str):
        self._rid_bump()
        self.engine.cancel()
        self._busy(True, "Working…")
        self.latency.hide()
        worker = PlanWorker(self.engine, text)
        rid = self._request_id
        worker.completed.connect(lambda plan, trace, r=rid: self.handle_plan(plan, trace, r))
        worker.failed.connect(lambda err, r=rid: self.handle_error(err, r))
        self._track_worker(worker).start()

    def handle_error(self, error, rid=None):
        if rid is not None and rid != self._request_id:
            return
        self._busy(False)
        self._append("NemoShell error: " + error)

    def handle_plan(self, plan, trace=None, rid=None):
        if rid is not None and rid != self._request_id:
            return  # superseded by a newer request
        self._plan, self._trace, self._outputs = plan, trace, []
        summary = str(plan.get("summary", ""))
        if summary:
            self._append("<b>Nemo:</b> " + summary)
        self._steps = list(plan.get("actions", []))
        if not self._steps:
            self._finish(False, "No actionable plan was returned.")
            return
        self._step_index = 0
        self._process_next_action()

    def _process_next_action(self):
        if self._step_index >= len(self._steps):
            self._finish(True, "\n".join(self._outputs), quiet=True)
            return
        action = self._steps[self._step_index]
        mode, reason = self.engine.check(action, self._plan)
        typ = action.get("type")
        if mode == "block":
            self._finish(False, "Blocked: " + reason)
            return
        if mode == "clarify" or typ == "ask_user":
            question = str(action.get("question") or reason)
            choices = action.get("choices") or []
            if self._plan.get("route") == "local" or not self.engine.llm_ready:
                self._finish(False, question)
                return
            if len(choices) >= 2:
                choice = pick_choice(question, [str(x) for x in choices], self.config.theme, self)
                ok = choice is not None
            elif choices:
                choice, ok = QInputDialog.getItem(self, "NemoShell needs clarification", question,
                                                  [str(x) for x in choices], 0, False)
            else:
                choice, ok = QInputDialog.getText(self, "NemoShell needs clarification", question)
            if not ok or not str(choice).strip():
                self._finish(False, "Cancelled.")
                return
            selected = str(choice).strip()
            self._append("Selected: " + selected + ". Continuing the previous request…")
            options = " | ".join(str(x) for x in choices) if choices else "(free-text answer)"
            self.engine.remember_result(f"Clarification requested: {question} Options: {options}.")
            self._start_plan(f"For my previous request, my clarification is: {selected}. Continue the original task using this answer.")
            return
        if mode == "confirm":
            if typ == "run_powershell":
                details = ("Exact PowerShell command (runs as your current Windows user):\n\n" + str(action.get("command", "")) +
                           "\n\nReview this carefully. It may change files, processes, services, registry or system settings.")
            else:
                details = json.dumps({k: v for k, v in action.items() if not k.startswith("_")}, indent=2, ensure_ascii=False)
            answer = QMessageBox.question(self, "Confirm action", reason + "\n\n" + details,
                                          QMessageBox.Yes | QMessageBox.No, QMessageBox.No)
            if answer != QMessageBox.Yes:
                self._finish(False, "Action cancelled.")
                return
        self._run_action(action)

    def _run_action(self, action: dict, direct: bool = False):
        if action.get("type") == "run_powershell":
            self._append("<b>PowerShell:</b> " + html.escape(str(action.get("description") or "")))
            self._append_pre("PS> " + str(action.get("command", "")), 4000)
        self._busy(True, "Executing…")
        worker = ExecuteWorker(self.engine, action, self._trace)
        rid = getattr(self, "_request_id", 0)
        worker.completed.connect(lambda result, r=rid, d=direct: self._execution_done(result, r, d))
        self._track_worker(worker).start()

    def _execution_done(self, result, rid, direct=False):
        if rid != getattr(self, "_request_id", 0):
            return
        data = result.data if isinstance(result.data, dict) else None
        if data and data.get("auto_open") and len(data.get("choices", [])) == 1 and not direct:
            self._append(f"✓ {result.message}")
            only = data["choices"][0]
            self._steps.insert(self._step_index + 1, {"type": "open_path", "path": only["path"]})
            self._step_index += 1
            self._process_next_action()
            return
        if data and data.get("choices") and data.get("mode") in {"search_results", "app_choices"}:
            self._show_choices(data)
            if self._trace:
                self.engine.finish(self._trace, True, f"{len(data['choices'])} results")
                self._show_latency()
            return
        if not result.success:
            self._append("✗ " + result.message)
            self.engine.remember_result("Execution failed: " + result.message)
            self._finish(False, result.message, quiet=True)
            return
        if data and data.get("mode") == "powershell":
            self._append_pre(result.message)
            for warning in result.warnings:
                self._append("⚠ " + html.escape(warning))
        else:
            self._append(f"✓ {result.message}")
        self._outputs.append(result.message)
        self.engine.remember_result(result.message)
        if direct:
            self._finish(True, result.message, quiet=True)
            return
        self._step_index += 1
        self._process_next_action()

    def _show_choices(self, payload: dict):
        choices = payload.get("choices", [])
        self.pending_choices = payload
        what = "installed launch targets" if payload.get("mode") == "app_choices" else payload.get("kind", "results")
        query = payload.get("query", "")
        self._append(f"Found {len(choices):,} {what}" + (f" for '{html.escape(str(query))}'" if query else "") +
                     ". Choose in the selection window (Enter opens, Esc closes), or reply with a result number.")
        if payload.get("note"):
            self._append(payload["note"])
        self.engine.remember_result("Pending file choices: " + " | ".join(str(x.get("path") or x.get("name")) for x in choices[:10]))
        self._matrix = show_matrix(self.engine, payload, self.config.theme, None, self._append)
        self._busy(False)
        self.status.setText("● Waiting for your selection")

    def _finish(self, ok: bool, message: str, quiet: bool = False):
        if not quiet and message:
            self._append(("✓ " if ok else "✗ ") + message if not ok else message)
        if self._trace is not None:
            self.engine.finish(self._trace, ok, message)
            self._show_latency()
            self._trace = None
        self._busy(False)

    def _show_latency(self):
        if self._trace is not None:
            self.latency.setText(self._trace.badge())
            self.latency.setToolTip(f"classify {self._trace.classify_ms:.0f} ms · LLM {self._trace.llm_ms:.0f} ms ({self._trace.llm_calls} calls) · run {self._trace.exec_ms:.0f} ms")
            self.latency.show()

    # ------------------------------------------------------------------ history
    def _build_history(self, lay):
        row = self._header(lay, "History", "Every request, where it was handled and how long it took.")
        refresh = QPushButton("Refresh")
        refresh.clicked.connect(self.refresh_history)
        row.addWidget(refresh)
        self.history_list = QListWidget()
        self.history_list.itemDoubleClicked.connect(self._history_rerun)
        lay.addWidget(self.history_list, 1)
        lay.addWidget(QLabel("Double-click an entry to put it back in the assistant.", objectName="muted"))

    def refresh_history(self):
        self.history_list.clear()
        for row in reversed(self.engine.metrics.recent(300)):
            route = "AI " if row.get("llm_calls") else "local"
            mark = "✓" if row.get("ok") else "✗"
            item = QListWidgetItem(f"{row.get('ts', '')[5:16]}  {mark}  [{route} {row.get('total_ms', 0):.0f} ms]  {row.get('input', '')}")
            item.setToolTip(str(row.get("message", "")))
            item.setData(Qt.UserRole, row.get("input", ""))
            self.history_list.addItem(item)

    def _history_rerun(self, item):
        self.show_page("Assistant")
        self.input.setText(item.data(Qt.UserRole) or "")
        self.input.setFocus()

    # ------------------------------------------------------------------ commands
    def _build_commands(self, lay):
        self._header(lay, "Custom commands", "Short names for things you do often. Commands only use NemoShell's safe, typed actions.")
        body = QHBoxLayout()
        left = QVBoxLayout()
        self.cmd_list = QListWidget()
        self.cmd_list.currentTextChanged.connect(self._cmd_selected)
        new = QPushButton("New command")
        new.clicked.connect(lambda: self._cmd_load(None))
        left.addWidget(self.cmd_list, 1)
        left.addWidget(new)
        lw = QWidget(); lw.setLayout(left); lw.setFixedWidth(210)
        body.addWidget(lw)
        form = QFormLayout()
        self.cmd_name = QLineEdit(); self.cmd_name.setPlaceholderText("rag")
        self.cmd_type = QComboBox(); self.cmd_type.addItems(EXECUTION_TYPES)
        self.cmd_desc = QLineEdit()
        self.cmd_aliases = QLineEdit(); self.cmd_aliases.setPlaceholderText("comma separated, e.g. r, searcher")
        self.cmd_target = QLineEdit()
        self.cmd_action = QComboBox(); self.cmd_action.addItems(["start", "stop", "restart", "status"])
        self.cmd_params = QLineEdit(); self.cmd_params.setPlaceholderText('optional JSON, e.g. {"browser": "brave"}')
        self.cmd_args = QLineEdit(); self.cmd_args.setPlaceholderText("names usable as {name} in the target, e.g. query")
        self.cmd_shortcut = QLineEdit(); self.cmd_shortcut.setPlaceholderText("optional global shortcut, e.g. Ctrl+Alt+R")
        self.cmd_confirm = QCheckBox("Ask for confirmation before running")
        self.cmd_steps = QPlainTextEdit(); self.cmd_steps.setPlaceholderText(
            '[{"type": "open_app", "app": "vscode"}, {"type": "start_service", "service": "ChanduRAGSearcher"}]')
        self.cmd_steps.setMaximumHeight(110)
        for label, widget in [("Name", self.cmd_name), ("Type", self.cmd_type), ("Description", self.cmd_desc),
                              ("Aliases", self.cmd_aliases), ("Target", self.cmd_target), ("Service action", self.cmd_action),
                              ("Extra parameters", self.cmd_params), ("Arguments", self.cmd_args),
                              ("Shortcut", self.cmd_shortcut), ("Steps (sequence)", self.cmd_steps)]:
            form.addRow(label, widget)
        form.addRow(self.cmd_confirm)
        self.cmd_msg = QLabel("", objectName="muted")
        self.cmd_msg.setWordWrap(True)
        form.addRow(self.cmd_msg)
        buttons = QHBoxLayout()
        save = QPushButton("Save", objectName="primary"); save.clicked.connect(self.save_command)
        delete = QPushButton("Delete", objectName="danger"); delete.clicked.connect(self.delete_command)
        buttons.addWidget(save); buttons.addWidget(delete); buttons.addStretch()
        form.addRow(buttons)
        body.addLayout(form, 1)
        lay.addLayout(body, 1)
        lay.addWidget(QLabel("Types: app (launch an app) · path (open a file/folder) · url ({query} allowed) · service (registered project) · "
                             "operation (read-only Windows check) · script · powershell (always confirmed) · sequence (JSON list of steps).",
                             objectName="muted"))

    def refresh_commands(self):
        self.engine.commands.load()
        self.cmd_list.blockSignals(True)
        self.cmd_list.clear()
        self.cmd_list.addItems(sorted(self.engine.commands.commands))
        self.cmd_list.blockSignals(False)
        if self.engine.commands.load_error:
            self.cmd_msg.setText(self.engine.commands.load_error + " A backup was kept next to the file.")

    def _cmd_selected(self, name: str):
        self._cmd_load(self.engine.commands.commands.get(name))

    def _cmd_load(self, cmd: CustomCommand | None):
        cmd = cmd or CustomCommand(name="")
        self.cmd_name.setText(cmd.name); self.cmd_type.setCurrentText(cmd.execution_type)
        self.cmd_desc.setText(cmd.description); self.cmd_aliases.setText(", ".join(cmd.aliases))
        self.cmd_target.setText(cmd.target); self.cmd_action.setCurrentText(cmd.action)
        self.cmd_params.setText(json.dumps(cmd.params) if cmd.params else "")
        self.cmd_args.setText(", ".join(cmd.args)); self.cmd_shortcut.setText(cmd.shortcut)
        self.cmd_confirm.setChecked(cmd.confirm)
        self.cmd_steps.setPlainText(json.dumps(cmd.steps, indent=1) if cmd.steps else "")
        self.cmd_msg.setText("")

    def _cmd_from_form(self) -> CustomCommand:
        split = lambda text: [p.strip() for p in text.split(",") if p.strip()]
        params = json.loads(self.cmd_params.text()) if self.cmd_params.text().strip() else {}
        steps = json.loads(self.cmd_steps.toPlainText()) if self.cmd_steps.toPlainText().strip() else []
        if not isinstance(params, dict) or not isinstance(steps, list):
            raise ValueError("Extra parameters must be a JSON object and steps a JSON list.")
        return CustomCommand(name=self.cmd_name.text().strip().lower(), execution_type=self.cmd_type.currentText(),
                             description=self.cmd_desc.text().strip(), aliases=[a.lower() for a in split(self.cmd_aliases.text())],
                             target=self.cmd_target.text().strip(), action=self.cmd_action.currentText(), params=params,
                             steps=steps, args=split(self.cmd_args.text()), shortcut=self.cmd_shortcut.text().strip(),
                             confirm=self.cmd_confirm.isChecked())

    def save_command(self):
        try:
            cmd = self._cmd_from_form()
        except (ValueError, json.JSONDecodeError) as exc:
            self.cmd_msg.setText(f"✗ {exc}")
            return
        policy = lambda a: validate_action(a, self.config.indexed_roots, self.config.grid_rows, self.config.grid_columns)
        problems = self.engine.commands.upsert(cmd, policy)
        if problems:
            self.cmd_msg.setText("✗ " + "\n✗ ".join(problems))
            return
        self.cmd_msg.setText(f"✓ Saved '{cmd.name}'. Try it in the command bar.")
        self.refresh_commands()
        self.commands_changed.emit()

    def delete_command(self):
        name = self.cmd_name.text().strip().lower()
        if name in self.engine.commands.commands and QMessageBox.question(self, "Delete command", f"Delete '{name}'?") == QMessageBox.Yes:
            self.engine.commands.delete(name)
            self._cmd_load(None)
            self.refresh_commands()
            self.commands_changed.emit()

    # ------------------------------------------------------------------ projects
    def _build_projects(self, lay):
        row = self._header(lay, "Projects", "Local backends registered in services.json. NemoShell never invents start commands.")
        reload_btn = QPushButton("Reload"); reload_btn.clicked.connect(self.refresh_projects)
        open_cfg = QPushButton("Open config folder")
        open_cfg.clicked.connect(lambda: __import__("nemoshell.windows", fromlist=["open_path"]).open_path(str(registry_path().parent)))
        row.addWidget(reload_btn); row.addWidget(open_cfg)
        self.project_list = QListWidget()
        lay.addWidget(self.project_list, 1)
        buttons = QHBoxLayout()
        for label, kind in [("Start", "start_service"), ("Stop", "stop_service"), ("Restart", "restart_service"), ("Status", "service_status")]:
            b = QPushButton(label, objectName="primary" if kind == "start_service" else "")
            b.clicked.connect(lambda _=False, k=kind: self._project_action(k))
            buttons.addWidget(b)
        buttons.addStretch()
        lay.addLayout(buttons)
        self.project_out = QPlainTextEdit(); self.project_out.setReadOnly(True); self.project_out.setMaximumHeight(140)
        lay.addWidget(self.project_out)
        lay.addWidget(QLabel(f"Configuration file: {registry_path()} · see services.example.json for the format.", objectName="muted"))

    def refresh_projects(self):
        self.project_list.clear()
        services = load_services()
        self.project_list.addItems(sorted(services))
        if not services:
            self.project_out.setPlainText("No projects registered yet. Copy services.example.json to the configuration file above and edit it.")

    def _project_action(self, kind: str):
        item = self.project_list.currentItem()
        if not item:
            self.project_out.setPlainText("Select a project first.")
            return
        action = {"type": kind, "service": item.text()}
        mode, reason = self.engine.check(action)
        if mode == "confirm" and QMessageBox.question(self, "Confirm", f"{reason}\n\n{kind} {item.text()}?") != QMessageBox.Yes:
            return
        self.project_out.setPlainText("Working…")
        worker = ExecuteWorker(self.engine, action)
        worker.completed.connect(lambda r: self.project_out.setPlainText(r.message))
        self._track_worker(worker).start()

    # ------------------------------------------------------------------ monitor
    def _build_monitor(self, lay):
        self._header(lay, "System monitor", "Live, local, no AI. Updates only while this page is open.")
        self.cpu_bar, self.ram_bar = QProgressBar(), QProgressBar()
        self.cpu_label, self.ram_label = QLabel("CPU"), QLabel("RAM")
        for label, bar in [(self.cpu_label, self.cpu_bar), (self.ram_label, self.ram_bar)]:
            bar.setRange(0, 100); bar.setTextVisible(True); bar.setFixedHeight(22)
            lay.addWidget(label); lay.addWidget(bar)
        self.monitor_text = QPlainTextEdit(); self.monitor_text.setReadOnly(True)
        lay.addWidget(self.monitor_text, 1)
        self.monitor_timer = QTimer(self, interval=2000)
        self.monitor_timer.timeout.connect(self._monitor_tick)
        self._monitor_slow_n = 0
        self._monitor_worker = None

    def _monitor_tick(self):
        try:
            import psutil
            cpu = psutil.cpu_percent(interval=None)
            mem = psutil.virtual_memory()
            self.cpu_bar.setValue(int(cpu)); self.ram_bar.setValue(int(mem.percent))
            self.cpu_label.setText(f"CPU  {cpu:.0f}%")
            self.ram_label.setText(f"RAM  {mem.used / 1024 ** 3:.1f} / {mem.total / 1024 ** 3:.1f} GB")
        except Exception as exc:  # noqa: BLE001
            self.cpu_label.setText(f"CPU unavailable: {exc}")
        self._monitor_slow_n += 1
        if self._monitor_slow_n % 3 == 0:
            self._monitor_slow()

    def _monitor_slow(self):
        if self._monitor_worker and self._monitor_worker.isRunning():
            return
        self._monitor_worker = MonitorWorker()
        self._monitor_worker.done.connect(self.monitor_text.setPlainText)
        self._track_worker(self._monitor_worker).start()

    # ------------------------------------------------------------------ settings
    def _build_settings(self, lay):
        self._header(lay, "Settings")
        self.settings_tabs = QTabWidget()
        self._build_provider_settings()
        self._build_general_settings()
        self._build_voice_settings()
        self._build_index_settings()
        self._build_alias_settings()
        self._build_services_settings()
        lay.addWidget(self.settings_tabs, 1)
        self.settings_page_index = self.PAGES.index("Settings")

    @property
    def settings_tab(self):
        return self.pages["Settings"]

    def _build_provider_settings(self):
        page = QWidget(); form = QFormLayout(page)
        self.provider = QComboBox()
        for label, key in [("OpenAI-compatible", "openai_compatible"), ("NVIDIA", "nvidia"), ("OpenAI", "openai"),
                           ("Groq", "groq"), ("OpenRouter", "openrouter"), ("Google Gemini", "gemini"), ("Anthropic Claude", "anthropic")]:
            self.provider.addItem(label, key)
        self.base_url = QLineEdit(self.config.provider.base_url)
        self.model = QLineEdit(self.config.provider.model)
        self.api_key = QLineEdit(); self.api_key.setEchoMode(QLineEdit.Password)
        self.api_key.setPlaceholderText("Paste API key (stored in Windows Credential Manager)")
        self.temperature = QDoubleSpinBox(); self.temperature.setRange(0, 2); self.temperature.setSingleStep(0.1)
        self.temperature.setValue(self.config.provider.temperature)
        self.max_tokens = QSpinBox(); self.max_tokens.setRange(256, 32000); self.max_tokens.setValue(self.config.provider.max_tokens)
        self.timeout = QSpinBox(); self.timeout.setRange(5, 180); self.timeout.setValue(self.config.provider.timeout_seconds)
        for label, widget in [("Provider", self.provider), ("API base URL", self.base_url), ("Model name", self.model),
                              ("API key", self.api_key), ("Temperature", self.temperature),
                              ("Max output tokens", self.max_tokens), ("Request timeout (seconds)", self.timeout)]:
            form.addRow(label, widget)
        buttons = QHBoxLayout()
        save = QPushButton("Save provider", objectName="primary"); save.clicked.connect(self.save_provider)
        test = QPushButton("Test connection"); test.clicked.connect(self.test_provider)
        buttons.addWidget(save); buttons.addWidget(test); buttons.addStretch()
        form.addRow(buttons)
        form.addRow(QLabel("The AI is only used for requests NemoShell cannot understand locally.", objectName="muted"))
        self.provider.currentIndexChanged.connect(self.provider_changed)
        self.provider.setCurrentIndex(max(0, self.provider.findData(self.config.provider.provider)))
        self.settings_tabs.addTab(page, "AI Provider")

    def provider_changed(self):
        p = self.provider.currentData()
        defaults = {"openai": "https://api.openai.com/v1", "nvidia": "https://integrate.api.nvidia.com/v1",
                    "groq": "https://api.groq.com/openai/v1", "openrouter": "https://openrouter.ai/api/v1",
                    "gemini": "https://generativelanguage.googleapis.com", "anthropic": "https://api.anthropic.com/v1"}
        if p in defaults:
            self.base_url.setText(defaults[p])
        models = {"openai": "gpt-4.1-mini", "nvidia": "nvidia/nemotron-3.5-lightning-30b-a3b", "groq": "openai/gpt-oss-20b",
                  "openrouter": "openai/gpt-4.1-mini", "gemini": "gemini-2.5-flash", "anthropic": "claude-sonnet-4-20250514"}
        if p in models:
            self.model.setText(models[p])

    def _build_general_settings(self):
        page = QWidget(); form = QFormLayout(page)
        self.rows = QSpinBox(); self.rows.setRange(1, 20); self.rows.setValue(self.config.grid_rows)
        self.columns = QSpinBox(); self.columns.setRange(1, 20); self.columns.setValue(self.config.grid_columns)
        self.theme_box = QComboBox(); self.theme_box.addItems(["dark", "light"]); self.theme_box.setCurrentText(self.config.theme)
        self.routing_box = QComboBox()
        self.routing_box.addItem("AI first — every request goes to the AI provider", "ai_first")
        self.routing_box.addItem("Local first — built-in router handles simple requests offline", "local_first")
        self.routing_box.setCurrentIndex(max(0, self.routing_box.findData(self.config.routing_mode)))
        self.cache_check = QCheckBox("Remember validated AI commands for repeated identical requests (commands only, never results)")
        self.cache_check.setChecked(self.config.command_cache_enabled)
        clear_cache = QPushButton("Clear command cache")
        clear_cache.clicked.connect(lambda: self._append(f"Command cache cleared ({self.engine.cache.clear()} entries)."))
        self.hotkey_edit = QLineEdit(self.config.hotkey)
        self.bg_check = QCheckBox("Background mode: closing this window keeps NemoShell running (open the command bar with the shortcut)")
        self.bg_check.setChecked(self.config.background_mode)
        self.tray_check = QCheckBox("Show a notification-area icon (off by default)")
        self.tray_check.setChecked(self.config.show_tray_icon)
        self.blur_check = QCheckBox("Close the command bar when it loses focus")
        self.blur_check.setChecked(self.config.bar_close_on_blur)
        self.startup_check = QCheckBox("Start NemoShell hidden when I sign in to Windows")
        self.startup_check.setChecked(self.config.start_with_windows)
        self.speak_check = QCheckBox("Speak responses (requires optional voice package)")
        self.speak_check.setChecked(self.config.speak_responses)
        save = QPushButton("Save general settings", objectName="primary"); save.clicked.connect(self.save_general)
        quit_btn = QPushButton("Quit NemoShell completely", objectName="danger")
        quit_btn.clicked.connect(self.exit_requested.emit)
        for label, widget in [("Theme", self.theme_box), ("Request handling", self.routing_box),
                              ("Command bar shortcut", self.hotkey_edit),
                              ("Screen grid rows", self.rows), ("Screen grid columns", self.columns)]:
            form.addRow(label, widget)
        for check in (self.cache_check, clear_cache, self.bg_check, self.tray_check, self.blur_check,
                      self.startup_check, self.speak_check):
            form.addRow(check)
        form.addRow(save)
        form.addRow(quit_btn)
        form.addRow(QLabel("To quit while running in the background: use the button above, ask the assistant to exit, or run: python run_nemoshell.py --quit  (and --show to bring this window back).", objectName="muted"))
        self.settings_tabs.addTab(page, "General")

    def _build_voice_settings(self):
        page = QWidget(); form = QFormLayout(page)
        self.voice_check = QCheckBox("Enable voice input")
        self.voice_check.setChecked(self.config.voice_enabled)
        self.voice_auto = QCheckBox("Start listening automatically when the command bar opens")
        self.voice_auto.setChecked(self.config.voice_auto_listen)
        self.voice_ptt = QCheckBox("Push-to-talk: hold the microphone button while speaking")
        self.voice_ptt.setChecked(self.config.voice_push_to_talk)
        privacy = QLabel("Privacy: NemoShell never records continuously. Each activation records one short clip, shown with a red ● REC indicator. "
                         "Recognition uses Google's online speech service, so the clip is uploaded to Google when you finish speaking. "
                         "Nothing is stored by NemoShell. Leave this off if you do not want audio sent online.")
        privacy.setWordWrap(True); privacy.setObjectName("muted")
        mic = QPushButton("Open Windows microphone privacy settings")
        mic.clicked.connect(lambda: __import__("nemoshell.windows", fromlist=["open_path"]).open_path(MIC_SETTINGS_URI))
        save = QPushButton("Save voice settings", objectName="primary"); save.clicked.connect(self.save_voice)
        for w in (self.voice_check, self.voice_auto, self.voice_ptt, privacy, mic, save):
            form.addRow(w)
        self.settings_tabs.addTab(page, "Voice")

    def _build_index_settings(self):
        page = QWidget(); layout = QVBoxLayout(page)
        self.roots_list = QListWidget(); self.roots_list.addItems(self.config.indexed_roots)
        row = QHBoxLayout()
        add = QPushButton("Add folder / drive"); add.clicked.connect(self.add_root)
        remove = QPushButton("Remove selected"); remove.clicked.connect(self.remove_root)
        scan = QPushButton("Index now"); scan.clicked.connect(self.reindex)
        for b in (add, remove, scan):
            row.addWidget(b)
        row.addStretch()
        layout.addWidget(QLabel("Add a folder or drive root (for example D:\\). Every nested folder and file is indexed automatically. "
                                "Indexed locations answer file and size questions instantly; other locations fall back to a bounded live scan.",
                                wordWrap=True))
        layout.addWidget(self.roots_list, 1); layout.addLayout(row)
        self.settings_tabs.addTab(page, "File Cache")

    def _build_alias_settings(self):
        page = QWidget(); layout = QVBoxLayout(page)
        layout.addWidget(QLabel("Short names for apps, folders or files. Say 'open <alias>'. The target can be an installed app name, "
                                "an .exe path, or any file or folder path.", wordWrap=True))
        self.alias_table = QTableWidget(0, 2)
        self.alias_table.setHorizontalHeaderLabels(["Alias", "Target"])
        self.alias_table.horizontalHeader().setSectionResizeMode(1, QHeaderView.Stretch)
        for alias, target in load_app_aliases().items():
            self._alias_row(alias, target)
        row = QHBoxLayout()
        add = QPushButton("Add"); add.clicked.connect(lambda: self._alias_row("", ""))
        browse = QPushButton("Browse for target…"); browse.clicked.connect(self._alias_browse)
        remove = QPushButton("Remove selected"); remove.clicked.connect(lambda: self.alias_table.removeRow(self.alias_table.currentRow()))
        save = QPushButton("Save aliases", objectName="primary"); save.clicked.connect(self.save_aliases)
        for b in (add, browse, remove, save):
            row.addWidget(b)
        row.addStretch()
        layout.addWidget(self.alias_table, 1); layout.addLayout(row)
        self.alias_msg = QLabel("", objectName="muted"); layout.addWidget(self.alias_msg)
        self.settings_tabs.addTab(page, "App Aliases")

    def _alias_row(self, alias, target):
        r = self.alias_table.rowCount(); self.alias_table.insertRow(r)
        self.alias_table.setItem(r, 0, QTableWidgetItem(alias)); self.alias_table.setItem(r, 1, QTableWidgetItem(target))

    def _alias_browse(self):
        row = self.alias_table.currentRow()
        if row < 0:
            self.alias_msg.setText("Select a row first."); return
        path, _ = QFileDialog.getOpenFileName(self, "Choose a program or file")
        if path:
            self.alias_table.setItem(row, 1, QTableWidgetItem(path))

    def save_aliases(self):
        aliases = {}
        for r in range(self.alias_table.rowCount()):
            a = (self.alias_table.item(r, 0) or QTableWidgetItem("")).text().strip().casefold()
            t = (self.alias_table.item(r, 1) or QTableWidgetItem("")).text().strip()
            if a and t:
                aliases[a] = t
        save_app_aliases(aliases)
        invalidate_inventory()
        self.alias_msg.setText(f"✓ Saved {len(aliases)} alias(es).")

    def _build_services_settings(self):
        page = QWidget(); layout = QVBoxLayout(page)
        info = QLabel("Register local projects in the Projects page's configuration file. Each entry defines an executable, argument list, "
                      "working directory, health-check URL and browser URL.\n\n" + f"Configuration file: {registry_path()}", wordWrap=True)
        layout.addWidget(info); layout.addStretch()
        self.settings_tabs.addTab(page, "Services")

    # ------------------------------------------------------------------ settings actions
    def save_provider(self):
        provider = self.provider.currentData()
        key = self.api_key.text().strip() or get_api_key(provider)
        if self.api_key.text().strip():
            try:
                store_api_key(provider, key)
            except Exception as e:  # noqa: BLE001
                QMessageBox.warning(self, "Credential storage", str(e)); return
        self.config.provider = ProviderConfig(provider=provider, base_url=self.base_url.text().strip(), model=self.model.text().strip(),
                                              api_key=key, temperature=self.temperature.value(), max_tokens=self.max_tokens.value(),
                                              timeout_seconds=self.timeout.value())
        self.config.save()
        self.engine.rebuild()
        self.api_key.clear()
        self._append(f"Provider settings saved: {provider} / {self.config.provider.model}")

    def test_provider(self):
        self.save_provider()
        agent = self.engine.agent
        if not agent:
            return
        self._append("Testing provider…")
        outer = self

        class TestWorker(QThread):
            done = Signal(str); failed = Signal(str)
            def run(self):
                try:
                    r = asyncio.run(agent.provider.complete("You are a connection test assistant.", 'Return {"actions":[],"summary":"connection successful"}.'))
                    self.done.emit(r.raw[:500])
                except Exception as e:  # noqa: BLE001
                    self.failed.emit(str(e))
        worker = TestWorker()
        worker.done.connect(lambda s: outer._append("Provider connected. Response: " + s))
        worker.failed.connect(lambda e: outer._append("Provider test failed: " + e))
        self._track_worker(worker).start()

    def save_general(self):
        try:
            parse_hotkey(self.hotkey_edit.text())
        except ValueError as exc:
            QMessageBox.warning(self, "Shortcut", str(exc)); return
        self.config.grid_rows, self.config.grid_columns = self.rows.value(), self.columns.value()
        self.config.start_with_windows = self.startup_check.isChecked()
        self.config.speak_responses = self.speak_check.isChecked()
        self.config.background_mode = self.bg_check.isChecked()
        self.config.show_tray_icon = self.tray_check.isChecked()
        self.config.routing_mode = self.routing_box.currentData()
        self.config.command_cache_enabled = self.cache_check.isChecked()
        self.config.bar_close_on_blur = self.blur_check.isChecked()
        theme_changed = self.theme_box.currentText() != self.config.theme
        self.config.theme = self.theme_box.currentText()
        new_key = self.hotkey_edit.text().strip()
        key_changed = new_key != self.config.hotkey
        self.config.hotkey = new_key
        self.config.save()
        try:
            set_startup(self.config.start_with_windows)
        except Exception as e:  # noqa: BLE001
            QMessageBox.warning(self, "Startup setting", str(e))
        self.engine.rebuild()
        self.set_tray_visible(self.config.show_tray_icon)
        if theme_changed:
            self.apply_theme(self.config.theme)
        if key_changed:
            self.hotkey_changed.emit(new_key)
        self._append("General settings saved.")

    def save_voice(self):
        self.config.voice_enabled = self.voice_check.isChecked()
        self.config.voice_auto_listen = self.voice_auto.isChecked() and self.config.voice_enabled
        self.config.voice_push_to_talk = self.voice_ptt.isChecked()
        self.config.save()
        self._append("Voice settings saved." + (" Voice input is ON." if self.config.voice_enabled else " Voice input is OFF."))

    def add_root(self):
        folder = QFileDialog.getExistingDirectory(self, "Choose a folder to index")
        if folder and folder not in [self.roots_list.item(i).text() for i in range(self.roots_list.count())]:
            self.roots_list.addItem(folder)
            self._save_roots()

    def remove_root(self):
        for item in self.roots_list.selectedItems():
            self.roots_list.takeItem(self.roots_list.row(item))
        self._save_roots()

    def _save_roots(self):
        raw_roots = [self.roots_list.item(i).text() for i in range(self.roots_list.count())]
        self.config.indexed_roots = normalize_roots(raw_roots)
        self.roots_list.clear(); self.roots_list.addItems(self.config.indexed_roots)
        self.config.save()
        self.engine.rebuild()
        if hasattr(self, "watcher"):
            self.watcher.restart(self.config.indexed_roots)

    def reindex(self):
        roots = self.config.indexed_roots
        if not roots:
            self._append("Add one or more folders in Settings → File Cache first.")
            return
        if self.index_worker and self.index_worker.isRunning():
            self._append("Indexing is already running.")
            return
        self.status.setText("● Indexing in background…")
        self._append("Background indexing started. You can continue using NemoShell.")
        self.index_worker = IndexWorker(self.index, roots)
        self.index_worker.progress.connect(lambda n: self.status.setText(f"● Indexed {n:,} entries…"))
        self.index_worker.completed.connect(self._index_done)
        self.index_worker.failed.connect(self._index_failed)
        self._track_worker(self.index_worker).start()

    def _index_done(self, count, errors):
        self.status.setText("● Ready")
        scoped = self.index.count_roots(self.config.indexed_roots)
        self._append(f"Background index complete: {count:,} entries visited; {errors:,} inaccessible. Records under configured roots: {scoped:,}.")

    def _index_failed(self, error):
        self.status.setText("● Ready")
        self._append("Indexing failed: " + error)

    # ------------------------------------------------------------------ diagnostics
    def _build_diagnostics(self, lay):
        row = self._header(lay, "Diagnostics", "Proof that simple requests never touch the AI.")
        refresh = QPushButton("Refresh"); refresh.clicked.connect(self.refresh_diagnostics)
        logs = QPushButton("Open log folder")
        logs.clicked.connect(lambda: __import__("nemoshell.windows", fromlist=["open_path"]).open_path(str(self.config.data_dir / "logs")))
        row.addWidget(refresh); row.addWidget(logs)
        self.diag_summary = QLabel("", wordWrap=True)
        lay.addWidget(self.diag_summary)
        self.diag_log = QPlainTextEdit(); self.diag_log.setReadOnly(True)
        lay.addWidget(self.diag_log, 1)

    def refresh_diagnostics(self):
        s = self.engine.metrics.summary()
        from nemoshell import __version__
        self.diag_summary.setText(
            f"NemoShell {__version__}\n"
            f"Request handling: {'AI first' if self.config.routing_mode == 'ai_first' else 'local first'}  ·  command cache: "
            f"{'on' if self.config.command_cache_enabled else 'off'} ({len(self.engine.cache.entries)} entries)\n"
            f"Requests recorded: {s['requests']}  ·  used the AI: {s['llm_requests']}  ·  no AI call (cache/local): {s['local_requests']}\n"
            f"Average latency — no-AI requests: {s['avg_local_ms']} ms  ·  AI requests: {s['avg_llm_request_ms']} ms\n"
            f"Command bar shortcut: {self.config.hotkey} — {self.hotkey_status}\n"
            f"Background mode: {'on' if self.config.background_mode else 'off'}  ·  tray icon: {'on' if self.config.show_tray_icon else 'off'}  ·  "
            f"voice: {'on' if self.config.voice_enabled else 'off'}  ·  theme: {self.config.theme}\n"
            f"Index: {self.index.count():,} entries  ·  data folder: {self.config.data_dir}")
        log = self.config.data_dir / "logs" / "nemoshell.log"
        try:
            self.diag_log.setPlainText("\n".join(log.read_text(encoding="utf-8", errors="replace").splitlines()[-120:]))
        except OSError:
            self.diag_log.setPlainText("No log file yet.")

    # ------------------------------------------------------------------ voice, theme, tray, lifecycle
    def start_voice(self):
        if not self.config.voice_enabled:
            QMessageBox.information(self, "Voice input", "Voice input is off. Enable it in Settings → Voice (it sends audio to Google for recognition).")
            return
        self.mic.setEnabled(False); self.status.setText("● 🔴 Listening…")
        self.voice_worker = VoiceWorker(False)
        self.voice_worker.recognized.connect(self.voice_done)
        self.voice_worker.failed.connect(self.voice_failed)
        self.voice_worker.finished.connect(lambda: self.mic.setEnabled(True))
        self._track_worker(self.voice_worker).start()

    def voice_done(self, text):
        self.status.setText("● Ready")
        self.input.setText(text)  # show it; the user decides whether to send
        self.input.setFocus()

    def voice_failed(self, error):
        self.status.setText("● Ready")
        QMessageBox.information(self, "Voice input", error)

    def apply_theme(self, name: str):
        self.setStyleSheet(main_stylesheet(name))
        self.theme_changed.emit(name)

    def set_tray_visible(self, visible: bool):
        if visible and self.tray is None and QSystemTrayIcon.isSystemTrayAvailable():
            self.tray = QSystemTrayIcon(self)
            self.tray.setIcon(self.style().standardIcon(QStyle.SP_ComputerIcon))
            self.tray.setToolTip("NemoShell")
            menu = QMenu()
            show = QAction("Open NemoShell", self); show.triggered.connect(self.bring_to_front)
            quit_action = QAction("Exit", self); quit_action.triggered.connect(self.exit_requested.emit)
            menu.addAction(show); menu.addSeparator(); menu.addAction(quit_action)
            self.tray.setContextMenu(menu)
            self.tray.activated.connect(lambda r: self.bring_to_front() if r == QSystemTrayIcon.Trigger else None)
        if self.tray is not None:
            self.tray.setVisible(visible)

    def bring_to_front(self):
        self.showNormal(); self.raise_(); self.activateWindow()

    def can_hide_safely(self) -> bool:
        """Hiding is only allowed while some way back (shortcut or tray icon) is known to work."""
        return self.hotkey_ok or bool(self.tray and self.tray.isVisible())

    def clear_context(self):
        if self.engine.agent:
            self.engine.agent.clear_context()
        self.pending_choices = None
        self._append("Conversation context cleared. Your indexed files, settings and credentials were not changed.")

    def _track_worker(self, worker):
        self._workers.add(worker)
        worker.finished.connect(lambda w=worker: self._workers.discard(w))
        return worker

    def _shutdown_workers(self):
        if self._shutting_down:
            return
        self._shutting_down = True
        try:
            self.engine.cancel()
            if hasattr(self, "watcher"):
                self.watcher.stop()
            if self.index_worker and self.index_worker.isRunning():
                self.index_worker.cancel()
            for worker in list(self._workers):
                if worker.isRunning():
                    worker.wait(5000)
        except Exception:  # noqa: BLE001
            pass

    def closeEvent(self, event):
        if self.config.background_mode and self.can_hide_safely() and not self._shutting_down:
            event.ignore()
            self.hide()
            return
        event.accept()
        self.exit_requested.emit()
