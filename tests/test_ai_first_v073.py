import asyncio
import json
import sys

import pytest

from nemoshell import cmdcache
from nemoshell.commands import CommandStore
from nemoshell.config import AppConfig
from nemoshell.engine import Engine
from nemoshell.executor import ActionExecutor
from nemoshell.indexer import FileIndex
from nemoshell.metrics import Metrics
from nemoshell.pwsh import PowerShellRunner


class FakeProvider:
    api_key = "test-key"

    def __init__(self, parsed=None, error=None):
        self.parsed = parsed or {"summary": "Top processes", "actions": [{
            "type": "run_powershell", "command": "Get-Process | Select-Object -First 3", "output_type": "table",
            "description": "Top processes"}]}
        self.error, self.calls, self.systems = error, 0, []

    async def complete(self, system, user):
        self.calls += 1
        self.systems.append(system)
        if self.error:
            raise self.error
        return type("R", (), {"parsed": self.parsed, "raw": json.dumps(self.parsed)})()


@pytest.fixture()
def make_engine(tmp_path):
    def build(provider=None, **cfg):
        config = AppConfig()
        config.indexed_roots = [str(tmp_path)]
        for k, v in cfg.items():
            setattr(config, k, v)
        engine = Engine(config, FileIndex(tmp_path / "i.db"), Metrics(None), commands=CommandStore(tmp_path / "commands.json"))
        engine.cache.path = tmp_path / "cache.json"
        if provider is not None:
            engine.agent.provider = provider
        return engine
    return build


def plan(engine, text):
    return asyncio.run(engine.plan(text, engine.new_trace(text)))


def test_simple_request_goes_to_the_ai_first_not_the_local_router(make_engine):
    provider = FakeProvider()
    p = plan(make_engine(provider), "cpu")      # the 0.7.0 router would have answered this locally
    assert provider.calls == 1 and p["route"] == "llm"
    action = p["actions"][0]
    assert action["type"] == "run_powershell" and action["output_type"] == "table" and action["description"]
    assert "AI-FIRST MODE" in provider.systems[0]


def test_ai_response_is_sanitized_before_use(make_engine):
    provider = FakeProvider({"summary": "x", "actions": [
        {"type": "run_powershell", "command": "Get-Date", "_trusted": True, "bogus": 1},
        {"type": "powershell_template", "name": "registry_query"},
        {"type": "open_app_candidate", "candidate": {"exe": "C:/evil.exe"}}]})
    p = plan(make_engine(provider), "what time is it")
    assert [a["type"] for a in p["actions"]] == ["run_powershell"]
    assert "_trusted" not in p["actions"][0] and "bogus" not in p["actions"][0]


def test_exact_path_is_marked_trusted_only_when_the_user_typed_it(make_engine):
    typed = r"C:\Projects\Notes\todo.txt"
    ok = plan(make_engine(FakeProvider({"summary": "", "actions": [{"type": "open_path", "path": typed}]})), f"open {typed}")
    assert ok["actions"][0]["_trusted"] is True
    invented = plan(make_engine(FakeProvider({"summary": "", "actions": [{"type": "open_path", "path": r"C:\Windows\evil.exe"}]})),
                    f"open {typed}")
    assert "_trusted" not in invented["actions"][0]


def test_custom_command_requested_by_the_ai_is_expanded_locally(make_engine):
    engine = make_engine(FakeProvider({"summary": "", "actions": [{"type": "run_custom_command", "name": "yt", "args": ["lofi beats"]}]}))
    engine.commands.path.write_text(json.dumps({"commands": [{"name": "yt", "execution_type": "url", "args": ["query"],
                                                              "target": "https://example.com/?q={query}"}]}))
    p = plan(engine, "yt lofi beats")
    assert p["actions"][0]["type"] == "open_url" and "lofi+beats" in p["actions"][0]["url"]
    assert engine.check(p["actions"][0], p)[0] == "auto"


def test_no_provider_falls_back_to_local_router_or_explains(make_engine):
    engine = make_engine()
    engine.agent.provider.api_key = ""
    local = plan(engine, "cpu")
    assert local["route"] == "local" and "No AI provider" in local["summary"]
    unknown = plan(engine, "write me a sonnet")
    assert unknown["actions"][0]["type"] == "ask_user" and "AI provider" in unknown["actions"][0]["question"]


def test_ai_failure_falls_back_after_consulting_it(make_engine):
    provider = FakeProvider(error=RuntimeError("network down"))
    engine = make_engine(provider)
    assert plan(engine, "cpu")["route"] == "local" and provider.calls == 1   # the AI was asked first
    with pytest.raises(RuntimeError):
        plan(engine, "write me a sonnet")


def test_local_first_mode_keeps_the_0_7_0_behaviour(make_engine):
    provider = FakeProvider()
    p = plan(make_engine(provider, routing_mode="local_first"), "cpu")
    assert provider.calls == 0 and p["route"] == "local"


