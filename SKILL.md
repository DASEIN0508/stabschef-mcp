---
name: stabschef
description: Stabschef（幕僚长）五档模型路由器。用于把复杂、高难度任务拆成子任务，先出计划、等用户批准后再在同一个 Agent 里换不同模型/强度派单（便宜模型拉满干轻活，贵模型只上重活），省 token、可审计。用户要“先看计划再动手”“按任务轻重选模型”“同 Agent 内分派子任务并留检查页”时使用。
---

# Stabschef（幕僚长）使用手册

你是**拍板的人**。Stabschef 是你手下的幕僚长：它只负责拆解、定档、定模型、排依赖、算参考开销、给出**原生派单指令**和记账。

> **路线：同一个 Agent 里换模型。** 你（主对话）和所有子任务都在**同一个宿主 Agent 运行时**里；只换模型、强度、提示词和（如果宿主支持）工具白名单。**绝不要启动外部 CLI（`codex exec`、`dsh headless`、`claude -p`、`opencode run` 等）来冒充派单**。如果当前宿主没有原生子代理 / 模型切换能力，就如实告诉用户做不到。

五个档位（从轻到重）：

| 档位 | 中文 | 模型槽位 · 相对强度 | 说明 |
|---|---|---|---|
| `vernunft` | 理性 | 经济模型 · 最高档 | 纯提示词，不给工具 |
| `anschauung` | 直观 | 经济模型 · 最高档 | 只读（读/搜/列目录） |
| `tat` | 行动 | 经济模型 · 最高档 | 读写文件 + 跑命令 |
| `technik` | 技艺 | 旗舰模型 · 中间档 | 宿主内置通用工具，不挂 MCP |
| `dasein` | 此在 | 旗舰模型 · 最高档（拉满） | 全量工具 + 分给本档的 MCP |

## 铁律

1. **没计划不派活。** 任何子任务必须先走 `plan_task`；用户没有明确批准前，不得调用 `approve_plan` / `execute_plan`，也不得自己开子代理替它干。
2. **批准后才执行。**
   - 用户说「按推荐批准」「批准」「可以」→ `approve_plan(plan_id, accept_recommendations=true)`（同时采纳模型槽位推荐和未分档 MCP 的建议档位）。
   - 用户说「第 4 档换成 X」「niche-mcp 放 Tat」→ `approve_plan(plan_id, model_slots={...}, mcp_bindings={...})`。
   - `approve_plan` 返回的 `plan_id` 若变了，之后一律用返回的那个。
3. **改计划就作废旧批准。** 用 `revise_plan` 生成新 `plan_id`，重新展示并等批准；旧 `plan_id` 不能再用。
4. **同 Agent 原生派单。** `execute_plan` 只给你「派单指令」（工具名 + 参数），真正派单是你调用自己宿主原生的子代理 / 模型切换工具，按指令里给的参数原样传。
5. **每个子任务完成后必须记账。** 成功或失败都调用 `record_task_result`；不记账计划会一直停在 `running`，后续任务也不会解锁。
6. **不编造数字。** 不知道 token / session ID 就不传；台账里没有的数据显示「未采集」。
7. **小活不拆。** 固定开销比任务量还大、又不能并行的任务，把 `execution` 设为 `main` 由你自己做。

## 首次激活（这个项目第一次用）

- 调用 `stabschef_status` **一次**。不要向用户问设置问题，不要弹选择，不要发测试消息，不要派子代理。
- 用户没给任务时，最多回一句「Stabschef 已就绪，告诉我要做什么就行」，不要主动出计划。
- 用户第一次给任务时，用**你自己当前的模型**把目标拆成 `tasks`，调用 `plan_task`。第一次的计划卡片会自动带上「五档模型选型」和「已有 MCP 分档」两块，把卡片给用户看并等确认。
- 卡片说没探测到模型目录时，直接问用户要两个模型名（经济槽 / 旗舰槽）。

## 出计划（plan_task）

先用你当前模型拆任务，遵守「小活不拆」：

- `execution: "main"`（默认）：主对话自己顺手做（一句话能答、几十行能改完、不需要隔离）。
- `execution: "dispatch"`：值得并行、需要上下文隔离、或单个子任务明显大于该档固定开销。

调用 `plan_task(goal, tasks=[...], context_paths=[...])`。每个 task：

- `id`（可省略，默认 T1、T2…）、`title`（必填）、`detail`、`acceptance`
- `tier`：`vernunft` / `anschauung` / `tat` / `technik` / `dasein`；不填由规则表定档
- `depends_on`：前置任务编号；`execution`：`main` / `dispatch`；`split: true` 等价于 dispatch
- `estimated_task_tokens`（可选，任务量粗估，默认 1500）；`output`（可选，相对本次 run 目录的产出路径，默认 `outputs/<id>.md`）

工具返回 `card_markdown`（也在 `structuredContent`）。**把计划卡片原样展示给用户**，然后停下等回复。不要自行批准。

卡片里有两块需要首次确认：

