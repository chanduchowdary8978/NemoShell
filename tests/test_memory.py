from nemoshell.memory import ConversationMemory, parse_choice_reply


def test_memory_persists_and_clears(tmp_path):
    path = tmp_path / "conversation.json"
    memory = ConversationMemory(path)
    memory.add("user", "open custom projects")
    memory.add("assistant", "Found two folders")
    loaded = ConversationMemory(path)
    assert loaded.context()[-1]["content"] == "Found two folders"
    loaded.clear()
    assert not path.exists()


def test_parse_numeric_and_ordinal_selection():
    assert parse_choice_reply("1", 3) == 0
    assert parse_choice_reply("open the second one", 3) == 1
    assert parse_choice_reply("choose 3rd", 3) == 2
    assert parse_choice_reply("4", 3) is None
    assert parse_choice_reply("open chrome", 3) is None


def test_parse_choice_does_not_confuse_ordinal_with_trailing_one():
    assert parse_choice_reply("open the second one", 3) == 1
    assert parse_choice_reply("please choose the third one", 3) == 2
    assert parse_choice_reply("show me 2 files", 3) is None
    assert parse_choice_reply("option 2", 3) == 1
