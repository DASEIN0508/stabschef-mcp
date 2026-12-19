from __future__ import annotations

import os
import re

from .base import CommandSpec

HOST = "opencode"
LABEL = "OpenCode (external CLI, reference)"

_SESSION_RE = re.compile(r'"sessionID"\s*:\s*"(ses_[^"]+)"')


def build_command(*, tier_id, resolved, task, workspace, prompt_file, output_file, run_id, prompt, local, tier_mcps=None, run_dir=None) -> CommandSpec:
    cfg = ((local.get("adapters") or {}).get("opencode") or {})
    cmd0 = cfg.get("command") or os.environ.get("STABSCHEF_OPENCODE_CMD") or "opencode"
    agents = cfg.get("agents") if isinstance(cfg.get("agents"), dict) else {}
    agent = str(agents.get(tier_id) or tier_id)
    argv: list[str] = [str(cmd0), "run", "--agent", agent, "--format", "json", "--title", f"[{run_id}/{task.get('id')}] {task.get('title', '')}"[:100]]
    model = resolved.get("model")
    effort = resolved.get("effort")
    if model:
        model_arg = str(model)
        if effort and "#" not in model_arg:
            model_arg = f"{model_arg}#{effort}"
        argv += ["--model", model_arg]
    for item in cfg.get("extra_args") or []:
        argv.append(str(item).replace("{model}", str(model or "")).replace("{effort}", str(effort or "")))
    argv.append(prompt)
    return CommandSpec(argv=argv, stdin=None, env={"STABSCHEF_TIER": tier_id, "STABSCHEF_RUN_ID": run_id}, notes=["OpenCode external CLI run"])


def parse_session_id(stdout: str) -> str | None:
    m = _SESSION_RE.search(stdout or "")
    return m.group(1) if m else None
