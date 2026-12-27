from __future__ import annotations

from pathlib import Path
from nemoshell.indexer import FileIndex, SKIP_DIRS


class FileWatcher:
    """Best-effort metadata watcher; failures never prevent the GUI from starting."""
    def __init__(self, index: FileIndex, roots: list[str]):
        self.index, self.roots = index, list(roots)
        self.observer = None

    def start(self) -> bool:
        if self.observer is not None:
            return True
        try:
            from watchdog.events import FileSystemEventHandler
            from watchdog.observers import Observer

            index = self.index
            class Handler(FileSystemEventHandler):
                @staticmethod
                def allowed(raw: str) -> bool:
                    try:
                        parts = {part.casefold() for part in Path(raw).parts}
                        return not bool(parts & SKIP_DIRS)
                    except Exception:
                        return False

                def on_created(self, event):
                    if self.allowed(event.src_path):
                        index.upsert_path(Path(event.src_path))

                def on_modified(self, event):
                    if not event.is_directory and self.allowed(event.src_path):
                        index.upsert_path(Path(event.src_path))

                def on_deleted(self, event):
                    index.delete_path(event.src_path)

                def on_moved(self, event):
                    index.delete_path(event.src_path)
                    if self.allowed(event.dest_path):
                        destination = Path(event.dest_path)
                        if event.is_directory:
                            # Re-index the moved subtree away from the GUI/event callback.
                            import threading
                            threading.Thread(target=index.index_roots, args=([str(destination)],), daemon=True).start()
                        else:
                            index.upsert_path(destination)

            observer = Observer()
            handler = Handler()
            for root in self.roots:
                if Path(root).is_dir():
                    observer.schedule(handler, root, recursive=True)
            observer.start()
            self.observer = observer
            return True
        except Exception:
            self.observer = None
            return False

    def stop(self) -> None:
        if self.observer is not None:
            self.observer.stop()
            self.observer.join(timeout=3)
            self.observer = None

    def restart(self, roots: list[str]) -> bool:
        self.stop()
        self.roots = list(roots)
        return self.start()
