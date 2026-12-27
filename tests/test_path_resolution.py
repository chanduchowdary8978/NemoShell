from nemoshell.indexer import FileIndex


def test_resolve_relative_path_and_repeated_root_name(tmp_path):
    root = tmp_path / "Custom_Projects"
    target = root / "CPP" / "Theory" / "Concurrency.pdf"
    target.parent.mkdir(parents=True)
    target.write_text("placeholder")
    resolved = FileIndex.resolve_path_request("Custom_Projects/CPP/Theory/Concurrency.pdf", [str(root)])
    assert resolved == target.resolve()


def test_resolve_direct_absolute_path(tmp_path):
    target = tmp_path / "resume.pdf"
    target.write_text("resume")
    assert FileIndex.resolve_path_request(str(target), []) == target


def test_resolve_missing_path_returns_none(tmp_path):
    assert FileIndex.resolve_path_request("not-found/file.pdf", [str(tmp_path)]) is None
