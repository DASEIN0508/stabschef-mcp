from __future__ import annotations

from . import claude_code, codex, dsh, opencode

ADAPTERS = {
    "codex": codex,
    "claude-code": claude_code,
    "dsh": dsh,
    "opencode": opencode,
}
