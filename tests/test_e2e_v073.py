"""End to end (GUI + engine + executor) with a mocked AI provider and a Python stand-in for PowerShell."""
import sys
import time

import pytest

pytest.importorskip("PySide6")
from PySide6.QtCore import Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QMessageBox

from nemoshell.app import AppController, parse_args
from nemoshell.config import AppConfig
from nemoshell.pwsh import PowerShellRunner
from tests.test_ai_first_v073 import FakeProvider


@pytest.fixture(scope="module")
def qapp():
    app = QApplication.instance() or QApplication([])
    app.setQuitOnLastWindowClosed(False)
    return app


@pytest.fixture()
def ctl(qapp, tmp_path, monkeypatch):
    c = AppController(qapp, AppConfig.load())
    c.engine.cache.path = tmp_path / "cache.json"
    c.engine.cache.entries = {}
    c.engine.executor.ps_runner = PowerShellRunner(argv_factory=lambda s: [sys.executable, s], wrap=False)
    real = c.engine.check
    monkeypatch.setattr(c.engine, "check", lambda a, p=None: ("auto", "") if a.get("type") == "run_powershell" else real(a, p))
    asked = []
    monkeypatch.setattr(QMessageBox, "question", lambda *a, **k: asked.append(a[2]) or QMessageBox.Yes)   # temp dirs are outside the approved roots
    c.asked = asked
    yield c
    for w in qapp.topLevelWidgets():
        if w.objectName() == "matrix":
            w.close()
    c.hotkeys.stop()
    c.bar.shutdown()
    c.window._shutdown_workers()
    for _ in range(100):
        if not any(w.isRunning() for w in list(c.window._workers)):
            break
        QTest.qWait(50)


def wait(cond, ms=6000):
    for _ in range(ms // 25):
        QTest.qWait(25)
        if cond():
            return True
    return False


def matrix_window(qapp):
    return next((w for w in qapp.topLevelWidgets() if w.objectName() == "matrix" and w.isVisible()), None)


def files_plan(tmp_path, n, open_single=False):
    for i in range(n):
        (tmp_path / f"proj{i}.py").write_bytes(b"x = 1\n")   # bytes: write_text would store CRLF (7 bytes) on Windows
    cmd = f"import os\nfor f in sorted(os.listdir(r'{tmp_path}')):\n    if f.endswith('.py'): print(os.path.join(r'{tmp_path}', f))"
    return FakeProvider({"summary": "Python files", "actions": [{"type": "run_powershell", "command": cmd,
                                                                 "output_type": "files", "description": "find python files",
                                                                 "open_single": open_single}]})


def test_file_search_goes_to_ai_then_matrix_then_opens_exact_file(ctl, qapp, tmp_path, monkeypatch):
    from nemoshell import windows
    opened = []
    monkeypatch.setattr(windows, "open_path", lambda p: opened.append(p))
    provider = files_plan(tmp_path, 40)
    ctl.engine.agent.provider = provider
    w = ctl.window
    w.input.setText("find all python files in my project")
    w.submit()
    assert wait(lambda: matrix_window(qapp) is not None)
    dlg = matrix_window(qapp)
    assert provider.calls == 1 and len(dlg.items) == 40 and "40" in dlg.windowTitle()
    assert dlg.items[0].size == 6 == (tmp_path / "proj0.py").stat().st_size and dlg.items[0].modified                      # facts read from the filesystem
    assert opened == []                                                            # nothing opened automatically
    dlg.view.setFocus()
    QTest.keyClick(dlg.view, Qt.Key_Down)                                           # Down
    target = dlg.selected_items()[0].path
    QTest.keyClick(dlg.view, Qt.Key_Return)                                           # Return
    assert wait(lambda: opened == [target])
    assert ctl.asked and "outside your approved folders" in ctl.asked[0]       # policy still applied to the opened card
    assert w.send.isEnabled() and w.latency.text().startswith("AI")


def test_single_exact_result_opens_directly(ctl, qapp, tmp_path, monkeypatch):
    from nemoshell import windows
    opened = []
    monkeypatch.setattr(windows, "open_path", lambda p: opened.append(p))
    ctl.engine.agent.provider = files_plan(tmp_path, 1, open_single=True)
    ctl.window.input.setText("open proj0")
    ctl.window.submit()
    assert wait(lambda: opened == [str(tmp_path / "proj0.py")])
    assert matrix_window(qapp) is None


def test_second_identical_request_uses_cache_but_runs_fresh(ctl, qapp, tmp_path):
    out = tmp_path / "counter.txt"
    code = f"import time\nopen(r'{out}', 'a').write('x')\nprint('tick')"
    provider = FakeProvider({"summary": "", "actions": [{"type": "run_powershell", "command": code, "output_type": "text",
                                                         "description": "tick"}]})
    ctl.engine.agent.provider = provider
    w = ctl.window
    for _ in range(2):
        w.input.setText("tick please")
        w.submit()
        assert wait(lambda: w.send.isEnabled() and w.chat_log.toPlainText().count("tick") >= 1)
        QTest.qWait(300)
    assert wait(lambda: out.exists() and len(out.read_text()) == 2)              # command executed twice (fresh results)
    assert provider.calls == 1                                                     # AI consulted once
    assert w.latency.text().startswith("cache")


def test_command_bar_shows_real_output_and_errors(ctl, qapp, tmp_path):
    ctl.engine.agent.provider = FakeProvider({"summary": "", "actions": [{
        "type": "run_powershell", "output_type": "text", "description": "fail",
        "command": "import sys\nprint('partial line')\nsys.stderr.write('boom')\nsys.exit(3)"}]})
    bar = ctl.bar
    bar.show_bar()
    bar.input.setText("run the failing thing")
    bar._submit()
    assert wait(lambda: "boom" in bar.detail.toPlainText())
    assert "partial line" in bar.detail.toPlainText()
    bar.hide_bar()


def test_gui_stays_responsive_during_a_long_command(ctl, qapp, tmp_path):
    ctl.engine.agent.provider = FakeProvider({"summary": "", "actions": [{
        "type": "run_powershell", "command": "import time\ntime.sleep(3)\nprint('late')", "output_type": "text"}]})
    w = ctl.window
    w.input.setText("sleep a bit")
    w.submit()
    ticks = []
    start = time.perf_counter()
    while time.perf_counter() - start < 1.0:
        QTest.qWait(20)                       # the event loop keeps turning while the command runs
        ticks.append(1)
    assert len(ticks) > 20 and not w.send.isEnabled()
    assert wait(lambda: "late" in w.chat_log.toPlainText(), 8000)


def test_quit_flag_is_parsed():
    assert parse_args(["--quit"]).quit is True
    assert parse_args([]).quit is False
