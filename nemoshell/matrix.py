"""Matrix selection window: a scrolling grid of cards for files, folders, apps, projects and choices.

The grid is a QListView in icon mode over a model, so only the cards on screen are ever painted;
previews are rendered lazily on a small thread pool and cached, which keeps 1,000+ results responsive.
"""
from __future__ import annotations

import time
from collections import OrderedDict
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable

from PySide6.QtCore import (QAbstractListModel, QModelIndex, QObject, QRect, QRunnable, QSize, QSortFilterProxyModel, Qt,
                            QThreadPool, QTimer, Signal)
from PySide6.QtGui import QColor, QFont, QFontMetrics, QGuiApplication, QImage, QKeySequence, QPainter, QPen, QPixmap, QShortcut
from PySide6.QtWidgets import (QAbstractItemView, QApplication, QDialog, QHBoxLayout, QLabel, QLineEdit, QListView,
                               QMessageBox, QPushButton, QStyle, QStyledItemDelegate, QStyleOptionViewItem, QVBoxLayout)

from nemoshell import previews
from nemoshell.theme import main_stylesheet, palette

CARD = QSize(192, 166)         # grid cell (card plus gap)
THUMB = QSize(164, 82)
COLUMNS, ROWS = 5, 6           # initial layout; the grid reflows with the window width afterwards
PATH_ROLE = Qt.UserRole + 1
FILTER_ROLE = Qt.UserRole + 2


@dataclass
class MatrixItem:
    kind: str                  # file | folder | app | project | choice
    title: str
    subtitle: str = ""
    path: str = ""
    size: int = 0
    modified: str = ""
    ext: str = ""
    payload: object = field(default=None, repr=False)

    @property
    def parent(self) -> str:
        return str(Path(self.path).parent) if self.path else self.subtitle


def human_size(value: float) -> str:
    value = float(value or 0)
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if value < 1024 or unit == "TB":
            return f"{value:,.0f} {unit}" if unit == "B" else f"{value:,.1f} {unit}"
        value /= 1024
    return f"{value:.1f} TB"


def items_from_payload(payload: dict) -> list[MatrixItem]:
    """Build cards from an executor choice payload (search_results or app_choices)."""
    out: list[MatrixItem] = []
    mode = payload.get("mode")
    for raw in payload.get("choices", []):
        if mode == "app_choices" or raw.get("type") == "app":
            cand = raw.get("candidate", {})
            out.append(MatrixItem("app", str(raw.get("name") or cand.get("name") or "Application"),
                                  str(cand.get("source") or "Installed application"), payload=raw))
        else:
            path = str(raw.get("path", ""))
            is_dir = bool(raw.get("is_dir"))
            out.append(MatrixItem("folder" if is_dir else "file", str(raw.get("name") or Path(path).name or path),
                                  path=path, size=int(raw.get("size") or 0), modified=str(raw.get("modified") or ""),
                                  ext="" if is_dir else Path(path).suffix.lower(), payload=raw))
    return out


class MatrixModel(QAbstractListModel):
    def __init__(self, items: list[MatrixItem], parent=None):
        super().__init__(parent)
        self.items = items

    def rowCount(self, parent=QModelIndex()):
        return 0 if parent.isValid() else len(self.items)

    def data(self, index, role=Qt.DisplayRole):
        if not index.isValid():
            return None
        item = self.items[index.row()]
        if role == Qt.DisplayRole:
            return item.title
        if role == Qt.ToolTipRole:
            return item.path or (f"{item.title}\n{item.subtitle}" if item.subtitle else item.title)
        if role == Qt.UserRole:
            return item
        if role == FILTER_ROLE:
            return f"{item.title} {item.path} {item.subtitle}"
        return None


