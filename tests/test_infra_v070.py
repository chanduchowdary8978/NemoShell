import json
import queue
from pathlib import Path
import sqlite3
import subprocess
import sys
import time

import pytest

from nemoshell import sysinfo
from nemoshell.config import AppConfig
from nemoshell.hotkey import HotkeyManager, parse_hotkey
from nemoshell.indexer import FileIndex
from nemoshell.metrics import Metrics, RequestTrace, redact


# ---------------------------------------------------------------- hotkeys
def test_parse_hotkey():
    mods, vk = parse_hotkey("Ctrl+Alt+Space")
    assert mods and vk == 0x20
    assert parse_hotkey("ctrl + shift + f5")[1] == 0x74
    for bad in ["Space", "Shift+A", "Ctrl+Nope", "Foo+A"]:
        with pytest.raises(ValueError):
            parse_hotkey(bad)


class FakeWin32:
    def __init__(self, taken=()):
        self.taken, self.registered, self.q = set(taken), [], queue.Queue()
        self._err = 0
    def register(self, hid, mods, vk):
        if (mods, vk) in self.taken:
            self._err = 1409
            return False
        self.registered.append(hid)
        return True
    def unregister(self, hid):
        self.registered.remove(hid)
    def last_error(self):
        return self._err
    def thread_id(self):
        return 1
    def get_message(self):
        return self.q.get()
    def post_quit(self, tid):
        self.q.put(None)


def test_hotkey_manager_fires_and_reports_conflicts():
    api = FakeWin32(taken={parse_hotkey("Ctrl+Alt+R")})
    fired = []
    mgr = HotkeyManager(fired.append, api=api)
    res = mgr.start({1: "Ctrl+Alt+Space", 2: "Ctrl+Alt+R", 3: "nonsense"})
    assert res[1] == "ok"
    assert "already used" in res[2]
    assert res[3] != "ok"
    api.q.put((0x0312, 1))
    for _ in range(50):
        if fired:
            break
        time.sleep(0.02)
    assert fired == [1]
    mgr.stop()
    assert api.registered == []


def test_hotkey_unavailable_off_windows():
    if sys.platform == "win32":
        pytest.skip("Windows")
    assert "only available on Windows" in HotkeyManager(lambda h: None).start({1: "Ctrl+Alt+Space"})[1]


# ---------------------------------------------------------------- metrics and logging
def test_redact_masks_keys():
    fake = "sk-" + "abcdefghijklmnopqrstuvwxyz123456"
    assert fake not in redact(f"key {fake} here")


def test_metrics_counts_llm_and_local(tmp_path):
    m = Metrics(tmp_path / "h.jsonl")
    a = RequestTrace("cpu"); a.route = "local"; m.record(a)
    b = RequestTrace("weird"); b.route = "llm"; b.add_llm(120); m.record(b)
    s = m.summary()
    assert s["requests"] == 2 and s["local_requests"] == 1 and s["llm_requests"] == 1
    assert m.inputs() == ["cpu", "weird"] or set(m.inputs()) == {"cpu", "weird"}


# ---------------------------------------------------------------- config hardening
def test_config_survives_corrupt_and_unknown_keys():
    from nemoshell import config as config_module
    cfg_dir = Path(config_module.user_config_dir("NemoShell"))
    cfg_dir.mkdir(parents=True)
    f = cfg_dir / "settings.json"
    f.write_text(json.dumps({"theme": "light", "provider": {"model": "m", "bogus_future_key": 1}, "unknown": 2}))
    cfg = AppConfig.load()
    assert cfg.theme == "light" and cfg.provider.model == "m"
    f.write_text("{not json")
    cfg = AppConfig.load()
    assert cfg.theme == "dark"
    assert any(p.name.startswith("settings.json") and p.suffix == ".bak" for p in cfg_dir.iterdir())


def test_config_defaults_are_conservative():
    cfg = AppConfig()
    assert not cfg.background_mode and not cfg.show_tray_icon and not cfg.voice_enabled and not cfg.voice_auto_listen


# ---------------------------------------------------------------- index migration / fuzzy
def test_v1_database_is_migrated_in_place(tmp_path):
    db = tmp_path / "old.db"
    c = sqlite3.connect(db)
    c.execute("CREATE TABLE files(path TEXT PRIMARY KEY, name TEXT, ext TEXT, size INTEGER, mtime REAL, is_dir INTEGER, indexed_at REAL)")
    c.execute("INSERT INTO files VALUES('/x/keep.txt','keep.txt','.txt',3,1.0,0,1.0)")
    c.commit(); c.close()
    idx = FileIndex(db)
    assert idx.count() == 1  # data preserved
    with idx.connect() as conn:
        names = {r[1] for r in conn.execute("PRAGMA index_list(files)")}
    assert {"idx_files_size", "idx_files_mtime"} <= names


def test_fuzzy_search_tolerates_typos(tmp_path):
    (tmp_path / "Concurrency.pdf").write_text("x")
    idx = FileIndex(tmp_path.parent / (tmp_path.name + "-f.db"))
    idx.index_roots([str(tmp_path)])
    assert idx.has_name("Concurrency.pdf", [str(tmp_path)])
    assert any("Concurrency" in r["name"] for r in idx.search_fuzzy("Concurency", [str(tmp_path)]))


# ---------------------------------------------------------------- system info
def test_collect_returns_partial_results():
    r = sysinfo.collect(["cpu", "ram", "gpu"])
    assert r.success and r.message  # GPU may only be a warning (no GPU here)


def test_protected_names_are_refused(monkeypatch):
    monkeypatch.setattr(sysinfo, "find_processes", lambda **k: [{"pid": 99999, "name": "lsass.exe", "self": False}])
    msg = sysinfo.terminate_processes(name="lsass")
    assert "Terminated 0" in msg and "lsass.exe" in msg


def test_terminate_refuses_self_and_kills_child():
    import os
    msg = sysinfo.terminate_processes(pid=os.getpid())
    assert "Not touched" in msg and "Terminated 0" in msg
    child = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"])
    try:
        msg = sysinfo.terminate_processes(pid=child.pid)
        assert str(child.pid) in msg
        child.wait(5)
    finally:
        if child.poll() is None:
            child.kill()
    with pytest.raises(ProcessLookupError):
        sysinfo.terminate_processes(pid=child.pid)


def test_powershell_template_validation():
    assert sysinfo.build_powershell_template("registry_query", {"path": "HKLM:\\SOFTWARE\\Microsoft"})
    with pytest.raises(ValueError):
        sysinfo.build_powershell_template("registry_query", {"path": "HKLM:\\x; Remove-Item C:\\"})
    with pytest.raises(ValueError):
        sysinfo.build_powershell_template("event_errors", {"log": "Security"})
