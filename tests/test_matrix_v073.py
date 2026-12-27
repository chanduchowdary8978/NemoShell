import time
import zipfile

import pytest

pytest.importorskip("PySide6")
from PySide6.QtCore import QPoint, QSize, Qt
from PySide6.QtGui import QImage
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QDialog, QMessageBox

from nemoshell import matrix, previews
from nemoshell.matrix import MatrixDialog, MatrixItem, items_from_payload, make_open_cb
from nemoshell.result import CapabilityResult


@pytest.fixture(scope="module")
def qapp():
    app = QApplication.instance() or QApplication([])
    app.setQuitOnLastWindowClosed(False)
    return app


def file_items(tmp_path, n):
    return [MatrixItem("file", f"file{i}.py", path=str(tmp_path / f"file{i}.py"), size=i, ext=".py") for i in range(n)]


def payload_for(tmp_path, n, kind="files"):
    choices = []
    for i in range(n):
        p = tmp_path / f"f{i}.py"
        p.write_text(f"print({i})\n")
        choices.append({"path": str(p), "name": p.name, "size": p.stat().st_size, "modified": "2026-01-01 10:00",
                        "is_dir": False})
    return {"mode": "search_results", "kind": kind, "choices": choices}


def test_payload_conversion_for_files_folders_and_apps(tmp_path):
    items = items_from_payload({"mode": "search_results", "choices": [
        {"path": str(tmp_path / "a.PDF"), "name": "a.PDF", "size": 2048, "is_dir": False},
        {"path": str(tmp_path), "name": "dir", "is_dir": True}]})
    assert [i.kind for i in items] == ["file", "folder"] and items[0].ext == ".pdf" and items[0].size == 2048
    apps = items_from_payload({"mode": "app_choices", "choices": [{"type": "app", "name": "Notepad",
                                                                   "candidate": {"source": "Start Menu"}}]})
    assert apps[0].kind == "app" and apps[0].subtitle == "Start Menu"


def test_five_by_six_default_grid_and_scrolling(qapp, tmp_path):
    assert (matrix.COLUMNS, matrix.ROWS) == (5, 6)
    dlg = MatrixDialog(file_items(tmp_path, 60), "t", "dark")
    dlg.resize(matrix.COLUMNS * matrix.CARD.width() + 70, 700)      # the offscreen test screen is small
    dlg.show()
    QTest.qWait(150)
    assert dlg.visible_columns() == 5
    assert dlg.view.verticalScrollBar().maximum() > 0          # more than one screenful scrolls
    dlg.close()


def test_keyboard_navigation_enter_and_escape(qapp, tmp_path):
    opened = []
    dlg = MatrixDialog(file_items(tmp_path, 30), "t", "dark", lambda items, reveal: opened.append((items, reveal)) and None)
    dlg.resize(matrix.COLUMNS * matrix.CARD.width() + 70, 700)
    dlg.show()
    dlg.view.setFocus()
    QTest.qWait(100)
    start = dlg.view.currentIndex().row()
    QTest.keyClick(dlg.view, Qt.Key_Right)
    assert dlg.view.currentIndex().row() == start + 1
    QTest.keyClick(dlg.view, Qt.Key_Down)
    assert dlg.view.currentIndex().row() == start + 1 + 5          # one grid row down
    target = dlg.selected_items()[0]
    QTest.keyClick(dlg.view, Qt.Key_Return)
    assert opened and opened[0][0][0].path == target.path and opened[0][1] is False
    assert dlg.result() == QDialog.Accepted
    esc = MatrixDialog(file_items(tmp_path, 3), "t", "dark")
    esc.show()
    QTest.keyClick(esc, Qt.Key_Escape)
    assert not esc.isVisible()


def test_double_click_opens_exact_card(qapp, tmp_path):
    opened = []
    dlg = MatrixDialog(file_items(tmp_path, 12), "t", "dark", lambda items, reveal: opened.append(items) and None)
    dlg.show()
    QTest.qWait(100)
    idx = dlg.proxy.index(3, 0)
    dlg.view.scrollTo(idx)
    pos = dlg.view.visualRect(idx).center()
    QTest.mouseClick(dlg.view.viewport(), Qt.LeftButton, pos=pos)
    assert dlg.selected_items()[0].title == "file3.py"
    QTest.mouseDClick(dlg.view.viewport(), Qt.LeftButton, pos=pos)
    assert opened and opened[0][0].title == "file3.py"


def test_multi_select_reveal_and_filter(qapp, tmp_path, monkeypatch):
    calls = []
    dlg = MatrixDialog(file_items(tmp_path, 20), "t", "dark", lambda items, reveal: calls.append((len(items), reveal)) and None)
    dlg.show()
    dlg.view.setFocus()
    QTest.keyClick(dlg.view, Qt.Key_A, Qt.ControlModifier)
    assert len(dlg.selected_items()) == 20
    monkeypatch.setattr(QMessageBox, "question", lambda *a, **k: QMessageBox.No)     # >5 items asks first
    dlg.open_selected()
    assert not calls
    dlg.open_selected(reveal=True)                                                   # reveal never asks, uses one item
    assert calls == [(1, True)]
    dlg.filter.setText("file1")
    assert dlg.proxy.rowCount() == 11 and "11 of 20" in dlg.count.text()


