"""Request tracing: latency per stage, LLM call counting, and execution history.

One JSON line is appended per finished user request. The same file feeds the
History tab, the command bar's input history and the Diagnostics summary, so
there is a single store to keep small.
"""
from __future__ import annotations

import json
import logging
import logging.handlers
import re
import threading
import time
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

_MAX_FILE_BYTES = 1_000_000
_KEEP_LINES = 1000

_SECRET = re.compile(r"(sk-[A-Za-z0-9_\-]{8,}|AIza[0-9A-Za-z_\-]{20,}|nvapi-[A-Za-z0-9_\-]{8,}"
                     r"|gsk_[A-Za-z0-9]{8,}|Bearer\s+[A-Za-z0-9._\-]{8,}|x-api-key[:=]\s*\S+)", re.I)


def redact(text: str) -> str:
    return _SECRET.sub("[redacted]", str(text))


class _RedactFilter(logging.Filter):
    def filter(self, record: logging.LogRecord) -> bool:
        try:
            record.msg = redact(record.getMessage())
            record.args = ()
        except Exception:
            pass
        return True


def setup_logging(log_dir: Path) -> Path:
    """Rotating file log with API-key redaction. Safe to call more than once."""
    log_dir = Path(log_dir)
    log_dir.mkdir(parents=True, exist_ok=True)
    path = log_dir / "nemoshell.log"
    logger = logging.getLogger("nemoshell")
    if not any(isinstance(h, logging.handlers.RotatingFileHandler) for h in logger.handlers):
        handler = logging.handlers.RotatingFileHandler(path, maxBytes=500_000, backupCount=2, encoding="utf-8")
        handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s"))
        handler.addFilter(_RedactFilter())
        logger.addHandler(handler)
        logger.setLevel(logging.INFO)
    return path


@dataclass
class RequestTrace:
    text: str
    started: float = field(default_factory=time.perf_counter)
    route: str = "local"           # "local", "llm" or "cache"
    intent: str = ""
    classify_ms: float = 0.0
    llm_ms: float = 0.0
    llm_calls: int = 0
    exec_ms: float = 0.0
    steps: int = 0
    ok: bool | None = None
    message: str = ""

    def add_llm(self, ms: float) -> None:
        self.llm_calls += 1
        self.llm_ms += ms
        self.route = "llm"

    @property
    def total_ms(self) -> float:
        # Active latency. Time spent waiting for the user to confirm is excluded.
        return self.classify_ms + self.llm_ms + self.exec_ms

    def badge(self) -> str:
        kind = "AI" if self.llm_calls else ("cache" if self.route == "cache" else "local")
        total = self.total_ms
        return f"{kind} · {total:.0f} ms" if total < 1000 else f"{kind} · {total / 1000:.1f} s"


class Metrics:
    def __init__(self, path: Path | None = None):
        self.path = Path(path) if path else None
        self._lock = threading.Lock()
        self.requests = 0
        self.llm_requests = 0
        self.llm_calls = 0
        self._ms_total = 0.0
        self._trim()

    def _trim(self) -> None:
        if not self.path:
            return
        try:
            if self.path.exists() and self.path.stat().st_size > _MAX_FILE_BYTES:
                lines = self.path.read_text(encoding="utf-8", errors="replace").splitlines()[-_KEEP_LINES:]
                self.path.write_text("\n".join(lines) + "\n", encoding="utf-8")
        except OSError:
            pass

    def record(self, trace: RequestTrace) -> dict:
        entry = {
            "ts": datetime.now().isoformat(timespec="seconds"),
            "input": redact(trace.text)[:300],
            "route": trace.route, "intent": trace.intent,
            "ok": trace.ok, "message": redact(trace.message)[:300].replace("\n", " "),
            "llm_calls": trace.llm_calls, "steps": trace.steps,
            "classify_ms": round(trace.classify_ms, 1), "llm_ms": round(trace.llm_ms, 1),
            "exec_ms": round(trace.exec_ms, 1), "total_ms": round(trace.total_ms, 1),
        }
        with self._lock:
            self.requests += 1
            self.llm_calls += trace.llm_calls
            self.llm_requests += 1 if trace.llm_calls else 0
            self._ms_total += trace.total_ms
            if self.path:
                try:
                    self.path.parent.mkdir(parents=True, exist_ok=True)
                    with self.path.open("a", encoding="utf-8") as handle:
                        handle.write(json.dumps(entry, ensure_ascii=False) + "\n")
                except OSError:
                    pass
        return entry

    def recent(self, count: int = 200) -> list[dict]:
        if not self.path or not self.path.exists():
            return []
        rows: list[dict] = []
        try:
            for line in self.path.read_text(encoding="utf-8", errors="replace").splitlines()[-count:]:
                try:
                    value = json.loads(line)
                    if isinstance(value, dict):
                        rows.append(value)
                except json.JSONDecodeError:
                    continue
        except OSError:
            return []
        return rows

    def inputs(self, count: int = 100) -> list[str]:
        """Distinct previous inputs, most recent first."""
        seen: dict[str, None] = {}
        for row in reversed(self.recent(500)):
            text = str(row.get("input") or "").strip()
            if text and text not in seen:
                seen[text] = None
            if len(seen) >= count:
                break
        return list(seen)

    def summary(self) -> dict:
        rows = self.recent(1000)
        total = len(rows)
        llm = sum(1 for r in rows if r.get("llm_calls"))
        local_ms = [r.get("total_ms", 0) for r in rows if not r.get("llm_calls")]
        llm_ms = [r.get("total_ms", 0) for r in rows if r.get("llm_calls")]
        avg = lambda xs: round(sum(xs) / len(xs), 1) if xs else 0.0
        return {"requests": total, "llm_requests": llm, "local_requests": total - llm,
                "local_share_percent": round(100 * (total - llm) / total, 1) if total else 0.0,
                "avg_local_ms": avg(local_ms), "avg_llm_request_ms": avg(llm_ms),
                "session_requests": self.requests, "session_llm_calls": self.llm_calls}
