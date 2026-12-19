from __future__ import annotations

import re

"""MiniMax Code native same-agent dispatch order builder.

MiniMax Code ships a native `task` tool (child Agent) whose schema was read from
the installed app.asar (`@mavis/agent-tools/dist/desktop/builtin-defs.js`):

    description: string        short child session title
    prompt: string             self-contained first user message
    agent_name: string         built-in role: explore | worker | verifier
                               (or a custom Agent's stable requestRef)
    model?: string             exact source-qualified key "<provider>/<model>",
                               e.g. "minimax/DeepSeek-Flash" / "minimax/MiniMax-M3.1-Flash"
    effort?: string            effort supported by the resolved model
                               (e.g. low / medium / high / xhigh / max)
    run_in_background?: bool   defaults to background; false waits for the result

The child gets no parent conversation history. We map tiers to roles:
  vernunft / anschauung -> explore (read-only)
  tat / technik / dasein -> worker (can edit/run)
and use run_in_background=false so the main Agent receives the child's result
directly and can call record_task_result.
"""

HOST = "minimax-code"
LABEL = "MiniMax Code"
NATIVE_TOOL = "task"

DEFAULT_AGENT_MAP = {
    "vernunft": "explore",
    "anschauung": "explore",
    "tat": "worker",
    "technik": "worker",
    "dasein": "worker",
}
READ_ONLY_ROLES = {"explore", "verifier"}

_READONLY_OUTPUT_SECTION = (
    "## 产出\n"
    "你的角色是只读的（explore/verifier），不要创建、修改或写入任何文件。"
    "完成后直接在最终回复里给出简洁结果。\n"
)


def _prompt_for_role(prompt: str, agent_name: str) -> str:
    """explore/verifier roles are strictly read-only in MiniMax Code (ROLE_MISMATCH if
    asked to write a file). Replace the output-file section with a text-only output
    instruction so the child returns its answer directly instead of refusing."""
    if agent_name not in READ_ONLY_ROLES:
        return prompt
    new_prompt, n = re.subn(
        r"## 产出（绝对路径）\n.*?(?=\n## |\Z)",
        _READONLY_OUTPUT_SECTION,
        prompt,
        count=1,
        flags=re.S,
    )
    if n:
        return new_prompt.rstrip() + "\n"
    return prompt.rstrip() + "\n\n" + _READONLY_OUTPUT_SECTION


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
    cfg = ((local.get("adapters") or {}).get("minimax-code") or {})
    agent_map = cfg.get("agent_map") if isinstance(cfg.get("agent_map"), dict) else {}
    agent_name = str(agent_map.get(tier_id) or DEFAULT_AGENT_MAP.get(tier_id, "worker"))
    child_prompt = _prompt_for_role(prompt, agent_name)
    params: dict = {
        "description": f"[{run_id}/{task.get('id')}] {task.get('title', '')}"[:80],
        "prompt": child_prompt,
        "agent_name": agent_name,
        "run_in_background": False,
    }
    model = resolved.get("model")
    effort = resolved.get("effort")
    if model:
        params["model"] = str(model)
    if effort:
        params["effort"] = str(effort)
    notes = [
        "在同一个 MiniMax Code 里调用原生 task 工具（不要启动外部 CLI）。",
        "model 必须是精确的 source-qualified key（如 minimax/DeepSeek-Flash、minimax/MiniMax-M3.1-Flash），可从 ~/.minimax/config.yaml 的 provider.models 读取；"
        "effort 必须是该模型支持的档位（例如 low/medium/high/xhigh/max）。",
        "agent_name 映射：vernunft/anschauung → explore（只读）；tat/technik/dasein → worker（可改文件/跑命令）；"
        "可在 .stabschef/local.yaml 的 adapters.minimax-code.agent_map 里覆盖。",
        "注意：explore/verifier 在 MiniMax Code 里严格只读，要求它写结果文件会返回 ROLE_MISMATCH；"
        "适配器已把只读角色的 prompt 改成“不写文件、直接在回复里返回结果”，主对话把子代理回复文本记进 summary 即可。",
        "已用 run_in_background=false 等待单个子任务返回结果；完成后把结果交给 record_task_result。",
        "已实机验证（2026-12-19）：MiniMax Code 3.1.27 原生 task 成功启动 explore 子会话（minimax/DeepSeek-Flash#max），"
        "以 ROLE_MISMATCH 暴露只读角色与写文件要求的冲突并促成上述 prompt 修正。",
    ]
    return {"host": HOST, "tool": NATIVE_TOOL, "params": params, "notes": notes}
