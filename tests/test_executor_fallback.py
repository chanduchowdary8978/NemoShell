from pathlib import Path
import json
from nemoshell.executor import ActionExecutor, CHOICE_PREFIX
from nemoshell.indexer import FileIndex


def test_search_falls_back_to_approved_folder_and_caches_result(tmp_path):
    root = tmp_path / "approved"
    root.mkdir()
    target = root / "rare-project-not-indexed.py"
    target.write_text("print('ok')")
    index = FileIndex(tmp_path / "cache.db")
    executor = ActionExecutor(index, [str(root)], 6, 5)
    result = executor.execute({"type": "search_files", "query": "rare-project-not-indexed", "limit": 5})
    assert result.startswith(CHOICE_PREFIX)
    payload = json.loads(result[len(CHOICE_PREFIX):])
    assert payload["choices"][0]["path"] == str(target)
    assert index.search("rare-project-not-indexed", roots=[str(root)])
