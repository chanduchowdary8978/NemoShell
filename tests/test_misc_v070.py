import json
import shutil
from pathlib import Path

from nemoshell import applications
from nemoshell.commands import CommandStore, validate_command

ROOT = Path(__file__).resolve().parents[1]


def test_example_commands_file_is_valid(tmp_path):
    shutil.copy(ROOT / "commands.example.json", tmp_path / "commands.json")
    store = CommandStore(tmp_path / "commands.json")
    store.load()
    assert store.load_error is None
    assert set(store.commands) == {"gpu", "rag", "dev", "yt"}
    for cmd in store.commands.values():
        others = {k: v for k, v in store.commands.items() if k != cmd.name}
        assert validate_command(cmd, others, None) == [], cmd.name


def test_user_alias_roundtrip_and_stale_cache_is_dropped(tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "c"))
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "d"))
    applications.save_app_aliases({"myed": "notepad"})
    assert applications.load_app_aliases() == {"myed": "notepad"}
    gone = tmp_path / "gone.exe"
    applications.remember_resolution("ghost", {"kind": "path", "target": str(gone), "name": "ghost"})
    assert applications.cached_resolution("ghost") is None  # verified before use; missing target is ignored
