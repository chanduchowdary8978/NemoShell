from __future__ import annotations

import os
import sqlite3
import time
from pathlib import Path
from typing import Callable

# Keep this list limited to OS-managed/protected trees. User/project trees such as
# .git, .venv, node_modules, build and site-packages are indexed when the user adds
# their parent drive/folder; this makes a drive-level root genuinely recursive.
SKIP_DIRS = {
    "$recycle.bin", "system volume information", "$winreagent", "recovery", "config.msi",
}
SYSTEM_DRIVE_SKIP_DIRS = {"windows", "program files", "program files (x86)", "programdata", "perflogs"}


def skip_dirs_for_root(root: str | Path) -> set[str]:
    """Return protected directories to skip; user data drives remain fully recursive."""
    blocked = set(SKIP_DIRS)
    if os.name == "nt":
        import ntpath
        system_drive = os.environ.get("SystemDrive", "C:").rstrip("\\/") + "\\"
        root_path = str(root).replace("/", "\\")
        if ntpath.normcase(ntpath.normpath(root_path)) == ntpath.normcase(ntpath.normpath(system_drive)):
            blocked.update(SYSTEM_DRIVE_SKIP_DIRS)
    return blocked


def _normal(path: str | Path) -> str:
    return os.path.normcase(os.path.abspath(os.path.expanduser(str(path))))

def _normalize_name(value: str) -> str:
    import re
    return " ".join(re.findall(r"[a-z0-9]+", str(value or "").casefold()))


def _inside(path: str, roots: list[str]) -> bool:
    p = _normal(path)
    for root in roots:
        # Preserve drive roots such as D:\; stripping their final separator turns
        # them into D: (drive-relative), which breaks commonpath checks on Windows.
        r = _normal(root)
        try:
            if os.path.normcase(os.path.commonpath([p, r])) == os.path.normcase(r):
                return True
        except ValueError:
            continue
    return False


