# NemoShell 0.7.3 — Windows validation fixes

Windows 11 / PowerShell 5.1 run of 0.7.3: 246 passed, 2 failed, 2 skipped.

## 1. Matrix metadata test (test bug, not an implementation bug)
`write_text("x = 1\n")` stores CRLF on Windows (7 bytes) but LF on Linux (6). The app reported the real size (7). The fixture now writes bytes (`write_bytes(b"x = 1\n")`) and the test also compares against `stat().st_size`. No size is hardcoded or adjusted in the app.

## 2. PowerShell exit codes (real bug)
The wrapper used `$?` after `& { ... }`, which stays true after `Write-Error`, so exit code was 0. The wrapper now collects the block's error stream with `-ErrorVariable` and wraps it in try/catch. Contract:
- `exit N` / native `$LASTEXITCODE` ≠ 0 → that code
- unhandled terminating error (`throw`, `-ErrorAction Stop`) → message on stderr, exit 1
- non-terminating error (`Write-Error`, failing cmdlet) → output kept, exit 1 (the app shows it as a result with a warning when there is output)
- errors the command silences itself (`-ErrorAction SilentlyContinue`) or handles in try/catch → exit 0
- stdout/stderr stay separate; UTF-8 kept; timeout and cancel unchanged.

Tests added: 11 Windows-only contract cases (success, Write-Error, output+error, throw, -ErrorAction Stop, silenced error, caught error, exit 7, native exit 5, Unicode, plain stderr) plus a structure test that runs everywhere.

## Verification
Linux: 248 passed, 14 skipped (the Windows-only PowerShell tests). **The new wrapper has not been run on Windows PowerShell 5.1** — there is no PowerShell in my environment. Run `pytest -q tests/test_pwsh_v073.py` and the full suite on your machine; the `-ErrorVariable` behaviour for silenced errors and the `[CmdletBinding()]` block are the points to watch. A command that itself begins with a `param()` block is not supported.
