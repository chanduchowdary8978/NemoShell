import os
import time

from nemoshell import analytics
from nemoshell.indexer import FileIndex


def make_tree(tmp_path):
    (tmp_path / "a").mkdir()
    (tmp_path / "b").mkdir()
    (tmp_path / "a" / "big.bin").write_bytes(b"x" * 5000)
    (tmp_path / "a" / "small.txt").write_text("needle in a haystack")
    (tmp_path / "b" / "small.txt").write_text("other")
    (tmp_path / "b" / "mid.log").write_bytes(b"y" * 800)
    return tmp_path


def test_largest_and_smallest_from_index(tmp_path):
    root = make_tree(tmp_path)
    index = FileIndex(tmp_path.parent / (tmp_path.name + "-i.db"))
    index.index_roots([str(root)])
    rows = [r for r in analytics.query_index(index, "largest", [str(root)], 3) if not r["is_dir"]]
    assert rows[0]["name"] == "big.bin"
    small = [r for r in analytics.query_index(index, "smallest", [str(root)], 3, extensions=[".txt"]) if not r["is_dir"]]
    assert all(r["ext"].lstrip(".") == "txt" for r in small)


def test_scan_fallback_matches_index(tmp_path):
    root = make_tree(tmp_path)
    rows, _complete = analytics.scan_filesystem([str(root)], "largest", 2)
    assert rows[0]["name"] == "big.bin"


def test_duplicates_and_content_and_folders(tmp_path):
    root = make_tree(tmp_path)
    index = FileIndex(tmp_path.parent / (tmp_path.name + "-i.db"))
    index.index_roots([str(root)])
    dups = analytics.duplicate_names(index, [str(root)], 10)
    assert any("small.txt" in str(d) for d in dups)
    hits = analytics.search_content([str(root)], "needle")
    assert any("small.txt" in str(h) for h in hits[0])
    folders = analytics.folder_sizes(analytics.iter_index_sizes(index, str(root)), str(root), 5)
    assert folders and folders[0]["path"].endswith("a")


def test_like_wildcards_in_scope_are_escaped(tmp_path):
    weird = tmp_path / "100%_done"
    weird.mkdir()
    (weird / "f.txt").write_text("x")
    (tmp_path / "other").mkdir()
    (tmp_path / "other" / "g.txt").write_text("x")
    index = FileIndex(tmp_path.parent / (tmp_path.name + "-i.db"))
    index.index_roots([str(tmp_path)])
    rows = analytics.query_index(index, "largest", [str(weird)], 10)
    assert all("100%_done" in r["path"] for r in rows)
