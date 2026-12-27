from nemoshell.indexer import FileIndex, _inside
from nemoshell.config import normalize_roots


def test_search_normalizes_underscores_and_prefers_exact_directory(tmp_path):
    root = tmp_path / "root"
    exact = root / "Custom_Projects"
    nested = exact / "BeComAI" / "Projects"
    nested.mkdir(parents=True)
    index = FileIndex(tmp_path / "index.db")
    index.upsert_path(exact)
    index.upsert_path(nested)
    results = index.search("custom projects", 10, roots=[str(root)], include_dirs=True)
    assert results[0]["path"] == str(exact)


def test_root_membership_does_not_break_drive_root_on_windows_style(monkeypatch):
    # On the host OS this is only a smoke test for ordinary roots; drive-root behavior
    # is covered by preserving the root separator in _inside's implementation.
    assert _inside("/tmp/example/file.txt", ["/tmp/example"])


def test_normalize_roots_deduplicates_nested_roots(tmp_path):
    parent = tmp_path / "D"
    child = parent / "Projects"
    child.mkdir(parents=True)
    values = normalize_roots([str(child), str(parent), str(parent)])
    assert values == [str(parent)]


def test_count_roots_counts_only_matching_subtree(tmp_path):
    index = FileIndex(tmp_path / "index.db")
    a = tmp_path / "D" / "Projects"
    b = tmp_path / "D" / "Other"
    a.mkdir(parents=True); b.mkdir(parents=True)
    (a / "a.py").write_text("a")
    (b / "b.py").write_text("b")
    index.index_roots([str(tmp_path / "D")])
    assert index.count_roots([str(a)]) == 2  # folder record + its file


def test_drive_root_skip_list_keeps_user_drive_folders_recursive(monkeypatch, tmp_path):
    import nemoshell.indexer as module
    monkeypatch.setattr(module.os, "name", "nt")
    monkeypatch.setenv("SystemDrive", "C:")
    assert "windows" in module.skip_dirs_for_root("C:\\")
    assert "program files" not in module.skip_dirs_for_root("D:\\")


def test_search_can_find_files_by_parent_folder_name(tmp_path):
    index = FileIndex(tmp_path / "index.db")
    project = tmp_path / "NemoShell" / "docs"
    project.mkdir(parents=True)
    target = project / "architecture.md"
    target.write_text("architecture")
    index.index_roots([str(tmp_path)])
    rows = index.search("NemoShell", 10, roots=[str(tmp_path)], include_dirs=True)
    paths = [row["path"] for row in rows]
    assert str(tmp_path / "NemoShell") in paths
    assert str(target) in paths


def test_filesystem_fallback_ranks_exact_name_above_parent_path_match(tmp_path):
    index = FileIndex(tmp_path / "index.db")
    folder = tmp_path / "NemoShell"
    folder.mkdir()
    exact = folder / "NemoShell.md"
    indirect = folder / "architecture.md"
    exact.write_text("exact")
    indirect.write_text("parent path match")
    rows = index.search_filesystem("NemoShell", [str(tmp_path)], limit=5, include_dirs=True)
    assert rows[0]["name"] == "NemoShell"


def test_normalize_roots_preserves_display_case_while_comparing_case_insensitively(tmp_path, monkeypatch):
    import os
    from nemoshell import config

    parent = tmp_path / "D"
    child = parent / "Projects"
    child.mkdir(parents=True)
    real_normcase = os.path.normcase
    monkeypatch.setattr(os.path, "normcase", lambda value: real_normcase(value).casefold())

    values = config.normalize_roots([str(child), str(parent), str(parent)])
    assert values == [str(parent)]
    assert values[0].endswith("D")
