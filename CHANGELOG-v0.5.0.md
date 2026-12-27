# NemoShell 0.5.0

- Unified the product direction around five equally important capability groups: file/folder intelligence, application management, backend/development management, Windows operations/PowerShell, and AI intent understanding.
- Expanded typed Windows operations: process listing, disk-space inspection, folder creation, copy, move and delete. Mutating operations require confirmation.
- Added explicit user-requested PowerShell execution as a separately confirmed action; exact command is displayed in the confirmation dialog and launched without `shell=True`.
- Added Task Manager and Device Manager aliases.
- Expanded named file/folder opening to filesystem fallback in approved roots and last-resort accessible-drive search; directories are included.
- Updated the provider action schema and safety rules for new actions.
- Added tests for new intents, operations and confirmation policy.
- Build verification: 46 tests passed; Python compilation passed.

## Limitations

- Full-document content indexing/search is not implemented by this release; SQLite stores metadata.
- Arbitrary PowerShell and system settings can be requested, but every PowerShell command requires explicit confirmation and may still be dangerous.
- Windows runtime integration requires validation on the user's machine.