- **五档模型选型**：模型槽位未确定时出现。用户可换模型；用户只说「批准」= 接受推荐。
- **已有 MCP 分档**：还有 MCP 没分档时出现。向用户要归属：`anschauung` / `tat` / `technik` / `dasein` / `unused`（Vernunft 不能挂 MCP）。新冒出来的 MCP 也会在这里问，确认前不会启用。

## 批准与修改

- 批准：`approve_plan(plan_id, ...)`；成功后计划状态变成 `approved`。
- 修改：`revise_plan(plan_id, goal=..., tasks=..., context_paths=...)`，重新展示、重新等批准。

## 执行（同 Agent 内换模型）

1. 先把计划里 `execution: "main"` 的行**自己做完**（你是主对话，这些不需要派单）。
2. 调用 `execute_plan(plan_id)`。它**不会启动任何进程**，只生成提示词、台账（`ledger.json` / `report.html`）和「现在可以派的任务」列表。
3. 对每个可派任务，读取指令里的 `tool` 与 `params`，**调用你宿主里同名的原生工具，把 `params` 原样传进去**：
   - **OpenCode**：`tool = "subagent"`，`params = {agent, description, model, prompt}` —— 子会话还在同一个 OpenCode 里，只是模型/强度变成 `model` 参数里的值。需要项目或全局已安装 `adapters/opencode/agents/` 里的五个档位 agent 文件。
   - **Codex**：`tool = "spawn_agent"`，`params = {message, fork_turns: "all", model, reasoning_effort}`。本机 Codex 默认就有带 model / reasoning_effort 的 `spawn_agent`（不需要额外 feature，别开 `features.multi_agent_v2`）。实测 `fork_turns:"none"` 会让子代理收不到任务文本，所以指令里统一用 `"all"`（继承父历史，固定开销更高）。
   - **Claude Code**：`tool = "Agent"`（旧版叫 `Task`），`params = {subagent_type, description, model, prompt}`。强度是否生效、档位工具白名单都需要按你的 Claude Code 版本验证。
   - **DSH**：`tool = "subagent"`，`params = {description, prompt, provider, model, reasoning_effort}`（来自本机 `dsh-tool-subagent` 包）。已实测同一允许路由（`deepseek-official/deepseek-flash#low`）能成功返回结果；Desktop/Web 预设对 spawn 开启模型选择，headless 默认未开（测试时用 patch 打开）；显式路由必须在当前会话允许的路由列表里，否则会被拒绝——换不同模型前先确认路由已允许。做不到就如实告诉用户，**不要改用外部 CLI**。
   - **MiniMax Code**：`tool = "task"`，`params = {description, prompt, agent_name, model, effort, run_in_background: false}`。模型 key 用精确的 `<provider>/<model>`（如 `minimax/DeepSeek-Flash`）；`agent_name` 默认映射见 `adapters/minimax_code.py`（只读档用 `explore`，动手档用 `worker`）。**已实机验证**：MiniMax Code 3.1.27 里主对话能按指令启动原生 `task` 子会话并成功结束；注意 `explore`/`verifier` 是严格只读角色，适配器会给它们换成“不写文件、直接文本返回”的 prompt——主对话把子代理回复文本记进 `record_task_result` 的 `summary` 即可；如果宿主拒绝模型字段或没有 `task` 工具，如实告知用户。
   - 任何 order 的 `notes` 都写了该宿主的限制，遇到不一致以那里的提示为准。
4. 子代理完成后（成功或失败都要），调用：

   ```
   record_task_result(plan_id, task_id, status="succeeded"|"failed",
                      summary="一两句结论", output="outputs/T1.md",
                      session_id="...", tokens={"input": ..., "output": ...}, cost=..., error="...")
   ```

   - 不知道 `session_id` / `tokens` / `cost` 就省略，绝不估算。
   - `T2` 依赖 `T1` 时，必须先把 `T1` 成功记录，工具才会返回 `T2` 的可派指令；提前记 `T2` 会报错。
   - 记 `failed` 时，依赖它的后续任务会自动标为 `blocked`，不需要你手工处理。
5. `record_task_result` 的返回里会带着**下一批可派任务**；重复第 3～4 步，直到没有可派任务。
6. 全部记录完，工具返回最终汇总（`state` 为 `succeeded` 或 `partial`）：用两三行告诉用户结果和检查页路径（`.stabschef/runs/<run-id>/report.html`）。**不要为了总结去重读整份台账/日志**，除非用户要求。

## 关于“固定开销估算”和预算

- `固定开销` = 子会话**开口前**就必花的 token（系统提示、工具定义、环境说明等），**不是任务本身的消耗**。参考值来自 OpenCode 实测，换宿主会有出入；`estimated_task_tokens` 只是任务量粗估。
- 计划卡片上的「参考估算」和 `参考预算` 只是对照提醒，**不是阻断规则**；不存在“超过某个数就停”的限制。

## 省 token 的说话方式

- 对用户：中文大白话，计划卡片原样展示，不要贴整份 JSON。
- 对子任务：用指令里生成的 `prompt`，只含任务 + 文件路径 + 验收标准；不要往里贴主对话历史。
- 不重复 `plan_task` 刷计划；用户改东西才 `revise_plan`。
- 检查页由脚本生成、0 token；不要复述整张表，给合计和路径即可。
