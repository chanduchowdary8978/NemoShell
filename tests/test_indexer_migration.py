import sqlite3
from pathlib import Path
from nemoshell.indexer import FileIndex


def test_legacy_database_adds_normalized_name_column_and_populates_on_rescan(tmp_path):
    db = tmp_path / "legacy.db"
    with sqlite3.connect(db) as c:
        c.execute("CREATE TABLE files(path TEXT PRIMARY KEY, name TEXT NOT NULL, ext TEXT, parent TEXT, size INTEGER, mtime REAL, is_dir INTEGER DEFAULT 0, indexed_at REAL)")
        c.execute("INSERT INTO files(path,name,ext,parent,size,mtime,is_dir,indexed_at) VALUES(?,?,?,?,?,?,?,?)",
                  (str(tmp_path / "Custom_Projects"), "Custom_Projects", "", str(tmp_path), 0, 0.0, 1, 1.0))
    index = FileIndex(db)
    target = tmp_path / "Custom_Projects"
    target.mkdir(exist_ok=True)
    index.upsert_path(target)
    with index.connect() as c:
        row = c.execute("SELECT name_norm FROM files WHERE path=?", (str(target),)).fetchone()
    assert row["name_norm"] == "custom projects"


def test_count_roots_is_scoped(tmp_path):
    root = tmp_path / "root"
    inside = root / "inside.txt"
    outside = tmp_path / "elsewhere.txt"
    root.mkdir(); inside.write_text("i"); outside.write_text("o")
    index = FileIndex(tmp_path / "cache.db")
    index.upsert_path(inside); index.upsert_path(outside)
    assert index.count() == 2
    assert index.count_roots([str(root)]) == 1
