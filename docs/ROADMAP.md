# NemoShell — Roadmap

## Current design baseline

NemoShell 0.7.3 has a typed natural-language action pipeline, local file metadata indexing, application discovery, registered service lifecycle, Windows operations, policy-controlled PowerShell, a PySide6 desktop interface and provider adapters.

## Next engineering priorities

1. **Windows end-to-end matrix:** validate app/game launch, drive indexing, PowerShell approval, services, startup, tray and credential storage on supported Windows builds.
2. **Index resilience:** reconcile interrupted scans, watcher overflow and stale records after moves/deletes.
3. **Search evaluation:** build a repeatable corpus for ranking, ambiguity and large-index performance.
4. **Document content search:** add optional, bounded extraction for PDF/Office/source files with clear local-data controls.
5. **Service registry UX:** validate executable, args, working directory, environment, ports and health checks.
6. **Execution observability:** structured history, cancellation and command-result inspection.
7. **Desktop reliability:** multi-monitor layouts, accessibility, hotkey conflict handling and lifecycle recovery.
8. **Voice options:** improve reliability and evaluate offline recognition.
9. **Release engineering:** signed Windows packaging, upgrade/rollback and reproducible release artifacts.

These are proposed improvements, not claims of completed functionality.
