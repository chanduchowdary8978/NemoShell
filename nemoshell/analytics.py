"""File analytics: largest/smallest/recent files, largest folders, duplicate names.

SQLite is the first source. A scope that is not covered by a configured index root falls
back to a targeted, time-bounded, cancellable filesystem scan of just that scope.
"""
from __future__ import annotations

import heapq
import os
import time
from datetime import datetime, timedelta
from pathlib import Path
from typing import Callable, Iterator

from nemoshell.indexer import FileIndex, _inside, skip_dirs_for_root

SCAN_BUDGET_SECONDS = 60.0


def _like_prefix(path: str) -> tuple[str, str]:
    """Return (pattern, exact) for a case-insensitive 'path is under scope' test."""
    base = os.path.abspath(os.path.expanduser(path))
    exact = base
    prefix = base if base.endswith(("\\", "/")) else base + os.sep
    escaped = prefix.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
    return escaped + "%", exact.rstrip("\\/") if len(exact) > 3 else exact


def _since(days: float | None) -> float | None:
    if days is None:
        return None
    if days <= 0:  # "today": since local midnight
        return datetime.combine(datetime.now().date(), datetime.min.time()).timestamp()
    return (datetime.now() - timedelta(days=days)).timestamp()


def _filters(scopes: list[str], extensions: list[str] | None, min_size, max_size, since) -> tuple[str, list]:
    clauses: list[str] = ["is_dir=0"]
    params: list = []
    if scopes:
        parts = []
        for scope in scopes:
            pattern, _ = _like_prefix(scope)
            parts.append("path LIKE ? ESCAPE '\\' COLLATE NOCASE")
            params.append(pattern)
        clauses.append("(" + " OR ".join(parts) + ")")
    if extensions:
        clauses.append("ext IN (" + ",".join("?" * len(extensions)) + ")")
        params.extend(e.lower() if e.startswith(".") else "." + e.lower() for e in extensions)
    if min_size is not None:
        clauses.append("size>=?"); params.append(int(min_size))
    if max_size is not None:
        clauses.append("size<=?"); params.append(int(max_size))
    if since is not None:
        clauses.append("mtime>=?"); params.append(float(since))
    return " AND ".join(clauses), params


def query_index(index: FileIndex, mode: str, scopes: list[str], limit: int, extensions=None,
                min_size=None, max_size=None, days=None) -> list[dict]:
    """Run a size/recency query against SQLite. Rows are verified by the caller."""
    where, params = _filters(scopes, extensions, min_size, max_size, _since(days))
    order = {"largest": "size DESC", "smallest": "size ASC", "recent": "mtime DESC", "oldest": "mtime ASC"}[mode]
    over_fetch = max(limit * 4, 40)  # some rows may have vanished since indexing
    with index.connect() as c:
        rows = c.execute(f"SELECT path,name,ext,size,mtime,is_dir FROM files WHERE {where} ORDER BY {order} LIMIT ?",
                         [*params, over_fetch]).fetchall()
    items = [dict(r) for r in rows]
    if scopes:
        items = [x for x in items if _inside(x["path"], scopes)]
    return items


