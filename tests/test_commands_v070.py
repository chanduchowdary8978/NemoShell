import json

from nemoshell.commands import CommandStore, CustomCommand, compile_command, validate_command


def test_store_roundtrip_and_backup_on_corruption(tmp_path):
    path = tmp_path / "commands.json"
    store = CommandStore(path)
    assert store.upsert(CustomCommand(name="dev", execution_type="app", target="vscode", aliases=["d"])) == []
    fresh = CommandStore(path)
    fresh.load()
    assert "dev" in fresh.commands
    path.write_text("{broken")
    again = CommandStore(path)
    again.load()
    assert again.commands == {} and again.load_error
    assert list(tmp_path.glob("commands.json*.bak")) or (tmp_path / "commands.json.bak").exists()


def test_powershell_placeholders_rejected():
    cmd = CustomCommand(name="bad", execution_type="powershell", target="Get-Item {x}", args=["x"])
    assert validate_command(cmd, {}, None)


def test_url_values_are_quoted():
    cmd = CustomCommand(name="g", execution_type="url", target="https://example.com/?q={query}", args=["query"])
    steps = compile_command(cmd, {"query": "a b&c=d"})
    assert "a+b%26c%3Dd" in steps[0]["url"]


def test_reserved_name_and_bad_name_rejected():
    assert validate_command(CustomCommand(name="exit", execution_type="app", target="x"), {}, None)
    assert validate_command(CustomCommand(name="bad name!", execution_type="app", target="x"), {}, None)


def test_match_rejects_extra_words_without_args(tmp_path):
    store = CommandStore(tmp_path / "c.json")
    store.commands["gpu"] = CustomCommand(name="gpu", execution_type="operation", target="gpu_info")
    assert store.match("gpu") is not None
    assert store.match("gpu is slow today") is None
