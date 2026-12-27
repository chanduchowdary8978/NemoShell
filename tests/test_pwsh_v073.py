import os
import sys
import threading
import time

import pytest

from nemoshell import pwsh
from nemoshell.pwsh import PowerShellRunner, format_result, parse_paths

PY = PowerShellRunner(argv_factory=lambda script: [sys.executable, script], wrap=False)  # python stands in for powershell.exe
IS_WINDOWS = os.name == "nt"


def test_stdout_stderr_and_exit_code_are_captured_separately():
    r = PY.run("import sys\nprint('out')\nsys.stderr.write('err')\nsys.exit(3)", timeout=20)
    assert r.stdout.strip() == "out" and r.stderr.strip() == "err" and r.exit_code == 3 and not r.ok
    assert r.duration_ms > 0


def test_success_and_unicode():
    r = PY.run("import sys\nsys.stdout.buffer.write('héllo ✓'.encode('utf-8'))", timeout=20)
    assert r.ok and r.stdout == "héllo ✓"


def test_timeout_kills_the_process_quickly():
    start = time.monotonic()
    r = PY.run("import time\ntime.sleep(60)", timeout=1)
    assert r.timed_out and not r.ok and time.monotonic() - start < 10
    assert "time limit" in format_result(r)


def test_cancellation_stops_a_long_command():
    stop = threading.Event()
    threading.Timer(0.4, stop.set).start()
    start = time.monotonic()
    r = PY.run("import time\ntime.sleep(60)", timeout=60, cancel=stop)
    assert r.cancelled and time.monotonic() - start < 10
    assert "cancelled" in format_result(r)


def test_child_processes_are_ended_too():
    code = ("import subprocess, sys, time\n"
            "p = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(60)'])\n"
            "print(p.pid, flush=True)\ntime.sleep(60)")
    stop = threading.Event()
    holder = {}
    t = threading.Thread(target=lambda: holder.update(r=PY.run(code, timeout=60, cancel=stop)))
    t.start()
    time.sleep(1.5)
    stop.set()
    t.join(15)
    import psutil
    child = int(holder["r"].stdout.split()[0])
    for _ in range(40):
        if not psutil.pid_exists(child) or psutil.Process(child).status() == psutil.STATUS_ZOMBIE:
            break
        time.sleep(0.1)
    assert not psutil.pid_exists(child) or psutil.Process(child).status() == psutil.STATUS_ZOMBIE


def test_output_is_capped_and_flagged(monkeypatch):
    monkeypatch.setattr(pwsh, "MAX_CAPTURE", 1000)
    r = PY.run("print('x' * 5000)", timeout=20)
    assert r.truncated and len(r.stdout) <= 1000
    assert "truncated" in format_result(r)


def test_missing_executable_is_reported_not_raised():
    r = PowerShellRunner(argv_factory=lambda s: ["definitely-not-a-real-exe-xyz", s]).run("x", timeout=5)
    assert r.error and not r.ok and "Could not start" in format_result(r)


def test_empty_command_rejected():
    assert PY.run("   ").error


@pytest.mark.skipif(IS_WINDOWS, reason="Linux-only: the default runner refuses to run off Windows")
def test_default_runner_refuses_off_windows():
    assert "Windows only" in PowerShellRunner().run("Get-Date").error


def test_format_result_never_invents_output():
    assert "no output" in format_result(pwsh.PsResult(exit_code=0))
    text = format_result(pwsh.PsResult(stdout="a\n", stderr="boom", exit_code=1, duration_ms=12))
    assert "a" in text and "stderr:" in text and "boom" in text and "exit code 1" in text


def test_parse_paths_verifies_against_the_filesystem(tmp_path):
    f = tmp_path / "a.py"
    f.write_text("x")
    d = tmp_path / "sub"
    d.mkdir()
    out = f"{f}\n{tmp_path / 'ghost.py'}\nnot a path\nrelative\\x.py\n{d}\n{f}\n"
    items, total, skipped = parse_paths(out)
    assert [i["name"] for i in items] == ["a.py", "sub"] and total == 6 and skipped == 4
    assert items[0]["size"] == 1 and items[1]["is_dir"] and items[0]["modified"]
    assert [i["name"] for i in parse_paths(out, "files")[0]] == ["a.py"]
    assert [i["name"] for i in parse_paths(out, "folders")[0]] == ["sub"]