def scan_filesystem(scopes: list[str], mode: str, limit: int, extensions=None, min_size=None, max_size=None,
                    days=None, cancel: Callable[[], bool] | None = None,
                    budget: float = SCAN_BUDGET_SECONDS) -> tuple[list[dict], bool]:
    """Targeted live scan keeping only the best `limit` rows in a heap. Returns (rows, complete)."""
    exts = {(e if e.startswith(".") else "." + e).lower() for e in extensions or []}
    since = _since(days)
    sign = {"largest": 1, "smallest": -1, "recent": 1, "oldest": -1}[mode]
    use_size = mode in {"largest", "smallest"}
    heap: list[tuple] = []
    deadline = time.monotonic() + budget
    counter = 0
    complete = True
    for scope in scopes:
        base = Path(scope)
        if not base.is_dir():
            continue
        blocked = skip_dirs_for_root(base)
        for current, dirs, files in os.walk(base, onerror=lambda _: None, followlinks=False):
            dirs[:] = [d for d in dirs if d.casefold() not in blocked and not os.path.islink(os.path.join(current, d))]
            for name in files:
                counter += 1
                if counter % 500 == 0 and (time.monotonic() > deadline or (cancel and cancel())):
                    complete = False
                    break
                if exts and os.path.splitext(name)[1].lower() not in exts:
                    continue
                full = os.path.join(current, name)
                try:
                    st = os.lstat(full)
                except OSError:
                    continue
                if min_size is not None and st.st_size < min_size:
                    continue
                if max_size is not None and st.st_size > max_size:
                    continue
                if since is not None and st.st_mtime < since:
                    continue
                key = (st.st_size if use_size else st.st_mtime) * sign
                item = (key, full, {"path": full, "name": name, "ext": os.path.splitext(name)[1].lower(),
                                     "size": st.st_size, "mtime": st.st_mtime, "is_dir": 0})
                if len(heap) < limit:
                    heapq.heappush(heap, item)
                elif item[:2] > heap[0][:2]:
                    heapq.heapreplace(heap, item)
            if not complete:
                break
        if not complete:
            break
    rows = [x[2] for x in sorted(heap, key=lambda t: t[0], reverse=True)]
    return rows, complete


def folder_sizes(sizes: Iterator[tuple[str, int]], scope: str, limit: int) -> list[dict]:
    """Roll direct-parent file sizes up to every ancestor inside `scope`."""
    scope_norm = os.path.normcase(os.path.abspath(scope))
    totals: dict[str, int] = {}
    display: dict[str, str] = {}
    for parent, size in sizes:
        node = os.path.abspath(parent)
        while True:
            key = os.path.normcase(node)
            if len(key) < len(scope_norm) or not (key == scope_norm or key.startswith(scope_norm.rstrip("\\/") + os.sep)):
                break
            totals[key] = totals.get(key, 0) + int(size or 0)
            display.setdefault(key, node)
            up = os.path.dirname(node)
            if up == node:
                break
            node = up
    ranked = sorted(((total, key) for key, total in totals.items() if key != scope_norm),
                    reverse=True)[:limit]
    return [{"path": display[key], "name": os.path.basename(display[key]) or display[key],
             "size": total, "is_dir": 1, "mtime": None} for total, key in ranked]


def iter_index_sizes(index: FileIndex, scope: str) -> Iterator[tuple[str, int]]:
    pattern, _ = _like_prefix(scope)
    with index.connect() as c:
        cursor = c.execute("SELECT parent,size FROM files WHERE is_dir=0 AND path LIKE ? ESCAPE '\\' COLLATE NOCASE",
                           (pattern,))
        for parent, size in cursor:
            yield parent, size


def iter_scan_sizes(scope: str, cancel: Callable[[], bool] | None, budget: float,
                    state: dict) -> Iterator[tuple[str, int]]:
    deadline = time.monotonic() + budget
    blocked = skip_dirs_for_root(scope)
    n = 0
    for current, dirs, files in os.walk(scope, onerror=lambda _: None, followlinks=False):
        dirs[:] = [d for d in dirs if d.casefold() not in blocked and not os.path.islink(os.path.join(current, d))]
        for name in files:
            n += 1
            if n % 500 == 0 and (time.monotonic() > deadline or (cancel and cancel())):
                state["complete"] = False
                return
            try:
                yield current, os.lstat(os.path.join(current, name)).st_size
            except OSError:
                continue


def duplicate_names(index: FileIndex, scopes: list[str], limit: int, extensions=None, min_size=None) -> list[dict]:
    """Group indexed files that share a normalized name. Index-only; duplicates are by name, not content."""
    where, params = _filters(scopes, extensions, min_size, None, None)
    with index.connect() as c:
        groups = c.execute(
            f"SELECT name_norm, COUNT(*) AS n, SUM(size) AS total FROM files WHERE {where} AND name_norm<>'' "
            f"GROUP BY name_norm HAVING n>1 ORDER BY n DESC, total DESC LIMIT ?", [*params, limit]).fetchall()
        out = []
        for g in groups:
            rows = c.execute(f"SELECT path,name,size,mtime FROM files WHERE {where} AND name_norm=? LIMIT 12",
                             [*params, g["name_norm"]]).fetchall()
            out.append({"name": rows[0]["name"] if rows else g["name_norm"], "count": g["n"],
                        "paths": [(r["path"], r["size"]) for r in rows]})
    return out