def test_invalid_routing_mode_in_settings_is_repaired(tmp_path):
    from nemoshell import config as cm
    d = tmp_path / "cfg"
    d.mkdir()
    (d / "settings.json").write_text(json.dumps({"routing_mode": "nonsense"}))
    import types
    cm_dir = lambda *_a, **_k: str(d)
    orig = cm.user_config_dir
    cm.user_config_dir = cm_dir
    try:
        assert AppConfig.load().routing_mode == "ai_first"
    finally:
        cm.user_config_dir = orig


# ------------------------------------------------------------------ command cache
def run_ok(engine, text):
    p = plan(engine, text)
    trace = engine._last_trace = None
    return p


def test_validated_plan_is_cached_and_replayed_without_the_ai(make_engine):
    provider = FakeProvider()
    engine = make_engine(provider)
    trace = engine.new_trace("show top processes")
    asyncio.run(engine.plan("show top processes", trace))
    engine.finish(trace, True, "done")                    # executed successfully -> stored
    assert provider.calls == 1
    t2 = engine.new_trace("  Show   TOP processes ")
    p2 = asyncio.run(engine.plan("  Show   TOP processes ", t2))
    assert provider.calls == 1 and p2["route"] == "cache" and t2.route == "cache" and t2.badge().startswith("cache")
    assert engine.check(p2["actions"][0], p2)[0] == "auto"       # the cache does not bypass validation


def test_cached_dangerous_plan_still_needs_confirmation(make_engine):
    provider = FakeProvider({"summary": "", "actions": [{"type": "run_powershell", "command": "Remove-Item C:\\x -Recurse"}]})
    engine = make_engine(provider)
    t = engine.new_trace("clean x")
    asyncio.run(engine.plan("clean x", t))
    engine.finish(t, True, "done")
    p = plan(engine, "clean x")
    assert p["route"] == "cache" and engine.check(p["actions"][0], p)[0] == "confirm"


def test_failed_or_cancelled_requests_are_not_cached_and_bad_hits_are_dropped(make_engine):
    provider = FakeProvider()
    engine = make_engine(provider)
    t = engine.new_trace("list procs")
    asyncio.run(engine.plan("list procs", t))
    engine.finish(t, False, "failed")
    assert not engine.cache.entries
    t = engine.new_trace("list procs")
    asyncio.run(engine.plan("list procs", t))
    engine.finish(t, True, "ok")
    t3 = engine.new_trace("list procs")
    asyncio.run(engine.plan("list procs", t3))
    assert t3.route == "cache"
    engine.finish(t3, False, "the cached command failed")          # replay failed -> mapping removed
    assert not engine.cache.entries
    plan(engine, "list procs")
    assert provider.calls == 3                                      # the AI is consulted again


def test_cache_is_invalidated_when_configuration_changes(make_engine):
    provider = FakeProvider()
    engine = make_engine(provider)
    t = engine.new_trace("show procs")
    asyncio.run(engine.plan("show procs", t))
    engine.finish(t, True, "ok")
    engine.config.provider.model = "another-model"
    assert plan(engine, "show procs")["route"] == "llm" and provider.calls == 2
    engine2 = make_engine(provider)
    t = engine2.new_trace("show disks")
    asyncio.run(engine2.plan("show disks", t))
    engine2.finish(t, True, "ok")
    engine2.config.indexed_roots = ["Z:\\other"]
    assert plan(engine2, "show disks")["route"] == "llm"


def test_context_dependent_and_non_executable_plans_are_never_cached(make_engine):
    engine = make_engine(FakeProvider())
    t = engine.new_trace("kill the first one")
    asyncio.run(engine.plan("kill the first one", t))
    engine.finish(t, True, "ok")
    assert not engine.cache.entries
    ask = make_engine(FakeProvider({"summary": "", "actions": [{"type": "ask_user", "question": "which?"}]}))
    t = ask.new_trace("do thing")
    asyncio.run(ask.plan("do thing", t))
    ask.finish(t, True, "ok")
    assert not ask.cache.entries


def test_cache_can_be_disabled_and_cleared_and_stores_no_output(make_engine, tmp_path):
    provider = FakeProvider()
    engine = make_engine(provider, command_cache_enabled=False)
    t = engine.new_trace("show procs")
    asyncio.run(engine.plan("show procs", t))
    engine.finish(t, True, "SECRET OUTPUT 12345")
    assert not engine.cache.entries
    engine.config.command_cache_enabled = True
    t = engine.new_trace("show procs")
    asyncio.run(engine.plan("show procs", t))
    engine.finish(t, True, "SECRET OUTPUT 12345")
    assert "SECRET OUTPUT" not in (tmp_path / "cache.json").read_text()
    assert engine.cache.clear() == 1 and not engine.cache.entries


