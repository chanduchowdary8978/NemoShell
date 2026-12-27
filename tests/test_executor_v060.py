import json
from pathlib import Path

from nemoshell import windows
from nemoshell.executor import ActionExecutor, CHOICE_PREFIX
from nemoshell.indexer import FileIndex


def test_exact_relative_path_is_opened_and_normalizes_slashes(tmp_path, monkeypatch):
    root = tmp_path / "Custom_Projects"
    target = root / "CPP" / "Theory" / "Concurrency.pdf"
    target.parent.mkdir(parents=True)
    target.write_text("pdf placeholder")
    index = FileIndex(tmp_path / "cache.db")
    opened = []
    monkeypatch.setattr(windows, "open_path", lambda value: opened.append(value))
    executor = ActionExecutor(index, [str(root)], 6, 5)
    result = executor.execute({"type": "open_relative_path", "path": "Custom_Projects/CPP/Theory/Concurrency.pdf"})
    assert opened == [str(target.resolve())]
    assert "Opened exact path" in result


def test_multiple_file_matches_return_structured_choices(tmp_path):
    root = tmp_path / "root"
    one = root / "A" / "resume.pdf"
    two = root / "B" / "resume.pdf"
    one.parent.mkdir(parents=True); two.parent.mkdir(parents=True)
    one.write_text("one"); two.write_text("two")
    index = FileIndex(tmp_path / "cache.db")
    index.upsert_path(one); index.upsert_path(two)
    executor = ActionExecutor(index, [str(root)], 6, 5)
    result = executor.execute({"type": "open_matching_file", "query": "resume", "kind": "file"})
    assert result.startswith(CHOICE_PREFIX)
    data = json.loads(result[len(CHOICE_PREFIX):])
    assert data["mode"] == "open_target"
    assert {x["path"] for x in data["choices"]} == {str(one), str(two)}


def test_search_files_returns_numbered_selectable_results(tmp_path):
    root = tmp_path / "root"
    target = root / "project-alpha.py"
    root.mkdir(); target.write_text("pass")
    index = FileIndex(tmp_path / "cache.db")
    index.upsert_path(target)
    executor = ActionExecutor(index, [str(root)], 6, 5)
    result = executor.execute({"type": "search_files", "query": "project alpha", "limit": 5})
    assert result.startswith(CHOICE_PREFIX)
    data = json.loads(result[len(CHOICE_PREFIX):])
    assert data["mode"] == "search_results"
    assert data["choices"][0]["path"] == str(target)


def test_ambiguous_game_launch_returns_selectable_installed_apps(tmp_path, monkeypatch):
    from nemoshell.applications import AmbiguousApplicationError
    import nemoshell.executor as module

    def ambiguous(_name, _candidate=None):
        raise AmbiguousApplicationError("GTA V", [
            {"name": "GTA V Legacy", "kind": "uri", "target": "steam://rungameid/1", "source": "Steam"},
            {"name": "GTA V Enhanced", "kind": "uri", "target": "steam://rungameid/2", "source": "Steam"},
        ])

    monkeypatch.setattr(module, "launch_application", ambiguous)
    result = ActionExecutor(FileIndex(tmp_path / "cache.db"), [], 6, 5).execute({"type": "open_app", "app": "GTA V"})
    data = json.loads(result[len(CHOICE_PREFIX):])
    assert data["mode"] == "app_choices"
    assert len(data["choices"]) == 2


def test_model_supplied_app_candidate_is_ignored(tmp_path, monkeypatch):
    import nemoshell.executor as module
    index = FileIndex(tmp_path / "index.db")
    executor = ActionExecutor(index, [str(tmp_path)], 6, 5)
    seen = {}
    def fake_launch(name):
        seen["name"] = name
        return "Launched through local resolver"
    monkeypatch.setattr(module, "launch_application", fake_launch)
    result = executor.execute({"type": "open_app", "app": "GTA V",
                               "candidate": {"kind": "exe", "target": "C:/untrusted.exe"}})
    assert result == "Launched through local resolver"
    assert seen["name"] == "GTA V"


def test_internal_selected_app_candidate_uses_local_resolver(tmp_path, monkeypatch):
    import nemoshell.executor as module
    index = FileIndex(tmp_path / "index.db")
    executor = ActionExecutor(index, [str(tmp_path)], 6, 5)
    seen = {}
    def fake_launch(candidate):
        seen["candidate"] = candidate
        return "Launched selected local candidate"
    monkeypatch.setattr(module, "launch_candidate", fake_launch)
    local = {"kind": "shortcut", "target": "C:/ProgramData/Menu/Game.lnk", "name": "Game"}
    assert executor.execute({"type": "open_app_candidate", "candidate": local}) == "Launched selected local candidate"
    assert seen["candidate"] is local
