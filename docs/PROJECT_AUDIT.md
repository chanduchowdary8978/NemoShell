# NemoShell — Source and Design Audit

## Repository identity
- Repository: chanduchowdary8978/NemoShell
- Source version declared in pyproject.toml: 0.7.3
- Primary runtime: Python 3.11+, PySide6 desktop UI.
- Main package: nemoshell/

## System design
Natural-language request -> AI/provider planning or deterministic route -> typed action plan -> local target resolution -> policy/sanitization -> dedicated executor -> actual result -> GUI and bounded conversation context.

## Major implementation areas
- Planning/providers: agent.py, providers.py, router.py
- Local files: indexer.py, watcher.py, matrix.py, previews.py
- Apps and services: applications.py, services.py
- Policy and execution: policy.py, pscheck.py, security.py, executor.py, pwsh.py, windows.py
- Desktop experience: app.py, gui.py, cmdbar.py, hotkey.py, startup.py, voice.py
- Context and diagnostics: memory.py, metrics.py, analytics.py

## Dependency baseline
pyproject.toml declares PySide6, httpx, platformdirs, keyring, watchdog and psutil.

## Design contribution and implementation authorship
The project owner directed product requirements, component boundaries, features, workflows, safety rules and iterative validation. AI coding tools generated the source code under that direction. See AI_ASSISTED_DEVELOPMENT.md.

## Verification boundary
The repository includes tests for planning, indexing, paths, policy, execution, services, Windows operations and GUI flows. Target-machine Windows integration must still be verified. See TESTING.md.

## Source of truth
README.md and the module source are authoritative for implemented behaviour. Versioned CHANGELOG files retain historical detail.
