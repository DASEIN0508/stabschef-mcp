from __future__ import annotations

"""DSH native same-agent dispatch order builder.

DSH ships a native `subagent` tool (`@deepseek-ai/dsh-tool-subagent`) with
parameters `description` (required), `prompt` (required), optional `name`,
`cwd`, and — when model selection is enabled — `provider`, `model`,
`reasoning_effort` (provider + model must be supplied together;
reasoning_effort requires both). DSH Desktop / Web presets enable model
selection for the spawn provider; the headless preset does not by default.
Explicit child routes must be allowed by the Session's recorded route policy
(without one, only the parent's current route is allowed).
"""

HOST = "dsh"
LABEL = "DSH (DeepSeek Harness)"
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
    cfg = ((local.get("adapters") or {}).get("dsh") or {})
    provider = str(cfg.get("provider") or "deepseek-official")
    model = resolved.get("model")
    effort = resolved.get("effort")
    params: dict = {
        "description": f"[{run_id}/{task.get('id')}] {task.get('title', '')}"[:80],
        "prompt": prompt,
    }
    if model:
        params["provider"] = provider
        params["model"] = str(model)
        if effort:
            params["reasoning_effort"] = str(effort)
    notes = [
        "在同一个 DSH 会话里调用原生 subagent 工具（不要启动外部 CLI，也不要用外部 Agent 覆盖）。",
        "DSH 原生 subagent 只有开启模型选择时才接受 provider / model / reasoning_effort（Desktop/Web 预设为 spawn 开启，headless 预设默认未开）；"
        "显式路由还必须在当前 Session 允许的路由列表里，没有记录策略时只允许父级当前路由，否则会被拒绝。",
        "DSH 原生 subagent 启动后立即返回，完成结果通过通知送达；收到结果后调用 record_task_result 记账。",
    ]
    return {"host": HOST, "tool": NATIVE_TOOL, "params": params, "notes": notes}
