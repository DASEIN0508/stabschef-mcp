from __future__ import annotations

from dataclasses import dataclass, field


@dataclass
class CommandSpec:
    argv: list[str]
    stdin: str | None = None
    env: dict[str, str] = field(default_factory=dict)
    notes: list[str] = field(default_factory=list)
