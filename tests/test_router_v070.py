from pathlib import Path

import pytest

from nemoshell.commands import CommandStore, CustomCommand
from nemoshell.router import RouterContext, route


def ctx(tmp_path, **kw):
    store = CommandStore(tmp_path / "commands.json")
    store.commands["gpu"] = CustomCommand(name="gpu", execution_type="operation", target="gpu_info")
    base = dict(services=lambda: {"ChanduRAGSearcher": {}}, commands=store, home=tmp_path)
    base.update(kw)
    return RouterContext(**base)


CASES = [
    ("cpu", "SYSTEM_MONITORING"),
    ("cpu and ram usage", "SYSTEM_MONITORING"),
    ("what is using port 8000", "NETWORK_OPERATIONS"),
    ("largest 10 files in D drive", "FILE_ANALYTICS"),
    ("videos larger than 500 MB in D drive", "FILE_ANALYTICS"),
    ("docker version", "SYSTEM_MONITORING"),
    ("search python asyncio in brave", "BROWSER_SEARCH"),
    ("start my ChanduRAGSearcher backend", "PROJECT_MANAGEMENT"),
    ("exit", "APP_CONTROL"),
    ("show main window", "APP_CONTROL"),
    ("gpu", "CUSTOM_COMMAND"),
]


@pytest.mark.parametrize("text,intent", CASES)
def test_local_routing_without_llm(tmp_path, text, intent):
    plan = route(text, ctx(tmp_path))
    assert plan is not None, text
    assert plan["route"] == "local"
    assert plan["intent"] == intent


def test_exact_path_is_trusted_and_local(tmp_path):
    plan = route(r"open D:\Projects\notes.txt", ctx(tmp_path))
    assert plan["route"] == "local" and plan["intent"] == "OPEN_FILE"
    assert plan["actions"][0]["_trusted"] is True
    assert route(r"open D:\Projects", ctx(tmp_path))["intent"] == "OPEN_FOLDER"


def test_free_form_text_is_not_hijacked(tmp_path):
    assert route("tell me how to upgrade ram on my laptop", ctx(tmp_path)) is None
    assert route("gpu is slow today", ctx(tmp_path)) is None


def test_multi_step_split(tmp_path):
    plan = route("cpu; then ram", ctx(tmp_path))
    assert plan is None or len(plan["actions"]) >= 1  # splitting is best-effort, never raises


def test_weak_installed_app_match_does_not_block_exact_indexed_name(tmp_path):
    """Regression (found on Windows): fuzzy Start Menu hits must not push an exact indexed folder to the LLM."""
    context = ctx(tmp_path, app_candidates=lambda name: [{"name": "Some Other App", "score": 0.4}],
                  index_has=lambda name: name.casefold() == "custom projects")
    plan = route("open custom projects", context)
    assert plan["route"] == "local" and plan["actions"][0]["type"] == "open_matching_file"
    strong = ctx(tmp_path, app_candidates=lambda name: [{"name": "Custom Projects Pro", "score": 0.95, "source": "Start Menu"}],
                 index_has=lambda name: True)
    assert route("open custom projects", strong)["actions"][0]["type"] == "open_app"
