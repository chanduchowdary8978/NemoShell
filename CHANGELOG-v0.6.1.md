# NemoShell 0.6.1

## Fixes
- Preserve the user's original path casing when normalizing configured indexing roots.
- Use case-insensitive normalized paths only for containment and duplicate-root comparisons on Windows.
- Keep parent-root deduplication behavior: adding `D:\` makes separately configured descendants redundant.

## Validation
- Python compilation passed.
- 80 automated tests passed in the packaging environment.
- Added a regression test that emulates Windows case-insensitive path comparison while checking that display casing is preserved.

Windows GUI, real drive indexing, application launching, Credential Manager and PowerShell integration still require end-to-end validation on a Windows machine.
