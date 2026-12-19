from __future__ import annotations

import json
import os
import re
from typing import Any

from .base import CommandSpec

HOST = "codex"
LABEL = "Codex (external CLI)"

DEFAULT_SANDBOX = {
    "vernunft": "read-only",
    "anschauung": "read-only",
    "tat": "workspace-write",
    "technik": "workspace-write",
    "dasein": "danger-full-access",
}

_KEY_RE = re.compile(r'"(?:thread_id|threadId|session_id|sessionId|conversation_id)"\s*:\s*"([^"]+)"')


def build_command(*, tier_id, resolved, task, workspace, prompt_file, output_file, run_id, prompt, local, tier_mcps=None, run_dir=None) -> CommandSpec:
    cfg = ((local.get("adapters") or {}).get("codex") or {})
    cmd0 = cfg.get("command") or os.environ.get("STABSCHEF_CODEX_CMD") or "codex"
    argv: list[str] = [str(cmd0), "exec", "--json", "--skip-git-repo-check", "-C", str(workspace), "-o", str(output_file)]
    model = resolved.get("model")
    effort = resolved.get("effort")
    if model:
        argv += ["-m", str(model)]
    if effort:
        argv += ["-c", f"model_reasoning_effort={effort}"]
    sandbox_map = cfg.get("sandbox") if isinstance(cfg.get("sandbox"), dict) else {}
    sandbox = str(sandbox_map.get(tier_id) or DEFAULT_SANDBOX.get(tier_id, "read-only"))
    argv += ["-s", sandbox]
    for item in cfg.get("extra_args") or []:
        argv.append(str(item).replace("{model}", str(model or "")).replace("{effort}", str(effort or "")))
    argv.append("-")
    return CommandSpec(
        argv=argv,
        stdin=prompt,
        env={"STABSCHEF_TIER": tier_id, "STABSCHEF_RUN_ID": run_id},
        notes=[f"Codex external CLI: sandbox={sandbox}; prompt via stdin '-'"],
    )


def parse_session_id(stdout: str) -> str | None:
    for line in (stdout or "").splitlines():
        line = line.strip()
        if not line.startswith("{"):
            continue
        try:
            obj = json.loads(line)
        except Exception:
            continue
        if isinstance(obj, dict):
            for k in ("thread_id", "threadId", "session_id", "sessionId", "conversation_id"):
                v = obj.get(k)
                if isinstance(v, str) and v.strip():
                    return v.strip()
    m = _KEY_RE.search(stdout or "")
    return m.group(1) if m else None