class _Task(QRunnable):
    def __init__(self, service: "ThumbService", key: str, path: str, kind: str):
        super().__init__()
        self.service, self.key, self.path, self.kind = service, key, path, kind

    def run(self):
        s = self.service
        if s.closed:
            return
        if time.monotonic() - s.touched.get(self.key, 0) > 2.0:   # scrolled past before we got to it
            s.pending.discard(self.key)
            return
        image = previews.render_preview(self.path, self.kind, THUMB, s.dark)
        if image is not None and not s.closed:
            s.rendered.emit(self.key, image)
        else:
            s.pending.discard(self.key)
            s.failed.add(self.key)


class ThumbService(QObject):
    """Lazy preview cache. `request` is cheap and idempotent; rendering happens on 3 worker threads."""
    rendered = Signal(str, QImage)
    updated = Signal()

    def __init__(self, dark: bool = True, max_items: int = 400, parent=None):
        super().__init__(parent)
        self.dark, self.max_items = dark, max_items
        self.cache: OrderedDict[str, QPixmap] = OrderedDict()
        self.pending: set[str] = set()
        self.failed: set[str] = set()
        self.touched: dict[str, float] = {}
        self.closed = False
        self.pool = QThreadPool(self)
        self.pool.setMaxThreadCount(3)
        self.rendered.connect(self._store)
        self.requests = 0

    def get(self, item: MatrixItem) -> QPixmap | None:
        key = item.path
        if not key or item.kind != "file":
            return None
        self.touched[key] = time.monotonic()
        if key in self.cache:
            self.cache.move_to_end(key)
            return self.cache[key]
        kind = previews.preview_kind(key)
        if kind != "none" and key not in self.pending and key not in self.failed:
            self.pending.add(key)
            self.requests += 1
            self.pool.start(_Task(self, key, key, kind))
        return None

    def _store(self, key: str, image: QImage):
        self.pending.discard(key)
        self.cache[key] = QPixmap.fromImage(image)
        while len(self.cache) > self.max_items:
            self.cache.popitem(last=False)
        self.updated.emit()

    def close(self):
        self.closed = True
        self.pool.clear()
        self.pool.waitForDone(2000)


class CardDelegate(QStyledItemDelegate):
    def __init__(self, thumbs: ThumbService, theme: str, parent=None):
        super().__init__(parent)
        self.thumbs, self.c = thumbs, palette(theme)
        self._icons: dict[tuple, QPixmap] = {}

    def sizeHint(self, option, index):
        return CARD

    def _icon(self, item: MatrixItem) -> QPixmap:
        key = (item.kind, item.ext, item.title if item.kind in {"app", "project", "choice"} else "")
        if key not in self._icons:
            label = item.title[:2] if item.kind in {"app", "project", "choice"} else ""
            self._icons[key] = QPixmap.fromImage(previews.icon_image(item.ext, item.kind == "folder", THUMB, label))
        return self._icons[key]

    def paint(self, painter: QPainter, option: QStyleOptionViewItem, index: QModelIndex):
        item: MatrixItem = index.data(Qt.UserRole)
        c = self.c
        painter.save()
        painter.setRenderHint(QPainter.Antialiasing)
        card = option.rect.adjusted(4, 4, -4, -4)
        selected = bool(option.state & QStyle.State_Selected)
        current = bool(option.state & QStyle.State_HasFocus)
        painter.setBrush(QColor(c["select"] if selected else c["surface"]))
        painter.setPen(QPen(QColor(c["accent"] if (selected or current) else c["border"]), 2 if selected else 1))
        painter.drawRoundedRect(card, 10, 10)
        thumb_rect = QRect(card.left() + 8, card.top() + 8, THUMB.width(), THUMB.height())
        pix = self.thumbs.get(item)
        painter.setClipRect(thumb_rect)
        painter.drawPixmap(thumb_rect.topLeft(), pix if pix is not None else self._icon(item))
        painter.setClipping(False)
        x, w = card.left() + 10, card.width() - 20
        y = thumb_rect.bottom() + 6
        bold = QFont(option.font)
        bold.setBold(True)
        bold.setPointSizeF(9)
        small = QFont(option.font)
        small.setPointSizeF(8)
        lines = [(bold, c["text"], item.title)]
        if item.kind in {"file", "folder"}:
            meta = (item.ext.lstrip(".").upper() or ("Folder" if item.kind == "folder" else "File"))
            if item.kind == "file":
                meta += " · " + human_size(item.size)
            lines += [(small, c["muted"], meta), (small, c["muted"], item.parent),
                      (small, c["muted"], item.modified)]
        else:
            lines += [(small, c["muted"], item.subtitle)]
        for font, color, text in lines:
            fm = QFontMetrics(font)
            painter.setFont(font)
            painter.setPen(QColor(color))
            painter.drawText(QRect(x, y, w, fm.height()), Qt.AlignLeft | Qt.AlignVCenter,
                             fm.elidedText(text, Qt.ElideMiddle if text == item.parent else Qt.ElideRight, w))
            y += fm.height() + 1
        painter.restore()