TEXT_SUFFIXES = {".txt", ".md", ".py", ".js", ".ts", ".tsx", ".jsx", ".json", ".yaml", ".yml", ".toml", ".ini", ".cfg",
                 ".c", ".h", ".cpp", ".hpp", ".cc", ".cs", ".java", ".go", ".rs", ".html", ".css", ".sql", ".ps1",
                 ".bat", ".cmd", ".sh", ".xml", ".csv", ".log", ".ipynb", ".tex", ".rst"}
CONTENT_SKIP_DIRS = {".git", "node_modules", ".venv", "venv", "__pycache__", "site-packages", ".idea", ".vscode"}
MAX_CONTENT_FILE_BYTES = 2 * 1024 * 1024


def search_content(scopes: list[str], needle: str, limit: int = 30, cancel: Callable[[], bool] | None = None,
                   budget: float = 30.0) -> tuple[list[dict], bool, int]:
    """Case-insensitive literal search inside text files. Returns (matches, complete, files_read)."""
    if not needle.strip():
        return [], True, 0
    low = needle.casefold()
    deadline = time.monotonic() + budget
    matches: list[dict] = []
    read = 0
    complete = True
    for scope in scopes:
        base = Path(scope)
        if not base.is_dir():
            continue
        blocked = skip_dirs_for_root(base)
        for current, dirs, files in os.walk(base, onerror=lambda _: None, followlinks=False):
            dirs[:] = [d for d in dirs if d.casefold() not in blocked and d.casefold() not in CONTENT_SKIP_DIRS
                       and not os.path.islink(os.path.join(current, d))]
            for name in files:
                if os.path.splitext(name)[1].lower() not in TEXT_SUFFIXES:
                    continue
                if time.monotonic() > deadline or (cancel and cancel()):
                    return matches, False, read
                full = os.path.join(current, name)
                try:
                    st = os.lstat(full)
                    if st.st_size > MAX_CONTENT_FILE_BYTES:
                        continue
                    read += 1
                    with open(full, "r", encoding="utf-8", errors="ignore") as handle:
                        for number, line in enumerate(handle, 1):
                            if low in line.casefold():
                                matches.append({"path": full, "name": name, "size": st.st_size, "mtime": st.st_mtime,
                                                "is_dir": 0, "line": number, "text": line.strip()[:160]})
                                break
                except OSError:
                    continue
                if len(matches) >= limit:
                    return matches, True, read
    return matches, complete, read


PROJECT_MARKERS = ("pyproject.toml", "requirements.txt", "setup.py", "setup.cfg", "Pipfile")
_NOT_PROJECT = ("site-packages", "\\.venv\\", "/.venv/", "\\venv\\", "/venv/", "node_modules", "\\appdata\\", "\\$recycle.bin")


def find_projects(index: FileIndex, scopes: list[str], limit: int = 40) -> list[dict]:
    """Folders that directly contain a Python project marker file (index only)."""
    where, params = _filters(scopes, None, None, None, None)
    marks = ",".join("?" * len(PROJECT_MARKERS))
    with index.connect() as c:
        rows = c.execute(f"SELECT parent, MAX(mtime) AS mtime FROM files WHERE {where} AND name IN ({marks}) "
                         f"GROUP BY parent ORDER BY mtime DESC LIMIT ?", [*params, *PROJECT_MARKERS, limit * 5]).fetchall()
    out = []
    for r in rows:
        low = r["parent"].casefold()
        if any(bad in low for bad in _NOT_PROJECT):
            continue
        out.append({"path": r["parent"], "name": os.path.basename(r["parent"]) or r["parent"],
                    "size": 0, "mtime": r["mtime"], "is_dir": 1})
        if len(out) >= limit:
            break
    return out
