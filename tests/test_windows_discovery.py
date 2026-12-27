from nemoshell.windows import APP_ALIASES, discover_app


def test_alias_normalization():
    assert APP_ALIASES["code"] == "vscode"
    assert APP_ALIASES["visual studio code"] == "vscode"
    assert APP_ALIASES["google chrome"] == "chrome"


def test_unknown_app_does_not_raise():
    assert discover_app("definitely-not-a-real-app-xyz") is None
