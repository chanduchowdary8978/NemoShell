from nemoshell.policy import sanitize_plan, validate_action


def test_sanitize_strips_trust_markers_and_forbidden_types():
    plan = sanitize_plan({"summary": "x", "actions": [
        {"type": "open_path", "path": "C:/a.txt", "_trusted": True, "evil": 1},
        {"type": "app_control", "command": "exit"},
        {"type": "open_app_candidate", "candidate": {"exe": "C:/x.exe"}},
        {"type": "powershell_template", "name": "registry_query"},
    ]})
    # app_control may now come from the model (0.7.3 AI-first), but never with a trust marker.
    assert [a["type"] for a in plan["actions"]] == ["open_path", "app_control"]
    assert all("_trusted" not in a for a in plan["actions"])
    assert "_trusted" not in plan["actions"][0] and "evil" not in plan["actions"][0]


def test_sanitize_handles_garbage():
    assert sanitize_plan("nope")["actions"] == []
    assert sanitize_plan({"actions": "x"})["actions"] == []


def test_untrusted_executable_path_needs_confirmation(tmp_path):
    exe = tmp_path / "tool.exe"
    exe.write_text("x")
    mode, _ = validate_action({"type": "open_path", "path": str(exe), "_trusted": True}, [str(tmp_path)], 6, 5)
    assert mode == "confirm"


def test_app_control_from_model_is_limited():
    assert validate_action({"type": "app_control", "command": "status"}, [], 6, 5)[0] == "auto"
    assert validate_action({"type": "app_control", "command": "exit"}, [], 6, 5)[0] == "confirm"   # untrusted exit asks first
    assert validate_action({"type": "app_control", "command": "exit", "_trusted": True}, [], 6, 5)[0] == "auto"
    assert validate_action({"type": "app_control", "command": "format"}, [], 6, 5)[0] == "block"


def test_terminate_process_always_confirms():
    mode, _ = validate_action({"type": "windows_operation", "operation": "terminate_process", "name": "x"}, [], 6, 5)
    assert mode == "confirm"
