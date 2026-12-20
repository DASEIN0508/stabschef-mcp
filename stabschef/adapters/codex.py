from __future__ import annotations

"""Codex native same-agent dispatch order builder.

Uses Codex's own multi-agent `spawn_agent` tool from inside the current Codex
session. Live-verified on codex-cli 0.174.0-alpha.17 (2026-12-19) with the
DeepSeek provider: parent deepseek-flash#low spawned a child with
model="deepseek-v4-pro", reasoning_effort="low" and the child answered.

Known quirk of this alpha build: with `fork_turns="none"` the child session
received only the environment message (no task text) and greeted instead of
working; with `fork_turns="all"` the task worked. So the order currently uses
`fork_turns: "all"` (child inherits parent history → higher fixed cost than a
fresh child; revisit when a newer Codex fixes `"none"`).
"""

HOST = "codex"
LABEL = "Codex"
NATIVE_TOOL = "spawn_agent"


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
    cfg = (local.get("adapters") or {}).get("codex", {})
    fork = cfg.get("fork_turns", "all")
    if fork not in ("all", "none"):
        raise ValueError("fork_turns 只能是 all 或 none，请先核对宿主能力")
    params: dict = {"message": prompt, "fork_turns": fork}
    if model:
        params["model"] = str(model)
    if effort:
        params["reasoning_effort"] = str(effort)
    notes = [
        f"当前请求 fork_turns={fork}。仅在宿主明确支持该组合时调用 spawn_agent。",
        "若继承父会话会忽略模型或强度，请停止派单并重新规划。不要隐式降级。",
        "旧版 alpha 的独立会话曾缺失任务文字，请核对实际消息和模型。",
    ]
    return {"host": HOST, "tool": NATIVE_TOOL, "params": params, "notes": notes}
