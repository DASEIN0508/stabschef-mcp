from __future__ import annotations

"""OpenCode native same-agent dispatch order builder.

Verified against an actual OpenCode V2 subagent tool call: its input object has
{agent, description, model, prompt}. The child session stays inside the same
OpenCode runtime — only the model/effort differs. The tier agent files
(adapters/opencode/agents/<tier>.md) provide the per-tier tool whitelist.
"""

HOST = "opencode"
LABEL = "OpenCode"
NATIVE_TOOL = "subagent"


def build_order(
    *,
    tier_id: str,
    resolved: dict,
    task: dict,
    prompt: str,
    run_id: str,
    output_rel: str,
    output_abs: str,
    workspace: str,
    local: dict,
) -> dict:
    model = resolved.get("model")
    effort = resolved.get("effort")
    params: dict = {
        "agent": tier_id,
        "description": f"[{run_id}/{task['id']}] {task.get('title', '')}"[:100],
    }
    if model:
        params["model"] = f"{model}#{effort}" if effort and "#" not in str(model) else str(model)
    params["prompt"] = prompt
    return {
        "host": HOST,
        "tool": NATIVE_TOOL,
        "params": params,
        "notes": [
            "在同一个 OpenCode 里调用原生 subagent 工具（不要启动外部 CLI）。",
            f"先确认 .opencode/agents/{tier_id}.md（或全局 agents 目录）已安装；description 会显示在子会话标题。",
        ],
    }
