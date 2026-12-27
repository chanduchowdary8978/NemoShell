from pathlib import Path
import pytest
from nemoshell import windows


def test_create_folder_operation(tmp_path):
    result = windows.windows_operation("create_folder", parent=str(tmp_path), name="AI Projects")
    assert (tmp_path / "AI Projects").is_dir()
    assert str(tmp_path / "AI Projects") in result


def test_create_folder_rejects_path_traversal(tmp_path):
    with pytest.raises(ValueError):
        windows.windows_operation("create_folder", parent=str(tmp_path), name="../outside")


def test_disk_space_returns_usage():
    result = windows.windows_operation("disk_space")
    assert "free=" in result and "total=" in result


def test_unknown_operation_rejected():
    with pytest.raises(ValueError):
        windows.windows_operation("arbitrary")


def test_copy_file_operation(tmp_path):
    source = tmp_path / "source.txt"
    source.write_text("hello")
    destination = tmp_path / "copy.txt"
    result = windows.windows_operation("copy_file", source=str(source), destination=str(destination))
    assert destination.read_text() == "hello"
    assert "Copied" in result


def test_move_file_operation(tmp_path):
    source = tmp_path / "source.txt"
    source.write_text("hello")
    destination = tmp_path / "moved.txt"
    windows.windows_operation("move_file", source=str(source), destination=str(destination))
    assert destination.read_text() == "hello"
    assert not source.exists()


def test_delete_path_operation(tmp_path):
    target = tmp_path / "delete.txt"
    target.write_text("remove")
    windows.windows_operation("delete_path", path=str(target))
    assert not target.exists()
