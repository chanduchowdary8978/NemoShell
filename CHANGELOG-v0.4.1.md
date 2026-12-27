# NemoShell 0.4.1

## Fixes
- Added deterministic `open file manager` / `open file explorer` routing to Windows Explorer.
- Added deterministic metadata search for generic `open <name>` requests, including `open 10th certificate` and `open hpcideawork`.
- File-open matching now includes indexed directories as well as files, allowing named project folders to be opened.
- Improved empty-provider-response handling so a provider returning null/empty content produces a clear ProviderError instead of a misleading nested exception.
- Added QThread lifecycle tracking and orderly shutdown: active indexing is cancelled, the watcher is stopped, and running workers are joined before Qt teardown to avoid `QThread: Destroyed while thread is still running`.

## Validation
- Python compilation passed.
- 30 automated tests passed in the build environment.
- Actual Windows application launching and Windows Credential Manager integration still require validation on the user's PC.