class MatrixDialog(QDialog):
    """open_cb(items, reveal) -> error text or None. Returning None after an open closes the window."""
    opened = Signal(list)

    def __init__(self, items: list[MatrixItem], title: str = "Choose", theme: str = "dark",
                 open_cb: Callable[[list[MatrixItem], bool], str | None] | None = None, parent=None, note: str = "",
                 confirm_over: int = 5):
        super().__init__(parent)
        self.items, self.open_cb, self.confirm_over, self.theme = items, open_cb, confirm_over, theme
        self.setWindowTitle(title)
        self.setObjectName("matrix")
        self.setStyleSheet(main_stylesheet(theme) + f"QDialog#matrix {{ background:{palette(theme)['bg']}; }}")
        c = palette(theme)
        self.model = MatrixModel(items, self)
        self.proxy = QSortFilterProxyModel(self)
        self.proxy.setSourceModel(self.model)
        self.proxy.setFilterRole(FILTER_ROLE)
        self.proxy.setFilterCaseSensitivity(Qt.CaseInsensitive)
        self.thumbs = ThumbService(dark=(theme == "dark"), parent=self)

        root = QVBoxLayout(self)
        root.setContentsMargins(16, 14, 16, 12)
        head = QHBoxLayout()
        self.heading = QLabel(title, objectName="h2")
        self.count = QLabel("", objectName="muted")
        self.filter = QLineEdit(placeholderText="Filter results…  (Ctrl+F)")
        self.filter.setClearButtonEnabled(True)
        self.filter.textChanged.connect(self._filter_changed)
        head.addWidget(self.heading)
        head.addWidget(self.count)
        head.addStretch()
        head.addWidget(self.filter, 1)
        root.addLayout(head)
        if note:
            root.addWidget(QLabel(note, objectName="muted", wordWrap=True))

        self.view = QListView()
        self.view.setViewMode(QListView.IconMode)
        self.view.setResizeMode(QListView.Adjust)
        self.view.setMovement(QListView.Static)
        self.view.setUniformItemSizes(True)
        self.view.setLayoutMode(QListView.Batched)
        self.view.setBatchSize(200)
        self.view.setGridSize(CARD)
        self.view.setSpacing(0)
        self.view.setWrapping(True)
        self.view.setVerticalScrollMode(QAbstractItemView.ScrollPerPixel)
        self.view.verticalScrollBar().setSingleStep(24)
        self.view.setMouseTracking(True)
        self.view.setFrameShape(QListView.NoFrame)
        self.view.setStyleSheet(f"QListView {{ background:{c['bg']}; border:0; }}")
        simple = all(i.kind in {"file", "folder"} for i in items)
        self.view.setSelectionMode(QAbstractItemView.ExtendedSelection if simple else QAbstractItemView.SingleSelection)
        self.view.setModel(self.proxy)
        self.view.setItemDelegate(CardDelegate(self.thumbs, theme, self.view))
        self.view.doubleClicked.connect(lambda _i: self.open_selected())
        self.view.selectionModel().currentChanged.connect(self._current_changed)
        self.view.selectionModel().selectionChanged.connect(lambda *_: self._update_info())
        self.thumbs.updated.connect(self.view.viewport().update)
        root.addWidget(self.view, 1)

        self.info = QLabel("", objectName="muted")
        self.info.setTextInteractionFlags(Qt.TextSelectableByMouse)
        self.info.setWordWrap(True)
        root.addWidget(self.info)
        foot = QHBoxLayout()
        self.folder_btn = QPushButton("Open containing folder")
        self.folder_btn.clicked.connect(lambda: self.open_selected(reveal=True))
        self.copy_btn = QPushButton("Copy path")
        self.copy_btn.clicked.connect(self.copy_path)
        close = QPushButton("Close (Esc)")
        close.clicked.connect(self.reject)
        self.open_btn = QPushButton("Open (Enter)", objectName="primary")
        self.open_btn.clicked.connect(lambda: self.open_selected())
        for b in (self.folder_btn, self.copy_btn):
            foot.addWidget(b)
        foot.addStretch()
        foot.addWidget(close)
        foot.addWidget(self.open_btn)
        root.addLayout(foot)
        if not simple:
            self.folder_btn.hide()
            self.copy_btn.hide()
            self.open_btn.setText("Choose (Enter)")
        QShortcut(QKeySequence("Ctrl+F"), self, activated=lambda: (self.filter.setFocus(), self.filter.selectAll()))
        QShortcut(QKeySequence("Ctrl+A"), self.view, activated=self.view.selectAll)
        self._size_initial()
        self._update_count()
        if self.proxy.rowCount():
            self.view.setCurrentIndex(self.proxy.index(0, 0))
        self.view.setFocus()

    # ------------------------------------------------------------ layout
    def _size_initial(self):
        screen = QGuiApplication.primaryScreen()
        avail = screen.availableGeometry() if screen else QRect(0, 0, 1280, 800)
        want_w = COLUMNS * CARD.width() + 70
        want_h = ROWS * CARD.height() + 150
        self.resize(min(want_w, int(avail.width() * 0.95)), min(want_h, int(avail.height() * 0.92)))

    def visible_columns(self) -> int:
        return max(1, self.view.viewport().width() // CARD.width())

    # ------------------------------------------------------------ state
    def _filter_changed(self, text: str):
        self.proxy.setFilterFixedString(text)
        self._update_count()
        if self.proxy.rowCount():
            self.view.setCurrentIndex(self.proxy.index(0, 0))
        self._update_info()

    def _update_count(self):
        total, shown = len(self.items), self.proxy.rowCount()
        self.count.setText(f"{total:,} results" if shown == total else f"{shown:,} of {total:,} results")

    def _current_changed(self, current, _previous):
        self._update_info()

    def selected_items(self) -> list[MatrixItem]:
        rows = sorted({self.proxy.mapToSource(i).row() for i in self.view.selectionModel().selectedIndexes()})
        chosen = [self.items[r] for r in rows]
        if not chosen:
            cur = self.view.currentIndex()
            if cur.isValid():
                chosen = [self.items[self.proxy.mapToSource(cur).row()]]
        return chosen

    def _update_info(self):
        sel = self.selected_items()
        if not sel:
            self.info.setText("")
        elif len(sel) == 1:
            i = sel[0]
            self.info.setText(i.path or (f"{i.title} — {i.subtitle}" if i.subtitle else i.title))
        else:
            self.info.setText(f"{len(sel):,} selected · {sel[0].path} …")
        self.open_btn.setEnabled(bool(sel))

    # ------------------------------------------------------------ actions
    def open_selected(self, reveal: bool = False):
        sel = self.selected_items()
        if not sel:
            return
        if not reveal and len(sel) > self.confirm_over:
            ask = QMessageBox.question(self, "Open many items", f"Open all {len(sel)} selected items?")
            if ask != QMessageBox.Yes:
                return
        if reveal:
            sel = sel[:1]
        error = self.open_cb(sel, reveal) if self.open_cb else None
        if error:
            self.info.setText("✗ " + error)
            return
        self.opened.emit(sel)
        if not reveal:
            self.accept()

    def copy_path(self):
        sel = self.selected_items()
        if sel:
            QApplication.clipboard().setText("\n".join(i.path for i in sel if i.path))
            self.info.setText(f"Copied {len(sel)} path(s).")

    def keyPressEvent(self, event):
        key = event.key()
        if key in (Qt.Key_Return, Qt.Key_Enter):
            if self.filter.hasFocus():
                self.view.setFocus()
            else:
                self.open_selected()
            return
        super().keyPressEvent(event)

    def done(self, result):
        self.thumbs.close()
        super().done(result)


# ---------------------------------------------------------------------------- integration helpers
def make_open_cb(engine, query: str = "", log: Callable[[str], None] | None = None, parent=None):
    """Callback for MatrixDialog: every open goes through the same policy check as any other action."""
    from nemoshell import windows

    def say(text: str):
        if log:
            log(text)

    def callback(items: list[MatrixItem], reveal: bool) -> str | None:
        if reveal:
            try:
                windows.reveal_path(items[0].path)
            except Exception as exc:  # noqa: BLE001
                return f"{exc.__class__.__name__}: {exc}"
            say(f"Showing {items[0].path} in its folder.")
            return None
        errors = []
        for item in items:
            if item.kind == "app":
                raw = item.payload if isinstance(item.payload, dict) else {}
                action = {"type": "open_app_candidate", "candidate": raw.get("candidate"), "query": query}
            else:
                action = {"type": "open_path", "path": item.path}
            mode, reason = engine.check(action)
            if mode in {"block", "clarify"}:
                errors.append(f"{item.title}: {reason}")
                continue
            if mode == "confirm":
                answer = QMessageBox.question(parent, "Confirm", f"{reason}\n\n{item.path or item.title}",
                                              QMessageBox.Yes | QMessageBox.No, QMessageBox.No)
                if answer != QMessageBox.Yes:
                    continue
            result = engine.execute(action)
            if result.success:
                say("✓ " + result.message)
            else:
                errors.append(f"{item.title}: {result.message}")
        return "; ".join(errors) if errors else None

    return callback


def show_matrix(engine, payload: dict, theme: str, parent=None, log: Callable[[str], None] | None = None) -> MatrixDialog:
    """Open the selection window for an executor payload (non-modal). The caller must keep the reference."""
    items = items_from_payload(payload)
    kind = payload.get("kind") or ("applications" if payload.get("mode") == "app_choices" else "results")
    title = f"{len(items):,} {kind}" + (f" — {payload['query']}" if payload.get("query") else "")
    dlg = MatrixDialog(items, title, theme, make_open_cb(engine, str(payload.get("query", "")), log, parent), parent,
                       note=str(payload.get("note") or ""))
    dlg.setAttribute(Qt.WA_DeleteOnClose, True)
    dlg.show()
    dlg.raise_()
    dlg.activateWindow()
    return dlg


def pick_choice(question: str, choices: list[str], theme: str, parent=None) -> str | None:
    """Modal single-choice picker (projects, apps or options offered by the AI)."""
    chosen: list[str] = []
    items = [MatrixItem("choice", str(c)[:80], subtitle="") for c in choices]

    def cb(sel, _reveal):
        chosen.append(sel[0].title)
        return None

    dlg = MatrixDialog(items, question[:80] or "Choose", theme, cb, parent, note=question if len(question) > 80 else "")
    return chosen[0] if dlg.exec() == QDialog.Accepted and chosen else None
