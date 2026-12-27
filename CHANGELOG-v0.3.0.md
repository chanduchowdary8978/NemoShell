# NemoShell 0.3.0

## Architecture changes
- Moved filesystem indexing, action execution, and LLM planning into QThread workers.
- Added persistent SQLite WAL mode, batched upserts, incremental metadata updates, and a database count check.
- Prevented automatic full-folder traversal on every launch when the SQLite index already contains records.
- Added a best-effort watchdog observer for metadata changes inside approved folders.
- Added staged metadata search with approved-folder and drive-wide fallback; fallback discoveries are cached in SQLite.
- Added a local service registry, health checks, and configured browser launch.
- Added deterministic Tenglish/English intents for ChanduRAGSearcher service startup.
- Fixed the missing system-tray icon.

## Data preservation
- Existing per-user settings and credentials are not migrated or overwritten.
- Existing SQLite database schema is extended in place with an `indexed_at` column when needed.
- Project update does not include or replace `.env` or `.venv`.

## Verification
- `python -m compileall -q nemoshell`: passed.
- `python -m pytest -q`: 20 passed.
- Windows GUI and actual service processes require verification on the user's Windows machine.
