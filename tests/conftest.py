import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest


@pytest.fixture(autouse=True)
def isolated_user_dirs(tmp_path_factory, monkeypatch):
    """Never touch the real per-user config/data (settings, commands, aliases, history).

    platformdirs ignores XDG_* variables on Windows, so each module's imported helper is replaced.
    """
    base = tmp_path_factory.mktemp("userdirs")
    for name in ("config", "applications", "commands", "security", "services"):
        mod = __import__(f"nemoshell.{name}", fromlist=["x"])
        if hasattr(mod, "user_config_dir"):
            monkeypatch.setattr(mod, "user_config_dir", lambda app, *a, **k: str(base / "config" / app))
        if hasattr(mod, "user_data_dir"):
            monkeypatch.setattr(mod, "user_data_dir", lambda app, *a, **k: str(base / "data" / app))
    return base