def test_cache_survives_restart_and_ignores_corrupt_files(tmp_path):
    path = tmp_path / "c.json"
    c = cmdcache.CommandCache(path)
    c.put("show procs", "fp1", {"summary": "s", "actions": [{"type": "run_powershell", "command": "Get-Process"}]})
    assert cmdcache.CommandCache(path).get("show procs", "fp1")["actions"][0]["command"] == "Get-Process"
    assert cmdcache.CommandCache(path).get("show procs", "other-fp") is None
    path.write_text("{broken")
    assert cmdcache.CommandCache(path).entries == {}


# ------------------------------------------------------------------ executor integration
def exec_with_python(tmp_path):
    ex = ActionExecutor(FileIndex(tmp_path / "x.db"), [str(tmp_path)], 6, 5)
    ex.ps_runner = PowerShellRunner(argv_factory=lambda script: [sys.executable, script], wrap=False)
    return ex


def test_executor_runs_command_and_reports_real_output(tmp_path):
    ex = exec_with_python(tmp_path)
    r = ex.run({"type": "run_powershell", "command": "print('hello from windows')", "output_type": "text"})
    assert r.success and "hello from windows" in r.message and "exit code 0" in r.message
    assert r.data["stdout"].strip() == "hello from windows" and r.data["exit_code"] == 0


def test_executor_reports_stderr_exit_code_and_failure_accurately(tmp_path):
    ex = exec_with_python(tmp_path)
    r = ex.run({"type": "run_powershell", "command": "import sys\nsys.stderr.write('bad thing')\nsys.exit(4)"})
    assert not r.success and "bad thing" in r.message and "exit code 4" in (r.error or "") and r.data["exit_code"] == 4


def test_executor_partial_output_with_errors_is_success_with_warning(tmp_path):
    ex = exec_with_python(tmp_path)
    r = ex.run({"type": "run_powershell", "command": "import sys\nprint('partial')\nsys.stderr.write('access denied')\nsys.exit(1)"})
    assert r.success and r.warnings and "partial" in r.message and "access denied" in r.message


def test_executor_timeout_and_cancellation(tmp_path):
    import threading
    ex = exec_with_python(tmp_path)
    t = ex.run({"type": "run_powershell", "command": "import time\ntime.sleep(60)", "timeout_seconds": 1})
    assert not t.success and t.data["timed_out"]
    threading.Timer(0.4, ex.cancel).start()
    c = ex.run({"type": "run_powershell", "command": "import time\ntime.sleep(60)", "timeout_seconds": 60})
    assert not c.success and c.data["cancelled"]


def test_executor_refuses_blocked_commands_even_if_validation_was_skipped(tmp_path):
    r = exec_with_python(tmp_path).run({"type": "run_powershell", "command": "Invoke-Expression 'x'"})
    assert not r.success and "will not execute" in r.message


def test_file_search_output_becomes_verified_matrix_payload(tmp_path):
    for i in range(7):
        (tmp_path / f"m{i}.py").write_text("x" * i)
    ex = exec_with_python(tmp_path)
    cmd = f"import pathlib\nfor p in sorted(pathlib.Path(r'{tmp_path}').glob('*.py')): print(p)\nprint('not a path')"
    r = ex.run({"type": "run_powershell", "command": cmd, "output_type": "files", "description": "python files"})
    assert r.success and r.data["mode"] == "search_results" and len(r.data["choices"]) == 7 and not r.data["auto_open"]
    assert r.data["choices"][3]["size"] == 3 and r.data["note"]           # size from the filesystem; junk line ignored
    one = ex.run({"type": "run_powershell", "output_type": "files", "open_single": True,
                  "command": f"print(r'{tmp_path / 'm1.py'}')"})
    assert one.data["auto_open"] is True
    none = ex.run({"type": "run_powershell", "output_type": "files", "command": "print('C:/nope/missing.py')"})
    assert none.success and "no existing files" in none.message


def test_large_result_sets_are_not_truncated_to_30(tmp_path):
    base = tmp_path / "big"
    base.mkdir()
    for i in range(1200):
        (base / f"f{i}.py").write_text("")
    r = exec_with_python(tmp_path).run({"type": "run_powershell", "output_type": "files",
                                        "command": f"import os\nfor n in os.listdir(r'{base}'): print(os.path.join(r'{base}', n))"})
    assert len(r.data["choices"]) == 1200


# ------------------------------------------------------------------ exact file opening
def test_exact_path_opens_exactly_that_file(tmp_path, monkeypatch):
    from nemoshell import windows
    opened = []
    monkeypatch.setattr(windows, "open_path", lambda p: opened.append(p))
    (tmp_path / "report.txt").write_text("x")
    (tmp_path / "report.txt.bak").write_text("x")
    (tmp_path / "report 2.txt").write_text("x")
    ex = ActionExecutor(FileIndex(tmp_path / "x.db"), [str(tmp_path)], 6, 5)
    ok = ex.run({"type": "open_path", "path": str(tmp_path / "report.txt")})
    assert ok.success and opened == [str(tmp_path / "report.txt")]
    opened.clear()
    missing = ex.run({"type": "open_path", "path": str(tmp_path / "report.tx")})
    assert not missing.success and opened == []              # never substitutes a similarly named file
