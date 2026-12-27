"""Optional cache of validated AI plans (request text -> plan), never of results.

A hit only saves the AI round-trip: the cached plan still goes through the full policy check, is still
executed to get fresh output, and is dropped when the configuration it was made under changes
or when running it fails.
"""
from __future__ import annotations

import copy
import hashlib
import json
import os
import re
import time
from pathlib import Path

CACHE_VERSION = 1
PROMPT_VERSION = "0.7.3"           # bump when the system prompt or schema changes
MAX_ENTRIES = 400
TTL_SECONDS = 30 * 86400
CACHEABLE_TYPES = {"run_powershell", "open_path", "open_app", "open_url", "start_service", "stop_service",
                   "restart_service", "service_status", "windows_operation", "open_matching_file", "search_files",
                   "file_analytics", "app_control", "run_custom_command", "list_directory"}
# Requests that lean on earlier conversation cannot be replayed from text alone.
_ANAPHORA = re.compile(r"\b(it|its|that|this|those|them|these|they|previous|previously|again|same|above|below|"
                       r"first|second|third|last|other|another|next|before|earlier|there|here|him|her)\b|^\s*\d+\s*$", re.I)


def normalize_request(text: str) -> str:
    return re.sub(r"\s+", " ", (text or "").strip()).casefold()


def fingerprint(provider: str, model: str, roots: list[str], services: list[str], commands: list[str]) -> str:
    payload = json.dumps([CACHE_VERSION, PROMPT_VERSION, provider, model, sorted(roots), sorted(services), sorted(commands)])
    return hashlib.sha1(payload.encode("utf-8")).hexdigest()[:16]


def cacheable(text: str, plan: dict) -> bool:
    actions = plan.get("actions") or []
    if not actions or len(text) > 300 or _ANAPHORA.search(text):
        return False
    return all(a.get("type") in CACHEABLE_TYPES for a in actions)


class CommandCache:
    def __init__(self, path: Path, enabled: bool = True):
        self.path, self.enabled = Path(path), enabled
        self.entries: dict[str, dict] = {}
        self._load()

    def _load(self) -> None:
        try:
            raw = json.loads(self.path.read_text(encoding="utf-8"))
            if raw.get("version") == CACHE_VERSION and isinstance(raw.get("entries"), dict):
                self.entries = raw["entries"]
        except (OSError, ValueError, AttributeError):
            self.entries = {}

    def _save(self) -> None:
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            tmp = self.path.with_suffix(".tmp")
            tmp.write_text(json.dumps({"version": CACHE_VERSION, "entries": self.entries}, indent=1), encoding="utf-8")
            os.replace(tmp, self.path)
        except OSError:
            pass

    def get(self, text: str, fp: str) -> dict | None:
        if not self.enabled:
            return None
        entry = self.entries.get(normalize_request(text))
        if not entry:
            return None
        if entry.get("fp") != fp or time.time() - entry.get("created", 0) > TTL_SECONDS:
            self.invalidate(text)
            return None
        entry["hits"] = entry.get("hits", 0) + 1
        return copy.deepcopy(entry["plan"])

    def put(self, text: str, fp: str, plan: dict) -> None:
        if not self.enabled or not cacheable(text, plan):
            return
        clean = {"summary": plan.get("summary", ""), "actions": copy.deepcopy(plan.get("actions", [])),
                 "intent": plan.get("intent", "")}
        self.entries[normalize_request(text)] = {"fp": fp, "plan": clean, "created": time.time(), "hits": 0}
        if len(self.entries) > MAX_ENTRIES:
            oldest = sorted(self.entries, key=lambda k: self.entries[k].get("created", 0))[: len(self.entries) - MAX_ENTRIES]
            for key in oldest:
                self.entries.pop(key, None)
        self._save()

    def invalidate(self, text: str) -> None:
        if self.entries.pop(normalize_request(text), None) is not None:
            self._save()

    def clear(self) -> int:
        count = len(self.entries)
        self.entries = {}
        self._save()
        return count
