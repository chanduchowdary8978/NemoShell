from pathlib import Path
from nemoshell.indexer import FileIndex


def test_latest_python_files_are_sorted_and_scoped(tmp_path):
    root = tmp_path / "projects"
    other = tmp_path / "other"
    root.mkdir(); other.mkdir()
    older = root / "older.py"; newer = root / "newer.py"; outside = other / "outside.py"
    for p in (older, newer, outside): p.write_text("pass")
    import os, time
    os.utime(older, (100, 100)); os.utime(newer, (200, 200)); os.utime(outside, (300, 300))
    index = FileIndex(tmp_path / "cache.db")
    index.index_roots([str(root), str(other)])
    results = index.latest(".py", roots=[str(root)])
    assert [Path(x["path"]).name for x in results] == ["newer.py", "older.py"]


def test_search_ranks_filename_matches_first(tmp_path):
    root = tmp_path / "root"; root.mkdir()
    project = root / "NemoShell.py"; incidental = root / "notes.txt"
    project.write_text("pass"); incidental.write_text("notes")
    index = FileIndex(tmp_path / "cache.db")
    index.index_roots([str(root)])
    results = index.search("NemoShell")
    assert Path(results[0]["path"]).name == "NemoShell.py"


def test_virtual_environment_directories_are_included_for_recursive_roots(tmp_path):
    root = tmp_path / "root"; venv = root / ".venv"; venv.mkdir(parents=True)
    (venv / "hidden.py").write_text("pass")
    (root / "visible.py").write_text("pass")
    index = FileIndex(tmp_path / "cache.db")
    index.index_roots([str(root)])
    paths = [x["path"] for x in index.latest(".py", roots=[str(root)])]
    assert any(p.endswith("visible.py") for p in paths)
    assert any(".venv" in p for p in paths)


def test_search_applies_root_filter_before_limit(tmp_path):
    approved = tmp_path / "approved"
    outside = tmp_path / "outside"
    approved.mkdir(); outside.mkdir()
    index = FileIndex(tmp_path / "scope.db")
    for i in range(1605):
        (outside / f"NemoShell_outside_{i:04}.py").write_text("pass")
    wanted = approved / "NemoShell_project.py"
    wanted.write_text("pass")
    index.index_roots([str(approved), str(outside)])
    results = index.search("NemoShell", limit=20, roots=[str(approved)])
    assert [Path(x["path"]).name for x in results] == [wanted.name]


def test_latest_filters_roots_before_result_limit(tmp_path):
    approved = tmp_path / "approved"
    outside = tmp_path / "outside"
    approved.mkdir(); outside.mkdir()
    import os
    index = FileIndex(tmp_path / "latest_scope.db")
    wanted = approved / "wanted.py"
    wanted.write_text("pass")
    os.utime(wanted, (1, 1))
    for i in range(5010):
        p = outside / f"outside_{i:04}.py"
        p.write_text("pass")
        os.utime(p, (10000 + i, 10000 + i))
    index.index_roots([str(approved), str(outside)])
    results = index.latest(".py", limit=20, roots=[str(approved)])
    assert [Path(x["path"]).name for x in results] == [wanted.name]


def test_incremental_index_uses_persistent_sqlite(tmp_path):
    root = tmp_path / "workspace"
    root.mkdir()
    target = root / "persisted.py"
    target.write_text("print('hello')")
    db = tmp_path / "persistent.db"
    first = FileIndex(db)
    first.index_roots([str(root)])
    second = FileIndex(db)
    assert second.count() == 1
    assert Path(second.search("persisted", roots=[str(root)])[0]["path"]) == target