class FileIndex:
    """Persistent metadata index. Each operation owns its SQLite connection."""

    def __init__(self, db_path: Path):
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        with self.connect() as c:
            c.execute("PRAGMA journal_mode=WAL")
            c.execute("PRAGMA synchronous=NORMAL")
            c.execute("PRAGMA temp_store=MEMORY")
            c.execute("""CREATE TABLE IF NOT EXISTS files(
                path TEXT PRIMARY KEY, name TEXT NOT NULL, ext TEXT, parent TEXT,
                size INTEGER, mtime REAL, is_dir INTEGER DEFAULT 0, indexed_at REAL,
                name_norm TEXT)""")
            cols = {r[1] for r in c.execute("PRAGMA table_info(files)")}
            if "indexed_at" not in cols:
                c.execute("ALTER TABLE files ADD COLUMN indexed_at REAL")
            if "parent" not in cols:
                c.execute("ALTER TABLE files ADD COLUMN parent TEXT")
            if "name_norm" not in cols:
                c.execute("ALTER TABLE files ADD COLUMN name_norm TEXT")
            c.execute("CREATE INDEX IF NOT EXISTS idx_files_name ON files(name COLLATE NOCASE)")
            c.execute("CREATE INDEX IF NOT EXISTS idx_files_name_norm ON files(name_norm)")
            c.execute("CREATE INDEX IF NOT EXISTS idx_files_path_nocase ON files(path COLLATE NOCASE)")
            c.execute("CREATE INDEX IF NOT EXISTS idx_files_ext_mtime ON files(ext,mtime DESC)")
            c.execute("CREATE INDEX IF NOT EXISTS idx_files_parent ON files(parent)")
            self._migrate(c)

    # Schema history: 1 = 0.6.x layout (files table + name/path/ext/parent indexes),
    # 2 = 0.7.0 adds the size and mtime indexes used by file analytics.
    SCHEMA_VERSION = 2

    def _migrate(self, c: sqlite3.Connection) -> None:
        version = int(c.execute("PRAGMA user_version").fetchone()[0])
        if version < 2:
            c.execute("CREATE INDEX IF NOT EXISTS idx_files_size ON files(size)")
            c.execute("CREATE INDEX IF NOT EXISTS idx_files_mtime ON files(mtime)")
        if version < self.SCHEMA_VERSION:
            c.execute(f"PRAGMA user_version={self.SCHEMA_VERSION}")

    def connect(self):
        c = sqlite3.connect(self.db_path, timeout=30)
        c.row_factory = sqlite3.Row
        c.execute("PRAGMA busy_timeout=30000")
        return c

    def count(self) -> int:
        with self.connect() as c:
            return int(c.execute("SELECT COUNT(*) FROM files").fetchone()[0])

    def count_roots(self, roots: list[str]) -> int:
        """Count records inside configured roots without loading every path into RAM."""
        if not roots:
            return 0
        clauses, params = [], []
        for root in roots:
            normalized = os.path.abspath(os.path.expanduser(root))
            prefix = normalized if normalized.endswith(("\\", "/")) else normalized + os.sep
            clauses.append("(path=? COLLATE NOCASE OR path LIKE ? COLLATE NOCASE)")
            params.extend([normalized.rstrip("\\/") if not normalized.endswith(os.sep) else normalized,
                           prefix + "%"])
        with self.connect() as c:
            return int(c.execute("SELECT COUNT(*) FROM files WHERE " + " OR ".join(clauses), params).fetchone()[0])

    def index_roots(self, roots: list[str], progress: Callable[[int], None] | None = None,
                    cancel: Callable[[], bool] | None = None, batch_size: int = 500) -> tuple[int, int]:
        """Incrementally upsert metadata in batches; unchanged files avoid writes."""
        count = errors = 0
        batch: list[tuple] = []
        with self.connect() as c:
            for root in roots:
                base = Path(root).expanduser()
                if not base.exists() or not base.is_dir():
                    continue
                blocked_dirs = skip_dirs_for_root(base)
                for current, dirs, filenames in os.walk(base, onerror=lambda _: None, followlinks=False):
                    if cancel and cancel():
                        break
                    dirs[:] = [d for d in dirs if d.casefold() not in blocked_dirs
                               and not (Path(current) / d).is_symlink()]
                    for name in dirs + filenames:
                        if cancel and cancel():
                            break
                        p = Path(current) / name
                        try:
                            st = p.stat()
                            batch.append((str(p), p.name, p.suffix.lower(), str(p.parent),
                                          st.st_size, st.st_mtime, int(p.is_dir()), time.time(), _normalize_name(p.name)))
                            count += 1
                        except OSError:
                            errors += 1
                        if len(batch) >= batch_size:
                            self._flush(c, batch)
                            batch.clear()
                            if progress:
                                progress(count)
                    if cancel and cancel():
                        break
                if cancel and cancel():
                    break
            if batch:
                self._flush(c, batch)
                if progress:
                    progress(count)
        return count, errors

    @staticmethod
    def _flush(c: sqlite3.Connection, batch: list[tuple]) -> None:
        c.executemany("""INSERT INTO files(path,name,ext,parent,size,mtime,is_dir,indexed_at,name_norm)
            VALUES(?,?,?,?,?,?,?,?,?) ON CONFLICT(path) DO UPDATE SET
            name=excluded.name,ext=excluded.ext,parent=excluded.parent,size=excluded.size,
            mtime=excluded.mtime,is_dir=excluded.is_dir,indexed_at=excluded.indexed_at,
            name_norm=excluded.name_norm
            WHERE files.size IS NOT excluded.size OR files.mtime IS NOT excluded.mtime
            OR files.name IS NOT excluded.name OR files.is_dir IS NOT excluded.is_dir
            OR files.name_norm IS NOT excluded.name_norm""", batch)
        c.commit()

    def delete_path(self, path: str | Path) -> None:
        """Delete a path and all indexed descendants (important for moved/deleted folders)."""
        target = os.path.normcase(os.path.abspath(os.path.expanduser(str(path))))
        prefix = target.rstrip("\\/") + os.sep
        with self.connect() as c:
            c.execute("DELETE FROM files WHERE lower(path)=lower(?) OR substr(lower(path),1,?)=lower(?)",
                      (target, len(prefix), prefix))

    def upsert_path(self, path: Path) -> None:
        try:
            st = path.stat()
            with self.connect() as c:
                c.execute("""INSERT INTO files(path,name,ext,parent,size,mtime,is_dir,indexed_at,name_norm)
                    VALUES(?,?,?,?,?,?,?,?,?) ON CONFLICT(path) DO UPDATE SET name=excluded.name,
                    ext=excluded.ext,parent=excluded.parent,size=excluded.size,mtime=excluded.mtime,
                    is_dir=excluded.is_dir,indexed_at=excluded.indexed_at,name_norm=excluded.name_norm""",
                    (str(path), path.name, path.suffix.lower(), str(path.parent), st.st_size,
                     st.st_mtime, int(path.is_dir()), time.time(), _normalize_name(path.name)))
        except OSError:
            pass

    def search(self, query: str, limit: int = 30, roots: list[str] | None = None,
               include_dirs: bool = False, kind: str | None = None) -> list[dict]:
        """Fast exact/prefix search first, then broad partial matching, with path scoping."""
        import re
        raw = str(query or "").strip()
        if not raw:
            return []
        normalized_query = _normalize_name(raw)
        tokens = normalized_query.split()
        if not tokens:
            return []
        filters = []
        base_params: list[str] = []
        if not include_dirs or kind == "file":
            filters.append("is_dir=0")
        elif kind == "directory":
            filters.append("is_dir=1")
        if roots:
            root_clauses = []
            for root in roots:
                normalized = os.path.abspath(os.path.expanduser(root)).rstrip("\\/")
                root_clauses.append("(path=? COLLATE NOCASE OR path LIKE ? COLLATE NOCASE)")
                base_params.extend([normalized, normalized + os.sep + "%"])
            filters.append("(" + " OR ".join(root_clauses) + ")")
        base_where = " AND ".join(filters) if filters else "1=1"
        collected: dict[str, dict] = {}
        with self.connect() as c:
            # Exact and prefix queries can use idx_files_name_norm; legacy rows without
            # name_norm are picked up by the later name/path fallback until re-indexed.
            exact_sql = "SELECT * FROM files WHERE " + base_where + " AND name_norm=?"
            for row in c.execute(exact_sql, [*base_params, normalized_query]).fetchall():
                collected[row["path"]] = dict(row)
            if len(collected) < max(10, limit * 2):
                prefix_sql = "SELECT * FROM files WHERE " + base_where + " AND (name_norm LIKE ? OR name LIKE ? COLLATE NOCASE) LIMIT 500"
                for row in c.execute(prefix_sql, [*base_params, normalized_query + "%", raw + "%"]).fetchall():
                    collected[row["path"]] = dict(row)
            if len(collected) < max(30, limit * 5):
                clauses, params = [], []
                for token in tokens:
                    escaped = token.replace("%", "\\%").replace("_", "\\_")
                    clauses.append("(name_norm LIKE ? ESCAPE '\\' OR name LIKE ? ESCAPE '\\' COLLATE NOCASE OR path LIKE ? ESCAPE '\\' COLLATE NOCASE)")
                    params.extend([f"%{escaped}%", f"%{escaped}%", f"%{escaped}%"])
                partial_sql = "SELECT * FROM files WHERE " + base_where + " AND " + " AND ".join(clauses) + " LIMIT 3000"
                for row in c.execute(partial_sql, [*base_params, *params]).fetchall():
                    collected[row["path"]] = dict(row)
        items = list(collected.values())
        if roots:
            items = [item for item in items if _inside(item["path"], roots)]
        if "recent" not in tokens:
            items = [x for x in items if "\\microsoft\\windows\\recent\\" not in x["path"].casefold()]
        def norm(value: str) -> str:
            return _normalize_name(value)
        def score(item):
            name, path = norm(item["name"]), norm(item["path"])
            exact = name == normalized_query
            prefix = name.startswith(normalized_query)
            all_name_tokens = all(t in name.split() for t in tokens)
            all_path_tokens = all(t in path.split() for t in tokens)
            path_tokens = sum(t in path.split() for t in tokens)
            directory_bonus = -1 if item.get("is_dir") else 0
            return (0 if exact else 1 if prefix else 2 if all_name_tokens else 3 if all_path_tokens else 4,
                    directory_bonus, -sum(t in name.split() for t in tokens),
                    -path_tokens, -float(item.get("mtime") or 0))
        items.sort(key=score)
        return items[:max(1, min(int(limit), 200))]

    def has_name(self, query: str, roots: list[str] | None = None) -> bool:
        """True when an indexed file or folder has exactly this normalized name."""
        normalized = _normalize_name(query)
        if not normalized:
            return False
        with self.connect() as c:
            rows = c.execute("SELECT path FROM files WHERE name_norm=? LIMIT 25", (normalized,)).fetchall()
        return any(_inside(r["path"], roots) for r in rows) if roots else bool(rows)

    def search_fuzzy(self, query: str, roots: list[str] | None = None, limit: int = 10,
                     include_dirs: bool = True, kind: str | None = None,
                     min_ratio: float = 0.78) -> list[dict]:
        """Typo-tolerant fallback used only when the exact/partial search finds nothing.

        Candidates are narrowed in SQLite by the first two letters and a length window, so
        the similarity check never runs over the whole table.
        """
        from difflib import SequenceMatcher
        normalized = _normalize_name(query)
        if len(normalized) < 3:
            return []
        filters = ["name_norm LIKE ?", "length(name_norm) BETWEEN ? AND ?"]
        params: list = [normalized[:2] + "%", max(1, len(normalized) - 3), len(normalized) + 6]
        if kind == "directory":
            filters.append("is_dir=1")
        elif kind == "file" or not include_dirs:
            filters.append("is_dir=0")
        with self.connect() as c:
            rows = c.execute("SELECT * FROM files WHERE " + " AND ".join(filters) + " LIMIT 40000", params).fetchall()
        scored = []
        for row in rows:
            name = row["name_norm"] or _normalize_name(row["name"])
            matcher = SequenceMatcher(None, normalized, name)
            if matcher.real_quick_ratio() < min_ratio or matcher.quick_ratio() < min_ratio:
                continue
            ratio = matcher.ratio()
            if ratio >= min_ratio:
                scored.append((ratio, dict(row)))
        scored.sort(key=lambda pair: (-pair[0], -float(pair[1].get("mtime") or 0)))
        items = [item for _, item in scored]
        if roots:
            items = [item for item in items if _inside(item["path"], roots)]
        return items[:max(1, min(int(limit), 50))]

    def search_extension_filesystem(self, extension: str, roots: list[str], limit: int = 20,
                                    cancel: Callable[[], bool] | None = None,
                                    progress: Callable[[int], None] | None = None) -> list[dict]:
        """Find the most recently modified files of an extension in the fallback roots."""
        import heapq
        suffix = extension.casefold() if extension.startswith(".") else "." + extension.casefold()
        heap: list[tuple[float, str, dict]] = []
        visited = 0
        cap = max(1, min(int(limit), 200))
        for root in roots:
            base = Path(root)
            if not base.exists() or not base.is_dir():
                continue
            blocked_dirs = skip_dirs_for_root(base)
            for current, dirs, files in os.walk(base, onerror=lambda _: None, followlinks=False):
                dirs[:] = [d for d in dirs if d.casefold() not in blocked_dirs
                           and not (Path(current) / d).is_symlink()]
                for name in files:
                    visited += 1
                    if cancel and cancel():
                        rows = [x[2] for x in heap]
                        rows.sort(key=lambda item: (-float(item.get("mtime") or 0), str(item["path"]).casefold()))
                        return rows
                    if not name.casefold().endswith(suffix):
                        continue
                    path = Path(current) / name
                    try:
                        stat = path.stat()
                    except OSError:
                        continue
                    item = {"path": str(path), "name": name, "ext": path.suffix.lower(),
                            "parent": str(path.parent), "size": stat.st_size, "mtime": stat.st_mtime,
                            "is_dir": 0}
                    key = (float(stat.st_mtime), str(path).casefold(), item)
                    if len(heap) < cap:
                        heapq.heappush(heap, key)
                    elif key[:2] > heap[0][:2]:
                        heapq.heapreplace(heap, key)
                    if progress and visited % 2000 == 0:
                        progress(visited)
        rows = [x[2] for x in heap]
        rows.sort(key=lambda item: (-float(item.get("mtime") or 0), str(item["path"]).casefold()))
        return rows

    def latest(self, extension: str, limit: int = 20, roots: list[str] | None = None) -> list[dict]:
        ext = extension if extension.startswith(".") else "." + extension
        sql = "SELECT * FROM files WHERE ext=? AND is_dir=0"
        params: list[str] = [ext.lower()]
        if roots:
            root_clauses = []
            for root in roots:
                normalized = os.path.abspath(os.path.expanduser(root)).rstrip("\\/")
                root_clauses.append("(path=? COLLATE NOCASE OR path LIKE ? COLLATE NOCASE)")
                params.extend([normalized, normalized + os.sep + "%"])
            sql += " AND (" + " OR ".join(root_clauses) + ")"
        sql += " ORDER BY mtime DESC LIMIT ?"
        params.append(max(1, min(int(limit), 200)))
        with self.connect() as c:
            rows = c.execute(sql, params).fetchall()
        items = [dict(r) for r in rows]
        if roots:
            items = [x for x in items if _inside(x["path"], roots)]
        return items[:max(1, min(int(limit), 200))]

    @staticmethod
    def resolve_path_request(requested: str, roots: list[str]) -> Path | None:
        """Resolve an absolute path or a root-relative path, including a repeated root name."""
        import ntpath
        raw = str(requested or "").strip().strip('"\'')
        if not raw:
            return None
        raw = raw.replace("/", os.sep).replace("\\", os.sep)
        direct = Path(raw).expanduser()
        # Native absolute path, including an absolute Windows path on Windows.
        if direct.is_absolute() and direct.exists():
            return direct
        if os.name == "nt" and ntpath.isabs(requested):
            candidate = Path(requested.replace("/", "\\"))
            if candidate.exists():
                return candidate
        parts = [part for part in raw.split(os.sep) if part not in ("", ".")]
        for root in roots:
            base = Path(root).expanduser()
            attempts = [base / raw]
            if parts and parts[0].casefold() == base.name.casefold():
                attempts.insert(0, base.joinpath(*parts[1:]))
            for candidate in attempts:
                try:
                    resolved = candidate.resolve(strict=True)
                    if _inside(str(resolved), [str(base)]):
                        return resolved
                except (OSError, RuntimeError):
                    continue
        return None

    def get_children(self, folder: str, limit: int = 100) -> list[dict]:
        with self.connect() as c:
            rows = c.execute("SELECT * FROM files WHERE parent=? ORDER BY is_dir DESC,name COLLATE NOCASE LIMIT ?",
                             (str(Path(folder).expanduser()), max(1, min(int(limit), 500)))).fetchall()
        return [dict(r) for r in rows]

    def search_filesystem(self, query: str, roots: list[str], limit: int = 30,
                          cancel: Callable[[], bool] | None = None,
                          progress: Callable[[int], None] | None = None,
                          include_dirs: bool = False, kind: str | None = None) -> list[dict]:
        """Slow, cancellable fallback. Collect and rank matches instead of returning
        whichever paths happen to appear first in os.walk order.
        """
        import re
        from difflib import SequenceMatcher

        raw_query = str(query or "").strip()
        tokens = re.findall(r"[a-z0-9]+", raw_query.casefold().replace("_", " ").replace("-", " "))
        if not tokens:
            return []
        normalized_query = " ".join(tokens)
        found: dict[str, dict] = {}
        visited = 0
        # Keep the candidate buffer bounded while searching the whole requested root.
        max_candidates = max(500, min(int(limit) * 40, 2000))
        for root in roots:
            base = Path(root)
            if not base.exists() or not base.is_dir():
                continue
            blocked_dirs = skip_dirs_for_root(base)
            for current, dirs, files in os.walk(base, onerror=lambda _: None, followlinks=False):
                dirs[:] = [d for d in dirs if d.casefold() not in blocked_dirs
                           and not (Path(current) / d).is_symlink()]
                entries = list(files) + (list(dirs) if include_dirs or kind == "directory" else [])
                for name in entries:
                    visited += 1
                    if cancel and cancel():
                        return self._rank_filesystem_results(list(found.values()), normalized_query, limit)
                    p = Path(current) / name
                    is_dir = p.is_dir()
                    if kind == "directory" and not is_dir:
                        continue
                    if kind == "file" and is_dir:
                        continue
                    name_norm = _normalize_name(name)
                    path_norm = _normalize_name(str(p))
                    name_match = all(token in name_norm for token in tokens)
                    path_match = all(token in path_norm for token in tokens)
                    if name_match or path_match:
                        try:
                            st = p.stat()
                            found[str(p)] = {"path": str(p), "name": name, "ext": p.suffix.lower(),
                                             "parent": str(p.parent), "size": st.st_size, "mtime": st.st_mtime,
                                             "is_dir": int(is_dir)}
                        except OSError:
                            pass
                    if len(found) >= max_candidates:
                        # Preserve exact matches preferentially if a query is very common.
                        ranked = self._rank_filesystem_results(list(found.values()), normalized_query, limit)
                        if ranked and _normalize_name(ranked[0].get("name", "")) == normalized_query:
                            return ranked
                        found = {x["path"]: x for x in ranked}
                    if progress and visited % 2000 == 0:
                        progress(visited)
        return self._rank_filesystem_results(list(found.values()), normalized_query, limit)

    @staticmethod
    def _rank_filesystem_results(items: list[dict], normalized_query: str, limit: int) -> list[dict]:
        from difflib import SequenceMatcher
        tokens = normalized_query.split()

        def score(item: dict):
            name = _normalize_name(item.get("name", ""))
            path = _normalize_name(item.get("path", ""))
            exact = name == normalized_query
            prefix = name.startswith(normalized_query)
            all_tokens = all(token in name.split() for token in tokens)
            path_hits = sum(token in path.split() for token in tokens)
            fuzzy = SequenceMatcher(None, normalized_query, name).ratio()
            return (0 if exact else 1 if prefix else 2 if all_tokens else 3,
                    -sum(token in name.split() for token in tokens), -path_hits,
                    -fuzzy, -float(item.get("mtime") or 0), str(item.get("path", "")).casefold())

        items.sort(key=score)
        return items[:max(1, min(int(limit), 200))]

