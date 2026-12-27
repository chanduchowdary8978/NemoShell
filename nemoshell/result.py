from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Any


@dataclass
class CapabilityResult:
    """Uniform return value for every capability the engine executes."""

    success: bool
    message: str
    data: Any = None
    error: str | None = None
    duration_ms: float = 0.0
    verified: bool | None = None  # None means the outcome cannot be checked from here
    warnings: list[str] = field(default_factory=list)

    @classmethod
    def ok(cls, message: str, data: Any = None, verified: bool | None = None,
           warnings: list[str] | None = None) -> "CapabilityResult":
        return cls(True, message, data, None, 0.0, verified, list(warnings or []))

    @classmethod
    def fail(cls, error: str, message: str | None = None) -> "CapabilityResult":
        return cls(False, message or error, None, error, 0.0, False, [])

    def to_dict(self) -> dict:
        return asdict(self)
