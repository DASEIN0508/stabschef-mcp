from __future__ import annotations

"""Claude Code native same-agent dispatch order builder (best-effort, unverified).

Claude Code's built-in subagent tool (Agent, historically Task) accepts
subagent_type / description / prompt and a model override. Per-subagent effort
control is not confirmed for this version, so that limitation is put in notes.
"""

HOST = "claude-code"
LABEL = "Claude Code"
NATIVE_TOOL = "Agent"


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
        "subagent_type": tier_id,
        "description": f"[{run_id}/{task['id']}] {task.get('title', '')}"[:100],
        "prompt": prompt,
    }
    if model:
        params["model"] = str(model)
    notes = [
        "在同一个 Claude Code 里调用原生子代理工具（新版叫 Agent，旧版叫 Task；用当前会话里实际有的那个）。",
        "Claude Code 原生子代理未实机验证；按子任务传 effort 目前未确认，必要时应把强度要求写进 prompt。",
        "如需档位工具白名单，需要在 .claude/agents/ 下定义同名子代理（未随本仓库提供实机验证版本）。",
    ]
    return {"host": HOST, "tool": NATIVE_TOOL, "params": params, "notes": notes}
