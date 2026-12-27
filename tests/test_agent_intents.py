from nemoshell.agent import Agent


def test_open_vscode_aliases_are_direct():
    for text in ("open vscode", "open code", "launch visual studio code", "start vs code"):
        plan = Agent._direct_plan(text)
        assert plan["actions"] == [{"type": "open_app", "app": "vscode"}]


def test_latest_python_searches_all_roots_without_clarification():
    plan = Agent._direct_plan("Find my latest Python files")
    assert plan["actions"][0]["type"] == "search_files"
    assert plan["actions"][0]["query"] == ".py"
    assert plan["actions"][0]["sort"] == "latest"


def test_latest_pdf_is_direct_search():
    plan = Agent._direct_plan("show my latest pdf files")
    assert plan["actions"][0]["query"] == ".pdf"


def test_find_project_is_direct_search():
    plan = Agent._direct_plan("Find files related to NemoShell")
    assert plan["actions"][0]["query"] == "nemoshell"


def test_non_deterministic_request_goes_to_llm():
    assert Agent._direct_plan("Can you organize my work for today?") is None


def test_open_website_in_brave_is_direct():
    plan = Agent._direct_plan("open youtube in brave")
    assert plan["actions"][0] == {"type": "open_url", "url": "https://www.youtube.com", "browser": "brave"}
    plan = Agent._direct_plan("opn google in brave")
    assert plan["actions"][0]["url"] == "https://www.google.com"


def test_open_resume_uses_file_search():
    plan = Agent._direct_plan("open resume of mine")
    assert plan["actions"][0]["type"] == "open_matching_file"
    assert plan["actions"][0]["query"] == "resume"


def test_unknown_named_service_returns_registration_guidance():
    plan = Agent._direct_plan("run the app called mediguide agent")
    assert plan["actions"][0]["type"] == "ask_user"
    assert "Service Registry" in plan["actions"][0]["question"]


def test_play_song_on_youtube_builds_search_url():
    plan = Agent._direct_plan("play thalivara alapara in youtube in brave")
    assert plan["actions"][0]["type"] == "open_url"
    assert plan["actions"][0]["browser"] == "brave"
    assert plan["actions"][0]["url"].startswith("https://www.youtube.com/results?search_query=")
    assert "thalivara" in plan["actions"][0]["url"]


def test_search_web_builds_google_search_url():
    plan = Agent._direct_plan("search web for python asyncio tutorial")
    assert plan["actions"][0]["url"].startswith("https://www.google.com/search?q=")


def test_file_manager_is_direct_windows_explorer_intent():
    plan = Agent._direct_plan("open file manager")
    assert plan["actions"] == [{"type": "open_app", "app": "explorer"}]


def test_open_named_certificate_uses_local_file_search():
    plan = Agent._direct_plan("open 10th certificate")
    assert plan["actions"][0]["type"] == "open_matching_file"
    assert plan["actions"][0]["query"] == "10th certificate"


def test_open_named_project_folder_is_intent_resolved_not_forced_to_file_search():
    # The planner now compares local application/game candidates with indexed
    # file/folder matches before choosing launch-vs-open semantics.
    assert Agent._direct_plan("open hpcideawork") is None


def test_task_manager_is_direct_windows_app():
    plan = Agent._direct_plan("open task manager")
    assert plan["actions"] == [{"type": "open_app", "app": "taskmgr"}]


def test_disk_space_is_local_readonly_operation():
    plan = Agent._direct_plan("check disk space")
    assert plan["actions"][0]["type"] == "windows_operation"
    assert plan["actions"][0]["operation"] == "disk_space"


def test_running_processes_is_local_readonly_operation():
    plan = Agent._direct_plan("show running processes")
    assert plan["actions"][0]["operation"] == "list_processes"


def test_create_folder_maps_to_explicit_operation():
    plan = Agent._direct_plan("create folder called ml projects on desktop")
    action = plan["actions"][0]
    assert action["type"] == "windows_operation"
    assert action["operation"] == "create_folder"
    assert action["name"] == "ml projects"


def test_explicit_powershell_requires_confirmation_action():
    plan = Agent._direct_plan("run powershell command: Get-Process")
    assert plan["actions"][0] == {"type": "run_powershell", "command": "Get-Process"}
