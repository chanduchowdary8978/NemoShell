import asyncio
from pathlib import Path

from nemoshell.agent import Agent
from nemoshell.indexer import FileIndex


class FakeProvider:
    def __init__(self, parsed=None):
        self.parsed = parsed or {"summary": "planned", "actions": [{"type": "run_powershell", "command": "Get-ComputerInfo"}]}
        self.last_system = ""
        self.last_user = ""
    async def complete(self, system, user):
        self.last_system = system
        self.last_user = user
        return type("Result", (), {"parsed": self.parsed, "raw": "{}"})()


def make_agent(tmp_path, provider=None):
    index = FileIndex(tmp_path / "index.db")
    return Agent(provider or FakeProvider(), index, [str(tmp_path)], 6, 5, tmp_path / "memory.json")


def test_open_relative_path_becomes_exact_path_action():
    plan = Agent._direct_plan("open Custom_Projects/CPP/Theory/Concurrency.pdf")
    assert plan["actions"][0] == {"type": "open_relative_path", "path": "Custom_Projects/CPP/Theory/Concurrency.pdf"}


def test_open_certificate_is_file_search_not_app_launch():
    plan = Agent._direct_plan("open my 10th certificate")
    assert plan["actions"][0]["type"] == "open_matching_file"
    assert plan["actions"][0]["kind"] == "file"


def test_unknown_open_entity_is_not_forced_to_file_search():
    assert Agent._direct_plan("open GTA V") is None
    assert Agent._direct_plan("open custom projects") is None


def test_installed_game_candidate_can_route_to_app_launch(monkeypatch, tmp_path):
    import nemoshell.agent as module
    monkeypatch.setattr(module, "installed_application_candidates", lambda name, limit=8: [
        {"name": "Grand Theft Auto V Legacy", "score": 1.0, "source": "Steam library"}
    ])
    agent = make_agent(tmp_path)
    plan = asyncio.run(agent.plan("open GTA V"))
    assert plan["actions"] == [{"type": "open_app", "app": "GTA V"}]


def test_planner_context_contains_indexed_candidates_and_recent_history(tmp_path):
    provider = FakeProvider()
    agent = make_agent(tmp_path, provider)
    folder = tmp_path / "Custom_Projects"
    folder.mkdir()
    agent.index.upsert_path(folder)
    agent.memory.add("user", "I mean the folder")
    agent.history = agent.memory.context(24)
    # "open custom projects" now resolves locally (exact indexed name); use a request that needs the model.
    asyncio.run(agent.plan("tidy up my custom projects"))
    assert "Custom_Projects" in provider.last_user
    assert "recent_conversation" in provider.last_user
    assert "I mean the folder" in provider.last_user


def test_planner_can_use_powershell_fallback_for_untyped_windows_task(tmp_path):
    provider = FakeProvider({"summary": "Checking the Windows event log", "actions": [
        {"type": "run_powershell", "command": "Get-WinEvent -LogName System -MaxEvents 20 | Select-Object TimeCreated,Id,LevelDisplayName,Message"}
    ]})
    agent = make_agent(tmp_path, provider)
    plan = asyncio.run(agent.plan("show windows firewall rules that block inbound traffic"))
    assert plan["actions"][0]["type"] == "run_powershell"
    assert "run_powershell" in provider.last_system


def test_game_open_is_described_as_launch_not_file_search(tmp_path):
    provider = FakeProvider({"summary": "Launching GTA V", "actions": [{"type": "open_app", "app": "GTA V"}]})
    agent = make_agent(tmp_path, provider)
    plan = asyncio.run(agent.plan("open GTA V"))
    assert plan["actions"][0]["type"] == "open_app"
    assert "Application/game/IDE/browser/player requests" in provider.last_system
    assert "Do not convert an app/game into a file search" in provider.last_system


def test_start_game_is_not_mistaken_for_unregistered_backend(monkeypatch):
    import nemoshell.agent as module
    monkeypatch.setattr(module, "load_services", lambda: {})
    assert Agent._direct_plan("start GTA V") is None
    plan = Agent._direct_plan("run the app called Mediguide Agent")
    assert plan["actions"][0]["type"] == "ask_user"


def test_exact_indexed_name_opens_locally_without_llm(tmp_path):
    provider = FakeProvider()
    agent = make_agent(tmp_path, provider)
    folder = tmp_path / "Custom_Projects"
    folder.mkdir()
    agent.index.upsert_path(folder)
    plan = asyncio.run(agent.plan("open custom projects"))
    assert plan["route"] == "local"
    assert plan["actions"][0]["type"] == "open_matching_file"
    assert provider.last_user == ""


def test_event_log_request_uses_fixed_template_not_llm(tmp_path):
    provider = FakeProvider()
    agent = make_agent(tmp_path, provider)
    plan = asyncio.run(agent.plan("show recent system event log errors"))
    assert plan["actions"][0]["type"] == "powershell_template"
    assert provider.last_user == ""
