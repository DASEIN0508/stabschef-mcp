"""Known per-host limitations surfaced by the MCP (status + dispatch orders)."""

from __future__ import annotations

HOST_LIMITATIONS: dict[str, list[str]] = {
    "opencode": [
        "需要先安装 adapters/opencode/agents/<档位>.md 五个 agent 权限文件（项目 .opencode/agents 或全局 agents 目录）。",
        "五档工具白名单只在 OpenCode 精确生效；固定开销参考值来自 OpenCode 实测。",
        "OpenCode 的完整 MCP → 记账闭环未实机跑过（原生 subagent 参数结构与五档开销已测）。",
    ],
    "codex": [
        '默认 spawn_agent 即可传 model / reasoning_effort；不要启用 features.multi_agent_v2（实测会让 codex exec 忽略输入）。',
        '本机 codex-cli 0.174.0-alpha.17 上 fork_turns="none" 时子代理收不到任务文本；适配器改用 "all"（继承父历史，固定开销更高）。',
        "Codex 没有逐档工具白名单，五档只体现为模型/强度/提示词差异；子代理不自动产生台账 token，需要主对话在 record_task_result 里传。",
    ],
    "claude-code": [
        "原生子代理 Agent 路径未实机验证（本机 Claude Code CLI 2.1.332 未登录，claude -p 返回 Not logged in）。",
        "按子任务设置 effort 是否生效未确认；档位工具白名单需在 .claude/agents 下定义。",
        "需要宿主当前会话实际暴露 Agent（旧名 Task）工具。",
    ],
    "dsh": [
        "显式换模型/强度要求会话开启 modelSelection 且目标路由在允许路由列表里；fresh 会话只允许父级当前路由。",
        "headless 预设默认未开启 modelSelection（Desktop/Web 预设对 spawn 开启）；未发现 DSH 的 MCP 客户端入口。",
        "模型目录无稳定文件可读：首次计划需手动给模型名，或提供 .stabschef/catalog.json。",
    ],
    "minimax-code": [
        "task 工具必须顶层直接调用；放进 run_code 里会报 guest_error。",
        "explore / verifier 是严格只读角色，不能创建或写入文件；适配器已把其 prompt 改为“不写文件、直接文本返回”，结果记入 summary。",
        "task 返回缺少 model_verdict、file_change 和 token 用量；台账 token 字段会显示未采集，不要编造。",
        "MiniMax Code 启动 MCP 服务器时的工作目录是 C:\\Users\\w（用户主目录）；要用在具体项目上，需在 ~/.minimax/mcp.json 的 env 里设置 STABSCHEF_WORKSPACE。",
        "model / effort 必须是 ~/.minimax/config.yaml 里存在的精确 key（如 minimax/DeepSeek-Flash）；目录建议不按价格排序，首次确认时请核对。",
    ],
}


def host_limitations(host: str | None) -> list[str]:
    return list(HOST_LIMITATIONS.get((host or "").lower(), []))