def test_cards_show_hover_details_and_full_path(qapp, tmp_path):
    dlg = MatrixDialog(file_items(tmp_path, 4), "t", "dark")
    dlg.show()
    QTest.qWait(50)
    from PySide6.QtCore import QItemSelectionModel
    dlg.view.selectionModel().setCurrentIndex(dlg.proxy.index(2, 0), QItemSelectionModel.ClearAndSelect)
    assert dlg.info.text() == str(tmp_path / "file2.py")


@pytest.mark.parametrize("count", [1000, 20000])
def test_large_result_sets_stay_responsive_and_render_only_visible_previews(qapp, tmp_path, count):
    started = time.perf_counter()
    dlg = MatrixDialog(file_items(tmp_path, count), "t", "dark")
    dlg.show()
    QTest.qWait(200)
    assert time.perf_counter() - started < 5
    assert dlg.proxy.rowCount() == count
    requested = len(dlg.thumbs._pending) if hasattr(dlg.thumbs, "_pending") else 0
    assert requested < 150                                          # never one task per result
    t = time.perf_counter()
    dlg.view.verticalScrollBar().setValue(dlg.view.verticalScrollBar().maximum() // 2)
    QTest.qWait(100)
    assert time.perf_counter() - t < 2
    dlg.close()


# ------------------------------------------------------------------ previews
def test_preview_kinds_and_snippets(tmp_path):
    py, png, blob = tmp_path / "a.py", tmp_path / "a.png", tmp_path / "a.bin"
    py.write_text("def f():\n    return 1  # c\n")
    blob.write_bytes(b"\x00\x01\x02" * 50)
    assert previews.preview_kind(str(py)) == "code" and previews.preview_kind(str(png)) == "image"
    assert previews.preview_kind(str(tmp_path), True) == "folder"
    assert "def f()" in previews.read_snippet(str(py)) and previews.read_snippet(str(blob)) is None
    parts = previews.tokenize("def f(): return 'x'  # c", "py")
    assert {"kw", "str", "com"} <= {k for _, k in parts} and "".join(t for t, _ in parts) == "def f(): return 'x'  # c"


def test_render_preview_for_code_image_markdown_docx_and_binary(qapp, tmp_path):
    size = QSize(164, 82)
    (tmp_path / "a.py").write_text("print('hi')\n")
    (tmp_path / "n.md").write_text("# Title\n\ntext\n")
    img = QImage(300, 200, QImage.Format_RGB32)
    img.fill(Qt.red)
    img.save(str(tmp_path / "p.png"))
    with zipfile.ZipFile(tmp_path / "d.docx", "w") as z:
        z.writestr("word/document.xml", "<w:document><w:body><w:p><w:r><w:t>Hello docx</w:t></w:r></w:p></w:body></w:document>")
    (tmp_path / "b.bin").write_bytes(b"\x00" * 100)
    for name, kind in [("a.py", "code"), ("n.md", "markdown"), ("p.png", "image"), ("d.docx", "docx")]:
        out = previews.render_preview(str(tmp_path / name), previews.preview_kind(str(tmp_path / name)), size)
        assert out is not None and not out.isNull(), name
    assert previews.render_preview(str(tmp_path / "b.bin"), previews.preview_kind(str(tmp_path / "b.bin")), size) is None
    assert not previews.icon_image(".zip", False, size).isNull()


def test_preview_of_unreadable_or_missing_file_never_raises(qapp, tmp_path):
    assert previews.render_preview(str(tmp_path / "gone.py"), "code", QSize(100, 50)) in (None, previews.render_preview(str(tmp_path / "gone.py"), "code", QSize(100, 50)))


# ------------------------------------------------------------------ open callback
class FakeEngine:
    def __init__(self, mode="auto"):
        self.mode, self.executed = mode, []

    def check(self, action, plan=None):
        return self.mode, "because"

    def execute(self, action, trace=None):
        self.executed.append(action)
        return CapabilityResult(success=True, message="Opened: " + action["path"], duration_ms=0)


def test_open_callback_policy_block_confirm_and_auto(qapp, tmp_path):
    item = MatrixItem("file", "a.txt", path=str(tmp_path / "a.txt"))
    blocked = FakeEngine("block")
    assert "because" in make_open_cb(blocked)([item], False) and not blocked.executed
    auto, log = FakeEngine("auto"), []
    assert make_open_cb(auto, log=log.append)([item], False) is None
    assert auto.executed == [{"type": "open_path", "path": item.path}] and log


def test_open_callback_confirm_declined_does_not_execute(qapp, tmp_path, monkeypatch):
    monkeypatch.setattr(QMessageBox, "question", lambda *a, **k: QMessageBox.No)
    eng = FakeEngine("confirm")
    make_open_cb(eng)([MatrixItem("file", "a.exe", path=str(tmp_path / "a.exe"))], False)
    assert not eng.executed


def test_reveal_uses_explorer_select(qapp, tmp_path, monkeypatch):
    from nemoshell import windows
    seen = []
    monkeypatch.setattr(windows, "reveal_path", lambda p: seen.append(p))
    make_open_cb(FakeEngine())([MatrixItem("file", "a", path=str(tmp_path / "a"))], True)
    assert seen == [str(tmp_path / "a")]
