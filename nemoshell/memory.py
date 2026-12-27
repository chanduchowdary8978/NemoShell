from __future__ import annotations

import json
import os
import tempfile
from datetime import datetime, timezone
from pathlib import Path


class ConversationMemory:
    """Small, local-only rolling context store. Never stores provider credentials."""

    def __init__(self, path: Path, max_items: int = 48):
        self.path = Path(path)
        self.max_items = max(8, min(int(max_items), 120))
        self.items: list[dict[str, str]] = []
        self.load()

    def load(self) -> None:
        try:
            raw = json.loads(self.path.read_text(encoding="utf-8"))
            values = raw.get("items", []) if isinstance(raw, dict) else []
            self.items = [
                {"role": str(x.get("role", "user"))[:16],
                 "content": str(x.get("content", ""))[:3000],
                 "time": str(x.get("time", ""))[:40]}
                for x in values if isinstance(x, dict) and x.get("content")
            ][-self.max_items:]
        except (OSError, json.JSONDecodeError, TypeError):
            self.items = []

    def add(self, role: str, content: str) -> None:
        self.items.append({
            "role": str(role)[:16],
            "content": str(content)[:3000],
            "time": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        })
        self.items = self.items[-self.max_items:]
        self.save()

    def save(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        payload = json.dumps({"version": 1, "items": self.items}, ensure_ascii=False, indent=2)
        fd, temporary = tempfile.mkstemp(prefix="nemoshell-memory-", suffix=".tmp", dir=str(self.path.parent))
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as handle:
                handle.write(payload)
            os.replace(temporary, self.path)
        finally:
            try:
                os.unlink(temporary)
            except OSError:
                pass

    def clear(self) -> None:
        self.items.clear()
        try:
            self.path.unlink()
        except FileNotFoundError:
            pass

    def context(self, limit: int = 8) -> list[dict[str, str]]:
        return [{"role": x["role"], "content": x["content"]} for x in self.items[-limit:]]


def parse_choice_reply(text: str, count: int) -> int | None:
    """Convert a clear numeric/ordinal reply into a zero-based choice index."""
    import re

    value = re.sub(r"\s+", " ", str(text or "").strip().casefold())
    if not value or count <= 0:
        return None

    ordinal_words = {
        "first": 1, "second": 2, "third": 3, "fourth": 4, "fifth": 5,
        "sixth": 6, "seventh": 7, "eighth": 8, "ninth": 9, "tenth": 10,
    }
    for word, number in ordinal_words.items():
        if re.search(rf"\b{word}\b", value):
            return number - 1 if number <= count else None

    # Only interpret numbers when the whole reply is a selection. Avoid treating
    # unrelated messages like "show me 2 files" as a selection of result 2.
    numeric = re.fullmatch(
        r"(?:(?:open|select|choose|pick)\s+)?(?:(?:the|option|number)\s+)?"
        r"(\d{1,2})(?:st|nd|rd|th)?(?:\s+one)?(?:\s+please)?[.!]?",
        value,
    )
    if numeric:
        number = int(numeric.group(1))
        return number - 1 if 1 <= number <= count else None

    if value in {"one", "the one", "first one", "option one"}:
        return 0
    return None
