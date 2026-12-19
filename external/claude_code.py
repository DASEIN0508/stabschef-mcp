from __future__ import annotations

import json
import os
import re

from .base import CommandSpec

HOST = "claude-code"
LABEL = "Claude Code (external CLI)"

DEFAULT_TOOLS = {
    "vernunft": "",
    "anschauung": "Read,Glob,Grep",
    "tat": "Read,Glob,Grep,Edit,Write,Bash",
    "technik": "default",
    "dasein": "default",
}
DEFAULT_PERMISSION_MODE = {
    "vernunft": "dontAsk",
    "anschauung": "dontAsk",
    "tat": "bypassPermissions",
    "technik": "bypassPermissions",
    "dasein": "bypassPermissions",
}
_SESSION_RE = re.compile(r'"session_id"\s*:\s*"([^"]+)"')


def build_command(*, tier_id, resolved, task, workspace, prompt_file, output_file, run_id, prompt, local, tier_mcps=None, run_dir=None) -> CommandSpec:
    cfg = ((local.get("adapters") or {}).get("claude-code") or {})
    cmd0 = cfg.get("command") or os.environ.get("STABSCHEF_CLAUDE_CMD") or "claude"
    argv: list[str] = [str(cmd0), "-p", "--output-format", "json"]
    model = resolved.get("model")
    effort = resolved.get("effort")
    if model:
        argv += ["--model", str(model)]
    if effort:
        argv += ["--effort", str(effort)]
    tools_map = cfg.get("tools") if isinstance(cfg.get("tools"), dict) else {}
    tools = tools_map.get(tier_id, DEFAULT_TOOLS.get(tier_id, "default"))
    argv += ["--tools", str(tools)]
    mode_map = cfg.get("permission_mode") if isinstance(cfg.get("permission_mode"), dict) else {}
    mode = mode_map.get(tier_id, DEFAULT_PERMISSION_MODE.get(tier_id, "dontAsk"))
    argv += ["--permission-mode", str(mode)]
    argv += ["--name", f"[{run_id}/{task.get('id')}] {task.get('title', '')}"[:100]]
    mcps = list(tier_mcps or [])
    raw_defs = cfg.get("mcp_definitions") if isinstance(cfg.get("mcp_definitions"), dict) else {}
    if mcps:
        selected = {k: raw_defs[k] for k in mcps if k in raw_defs}
        if selected:
            argv += ["--mcp-config", json.dumps({"mcpServers": selected}, ensure_ascii=False), "--strict-mcp-config"]
    else:
        argv += ["--strict-mcp-config"]
    for item in cfg.get("extra_args") or []:
        argv.append(str(item).replace("{model}", str(model or "")).replace("{effort}", str(effort or "")))
    return CommandSpec(argv=argv, stdin=prompt, env={"STABSCHEF_TIER": tier_id, "STABSCHEF_RUN_ID": run_id}, notes=[f"Claude Code external CLI: tools={tools!r}, permission-mode={mode}"])


def parse_session_id(stdout: str) -> str | None:
    text = (stdout or "").strip()
    try:
        obj = json.loads(text)
        if isinstance(obj, dict):
            for k in ("session_id", "sessionId", "uuid"):
                v = obj.get(k)
                if isinstance(v, str) and v.strip():
                    return v.strip()
    except Exception:
        pass
    m = _SESSION_RE.search(text)
    return m.group(1) if m else None
