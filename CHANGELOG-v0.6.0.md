# NemoShell 0.6.0

## Unified natural-language Windows action engine

- Reworked the planner around intent classification, entity resolution, local policy validation and verified execution.
- Separated app/game launch from file/folder search. A generic `open GTA V` is an application/game launch request; explicit `folder` and `files` wording selects filesystem search.
- Added local Windows installed-app/game discovery via Start Menu shortcuts, uninstall registry metadata, Steam manifests and Epic manifests.
- Removed trust in model-supplied executable candidate paths. Application targets are resolved locally; UI-selected app candidates use an internal execution path.
- Added path-aware file opening, normalized names, recursive drive/folder indexing, stale-result pruning and result selection continuity.
- Configured roots are recursive. Parent drive/folder roots deduplicate nested roots.
- Extended persistent conversation memory and fixed numeric/ordinal selection parsing, including `open the second one`.
- Fixed clarification dialogs so a selected answer replans the original request instead of executing the stale clarification action.
- Added service start/status/stop/restart for registered services with process identity tracking and optional health checks.
- Expanded read-only Windows diagnostics: system, memory, network, battery, listening ports, processes and disk space.
- Expanded general PowerShell fallback: untyped Windows tasks can be translated into a complete command, displayed for approval and executed as the current user.
- PowerShell output is spooled to temporary files and only a bounded tail is returned to the UI.
- Dynamic startup messaging reflects whether provider credentials and search roots are configured.
- Added additional policy and intent tests.

## Known limitations

- The metadata index does not extract/search full PDF/Word document contents.
- Protected OS-managed folders, inaccessible locations and symlink/reparse directories are skipped.
- Game/app discovery is local and depends on Windows shortcuts/registry/Steam/Epic metadata being discoverable.
- PowerShell is a general fallback, not a promise that every cmdlet, optional module, admin-only operation or interactive workflow will succeed.
- Actual Windows runtime behavior must be verified on the user's PC.