def test_parse_paths_accepts_json_and_quoted_lines(tmp_path):
    f = tmp_path / "b.txt"
    f.write_text("x")
    assert parse_paths(f'[{{"FullName": {str(f)!r}}}]'.replace("'", '"').replace("\\", "\\\\"))[0][0]["name"] == "b.txt"
    assert parse_paths(f'"{f}"')[0][0]["name"] == "b.txt"


def test_parse_paths_handles_thousands_of_results(tmp_path):
    base = tmp_path / "many"
    base.mkdir()
    for i in range(1500):
        (base / f"f{i}.py").write_text("")
    start = time.monotonic()
    items, total, _ = parse_paths("\n".join(str(p) for p in base.iterdir()))
    assert len(items) == total == 1500 and time.monotonic() - start < 5


# ------------------------------------------------------------ real Windows PowerShell 5.1 (run on your machine)
win = pytest.mark.skipif(not IS_WINDOWS, reason="needs Windows PowerShell")


@win
def test_windows_powershell_stdout_stderr_exit_code():
    r = PowerShellRunner()
    ok = r.run("Write-Output 'héllo'", timeout=60)
    assert ok.ok and "héllo" in ok.stdout
    bad = r.run("Write-Error 'boom'", timeout=60)
    assert "boom" in bad.stderr and bad.exit_code != 0
    code = r.run("cmd /c exit 5", timeout=60)
    assert code.exit_code == 5


@win
@pytest.mark.parametrize("command,expect_code,stdout_has,stderr_has", [
    ("Write-Output 'fine'", 0, "fine", ""),
    ("Write-Error 'boom'", 1, "", "boom"),                                   # non-terminating error -> 1
    ("Write-Output 'kept'; Write-Error 'boom'", 1, "kept", "boom"),          # output is preserved
    ("throw 'fatal'", 1, "", "fatal"),                                        # terminating error -> 1
    ("Get-Item -LiteralPath 'Z:\\definitely\\missing' -ErrorAction Stop", 1, "", "missing"),
    ("Get-Item -LiteralPath 'Z:\\definitely\\missing' -ErrorAction SilentlyContinue; 'ok'", 0, "ok", ""),
    ("try { throw 'x' } catch { 'handled' }", 0, "handled", ""),
    ("exit 7", 7, "", ""),
    ("cmd /c exit 5", 5, "", ""),
    ("Write-Output 'héllo ünï'", 0, "héllo ünï", ""),
    ("[Console]::Error.WriteLine('plain stderr')", 0, "", "plain stderr"),
])
def test_windows_powershell_error_and_exit_code_contract(command, expect_code, stdout_has, stderr_has):
    r = PowerShellRunner().run(command, timeout=60)
    assert r.exit_code == expect_code, (r.exit_code, r.stdout, r.stderr)
    assert stdout_has in r.stdout and stderr_has in r.stderr
    if not stdout_has:
        assert r.stdout.strip() == ""
    assert r.ok == (expect_code == 0)


@win
def test_windows_powershell_timeout_and_cancel():
    r = PowerShellRunner()
    t = r.run("Start-Sleep -Seconds 30", timeout=2)
    assert t.timed_out
    stop = threading.Event()
    threading.Timer(1.5, stop.set).start()
    assert r.run("Start-Sleep -Seconds 30", timeout=60, cancel=stop).cancelled


@win
def test_windows_powershell_file_listing_round_trip(tmp_path):
    (tmp_path / "ünï.py").write_text("x", encoding="utf-8")
    (tmp_path / "b.py").write_text("x")
    cmd = f"Get-ChildItem -LiteralPath '{tmp_path}' -Filter *.py | ForEach-Object {{ $_.FullName }}"
    r = PowerShellRunner().run(cmd, timeout=60)
    items, _, _ = parse_paths(r.stdout, "files")
    assert sorted(i["name"] for i in items) == ["b.py", "ünï.py"]


def test_wrapper_text_keeps_the_documented_contract():
    """Structure only (the semantics are exercised by the Windows-only tests): the real exit code is propagated."""
    from nemoshell.pwsh import _POSTLUDE, _PRELUDE
    assert "-ErrorVariable __ev" in _POSTLUDE and "exit $LASTEXITCODE" in _POSTLUDE and "catch" in _POSTLUDE
    assert "[CmdletBinding()]" in _PRELUDE and "UTF8" in _PRELUDE
