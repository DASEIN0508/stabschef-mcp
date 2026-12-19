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
    params: dict = {"message": prompt, "fork_turns": "all"}
    if model:
        params["model"] = str(model)
    if effort:
        params["reasoning_effort"] = str(effort)
    notes = [
        "在同一个 Codex 会话里调用原生 spawn_agent（不要启动外部 CLI）。",
        "本机 codex-cli 0.174.0-alpha.17 实测：spawn_agent 默认就能传 model 与 reasoning_effort（无需额外开启 feature）；"
        "但 `fork_turns=\"none\"` 时子代理收不到任务文本，只有 `fork_turns=\"all\"` 能正常开工——所以这里用 all。",
        "因为 fork_turns=all 会继承父对话历史，子代理固定开销会明显高于全新会话；对接新版 Codex 时若 none 修好了可改回。",
        "Codex 的子代理没有逐档工具白名单，五档在 Codex 内只体现为模型/强度与提示词差异。",
    ]
    return {"host": HOST, "tool": NATIVE_TOOL, "params": params, "notes": notes}
