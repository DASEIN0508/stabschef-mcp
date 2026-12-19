from __future__ import annotations

from types import ModuleType

from . import claude_code, codex, dsh, minimax_code, opencode

ADAPTERS: dict[str, ModuleType] = {
    "opencode": opencode,
    "codex": codex,
    "claude-code": claude_code,
    "dsh": dsh,
    "minimax-code": minimax_code,
}


def get_adapter(host: str | None) -> ModuleType | None:
    return ADAPTERS.get((host or "").lower())


def adapter_ids() -> list[str]:
    return list(ADAPTERS)
