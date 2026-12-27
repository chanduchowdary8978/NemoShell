import json

import pytest

pytest.importorskip("PySide6")
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from nemoshell.app import AppController, SingleInstance, parse_args
from nemoshell.config import AppConfig


@pytest.fixture(scope="module")
def qapp():
    app = QApplication.instance() or QApplication([])
    app.setQuitOnLastWindowClosed(False)
    return app


@pytest.fixture()
def ctl(qapp, tmp_path, monkeypatch):
    c = AppController(qapp, AppConfig.load())
    yield c
    c.hotkeys.stop()
    c.bar.shutdown()
    c.window._shutdown_workers()
    for _ in range(100):
        if not any(w.isRunning() for w in list(c.window._workers)):
            break
        QTest.qWait(50)


def wait(cond, ms=4000):
    for _ in range(ms // 25):
        QTest.qWait(25)
        if cond():
            return True
    return False


def test_assistant_runs_local_request_without_llm(ctl):
    w = ctl.window
    w.input.setText("cpu and ram")
    w.submit()
    assert wait(lambda: "RAM:" in w.chat_log.toPlainText())
    assert wait(lambda: w.latency.text().startswith("local"))
    assert w.send.isEnabled()
    assert ctl.engine.metrics.summary()["llm_requests"] == 0


def test_unknown_request_without_provider_gives_guidance_not_error(ctl):
    w = ctl.window
    w.input.setText("compose a sonnet about gravity")
    w.submit()
    assert wait(lambda: "did not recognise" in w.chat_log.toPlainText() or "no AI provider" in w.chat_log.toPlainText())


def test_every_page_renders(ctl):
    for name in ctl.window.PAGES:
        ctl.window.show_page(name)
        assert ctl.window.grab().width() > 0


def test_command_editor_saves_and_rejects(ctl):
    w = ctl.window
    w.show_page("Commands")
    w.cmd_name.setText("dev"); w.cmd_type.setCurrentText("app"); w.cmd_target.setText("vscode")
    w.save_command()
    assert "Saved" in w.cmd_msg.text() and "dev" in ctl.engine.commands.commands
    w.cmd_name.setText("ps"); w.cmd_type.setCurrentText("powershell"); w.cmd_target.setText("Get-Item {x}"); w.cmd_args.setText("x")
    w.save_command()
    assert w.cmd_msg.text().startswith("✗")


def test_app_control_commands(ctl):
    assert "running" in ctl.control("status")
    assert "Unknown" in ctl.control("bogus")
    # No working shortcut (Linux) and no tray: hiding must be refused so the user is never locked out.
    ctl.window.hotkey_ok = False
    assert "Not hidden" in ctl.control("hide")


def test_background_close_quits_when_no_way_back(ctl, qapp):
    w = ctl.window
    w.config.background_mode = True
    w.hotkey_ok = False
    w.show()
    quit_called = []
    w.exit_requested.connect(lambda: quit_called.append(1))
    w.close()
    assert quit_called


def test_background_close_hides_when_hotkey_works(ctl):
    w = ctl.window
    w.config.background_mode = True
    w.hotkey_ok = True
    w.show()
    w.close()
    assert not w.isVisible()


def test_command_bar_runs_local_command_and_navigates_history(ctl):
    bar = ctl.bar
    bar.show_bar()
    bar.input.setText("status")
    bar._submit()
    assert wait(lambda: "running" in bar.detail.toPlainText())
    bar._history_step(-1)
    assert bar.input.text() == "status"
    bar._history_step(+1)
    assert bar.input.text() == ""
    bar.hide_bar()


def test_command_bar_destructive_action_needs_confirmation(ctl):
    bar = ctl.bar
    bar.show_bar()
    bar.input.setText("kill process nemo-nonexistent-proc")
    bar._submit()
    assert wait(lambda: bar._confirm_action is not None)  # nothing is killed before Enter is pressed
    assert bar._confirm_action["operation"] == "terminate_process"
    bar.hide_bar()


def test_parse_args():
    a = parse_args(["--background", "--bar"])
    assert a.background and a.bar and not a.show


def test_single_instance_forwards_message(qapp):
    """The second launch is a separate process in real use, so the client runs on its own thread here."""
    import threading
    name = "NemoShell-test-instance"
    first = SingleInstance(name)
    got = []
    first.message.connect(got.append)
    assert first.listen()
    result = []
    client = SingleInstance(name)       # QObjects are created on the main thread; only the blocking call runs on the worker
    t = threading.Thread(target=lambda: result.append(client.send_to_existing("bar")))
    t.start()
    assert wait(lambda: got == ["bar"], 6000)
    t.join(5)
    assert result == [True]
    first.server.close()
    assert not client.send_to_existing("x")
    QTest.qWait(150)                    # let the server side finish its queued socket clean-up while `first` is still alive
    first.deleteLater()
    QTest.qWait(50)
