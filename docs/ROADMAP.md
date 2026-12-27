# NemoShell engineering roadmap

## Completed in 0.6.0
- Unified intent → entity resolution → policy → execution architecture.
- Separate application/game launch from file/folder search.
- Local app/game discovery from Start Menu, installed-app registry, Steam and Epic metadata.
- Recursive SQLite metadata indexing for configured drive/folder roots.
- Exact path resolution, normalized filename search and numbered result selection.
- Persistent recent conversation context and clarification continuation.
- Registered backend start/status/stop/restart with process tracking and optional health checks.
- Typed Windows diagnostics and confirmed general PowerShell fallback.

## Next priorities
1. Windows end-to-end test matrix for apps/games, drive indexing, file associations, PowerShell and service lifecycle.
2. Index reconciliation: reliable stale-record pruning after deleted/moved files and interrupted scans.
3. Search quality: calibrated ranking, extension/date filters, query explanations and benchmark corpus at million-row scale.
4. Optional document-content indexing for PDF, DOCX, PPTX, XLSX and source files, with separate content store and size limits.
5. File-system watcher resilience, overflow recovery and safe incremental rescan.
6. Better installed-app discovery, user-defined aliases and per-game launcher support.
7. Service registry editor with validation, environment variables, logs, port conflict detection and restart policies.
8. PowerShell execution history, cancellation, transcript review, configurable timeout and optional pwsh support.
9. Multi-monitor window workspaces and richer app/window management.
10. Voice reliability, optional offline speech recognition and text-to-speech.
11. Packaging, installer, signed release and upgrade/rollback workflow.
