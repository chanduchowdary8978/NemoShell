from nemoshell.policy import validate_action

def test_readonly_auto():
    assert validate_action({"type":"search_files","query":"foo"}, [], 6, 5)[0] == "auto"

def test_close_requires_confirmation():
    assert validate_action({"type":"close_app","target":"Code"}, [], 6, 5)[0] == "confirm"

def test_invalid_grid_clarifies():
    assert validate_action({"type":"arrange_window","target":"Code","row":9,"column":1}, [], 6, 5)[0] == "clarify"

def test_unknown_action_blocked():
    assert validate_action({"type":"execute_shell","command":"whoami"}, [], 6, 5)[0] == "block"
