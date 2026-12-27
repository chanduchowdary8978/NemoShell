from pathlib import Path
from nemoshell.policy import validate_action


def test_destructive_powershell_requires_confirmation():
    mode, _ = validate_action({"type":"run_powershell", "command":"Remove-Item C:\\x -Recurse"}, [], 5, 6)
    assert mode == "confirm"


def test_readonly_windows_operation_is_automatic():
    mode, _ = validate_action({"type":"windows_operation", "operation":"disk_space"}, [], 5, 6)
    assert mode == "auto"


def test_folder_creation_requires_confirmation(tmp_path):
    mode, _ = validate_action({"type":"windows_operation", "operation":"create_folder", "parent":str(tmp_path), "name":"Projects"}, [], 5, 6)
    assert mode == "confirm"


def test_delete_operation_requires_confirmation(tmp_path):
    target = tmp_path / "old.txt"
    target.write_text("old")
    mode, _ = validate_action({"type":"windows_operation", "operation":"delete_path", "path":str(target)}, [], 5, 6)
    assert mode == "confirm"


def test_powershell_credential_or_security_disable_patterns_are_blocked():
    assert validate_action({"type": "run_powershell", "command": "Invoke-Expression $x"}, [], 6, 5)[0] == "block"
    assert validate_action({"type": "run_powershell", "command": "Set-MpPreference -DisableRealtimeMonitoring $true"}, [], 6, 5)[0] == "block"
