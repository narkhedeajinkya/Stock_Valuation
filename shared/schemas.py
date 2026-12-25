"""Schemas shared between modules (README section 3)."""
from __future__ import annotations

from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from typing import Any, Optional


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


@dataclass
class ModuleResult:
    """Common result envelope (README 3.2)."""
    module_id: str
    status: str  # completed, partial, failed, skipped
    data: dict[str, Any] = field(default_factory=dict)
    warnings: list[str] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)
    input_coverage: dict[str, Any] = field(default_factory=dict)
    execution_metadata: dict[str, Optional[str]] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)
