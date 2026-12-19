# Stabschef 架构与设计

## 1. 定位

Stabschef（幕僚长 / Chief of Staff）是一个 **MCP 服务 + Skill**，不是聊天机器人，也不是模型：

- 它**不提供模型、不收模型差价**；它调度的是用户宿主里已经配置好的模型和工具。
- **路线：同一个 Agent 里换模型。** 主对话和所有子任务都在同一个宿主 Agent 运行时里；只换模型、强度、提示词（以及宿主支持的档位工具白名单）。Stabschef **不启动外部 Agent CLI**（不调 `codex exec` / `dsh headless` / `claude -p` / `opencode run`）。
- 它是一个**计划闸门**：`plan_task`（只读）→ 用户明确批准 → `approve_plan` → `execute_plan` → `record_task_result`。
- 它是一个**分档器**：按任务难度把活分给五个档位，每档有模型槽位与相对强度。
- 它是一个**记账员**：每次执行的 `ledger.json` + `report.html` 由脚本生成，不经过模型、不花 token。

## 2. 五个档位

定义在 [`tiers/tiers.yaml`](../tiers/tiers.yaml)（运行时用包内的同一份副本 `stabschef/data/tiers.yaml`）：

| 顺序 | id | 中文 | 工具策略（OpenCode 白名单） | 模型槽位 | 相对强度 | OpenCode 参考固定开销 |
|---:|---|---|---|---|---|---:|
| 1 | `vernunft` | 理性 | 无工具 | economy | highest | 160 |
| 2 | `anschauung` | 直观 | read / glob / grep | economy | highest | 约 927（实测 1,143） |
| 3 | `tat` | 行动 | + edit / write / shell | economy | highest | 2,090 |
| 4 | `technik` | 技艺 | 内置全部，不挂 MCP | flagship | middle | 7,815 |
| 5 | `dasein` | 此在 | 全量 + 分给本档的 MCP | flagship | highest | 32,582 |

参考数字来自 OpenCode 2.6.4 的 `/api/experimental/session/<id>/context/usage` 实测（默认挂载 46 个工具）。它们是**子会话开口前的固定开场开销**，不是任务本身的消耗；换宿主/换 MCP 会变，只作参考，不阻断执行。

### 相对强度

- `highest`：按该模型实际暴露的强度档（variants）取最高档。
- `middle`：取中间档；只有两档时取低档；只有一档时用唯一档。
- 没有强度档信息的模型：不传强度参数，使用模型默认值，并在计划里给出警告。
- 模型目录：Codex 读 `~/.codex/models.json`；Claude Code 用别名目录（haiku/sonnet/opus + low..max）；OpenCode/DSH 等读不到目录的宿主，首次计划时由用户给两个模型名，或提供 `<workspace>/.stabschef/catalog.json` / `$STABSCHEF_CATALOG_FILE`。

### 两个模型槽位

- **economy**：给 Vernunft / Anschauung / Tat，三档都取该模型的最高强度档。
- **flagship**：给 Technik / Dasein；Technik 取中间档，Dasein 取最高档。
- 槽位推荐由 `catalog.suggest_slots` 产生（有价格用混合单价，否则按名字关键词），**只是建议**；用户确认前不会写进 `local.yaml`。

## 3. 本地状态与文件

每个工作区独立维护 `<workspace>/.stabschef/`（全部在 `.gitignore` 里）：

| 文件 | 作用 |
|---|---|
| `state.json` | 静默激活/扫描结果：宿主、模型目录快照 `catalogs`、MCP 快照 `mcp_snapshots`、最近计划 |
| `router.yaml` | 规则表：首次激活时从 `rules/router.example.yaml` 复制 |
| `local.yaml` | 本机选择：`model_slots`、`mcp_bindings`、`budget`（仅参考）等 |
| `catalog.json` | 可选：手动模型目录 |
| `mcp_servers.yaml` | 可选：手动列出 MCP 名称 |
| `plans/<plan_id>.json` | 计划（状态 pending / approved / running / executed / partial / superseded） |
| `runs/<run-id>/` | 每次执行：`prompts/`、`ledger.json`、`report.html` |

## 4. 首次激活与首次预览

**静默激活**（`StabschefService.__init__` → `config.bootstrap`）：

1. 创建 `.stabschef/`、`plans/`、`runs/`；缺失时复制 `router.yaml`。
2. 探测宿主（显式 `STABSCHEF_HOST` > MCP `initialize` 的 `clientInfo` > 已保存状态；认不出就是 `unknown`）。
3. 读模型目录（best-effort）写进 `state.catalogs[host]`。
4. 扫描宿主里**已经配置的所有 MCP** 写进 `state.mcp_snapshots[host]`：
   - OpenCode：`opencode.json(c)` 的 `mcp.servers`（全局 + 项目）
   - Codex：`~/.codex/config.toml` 的 `[mcp_servers.*]`（自动排除 `stabschef` 自己）
   - Claude Code：项目 `.mcp.json`、`~/.claude.json` 的 `mcpServers`
   - 所有宿主都可叠加 `.stabschef/mcp_servers.yaml` 手动清单
5. 写 `local.yaml` 骨架（不改已有内容）。
6. **不问问题、不调模型、不派子代理。**

**首次计划预览**：`plan_task` 返回的 `card_markdown` 里，只要还有未确定的槽位或未分档的 MCP，就带上：

- **五档模型选型**：经济槽 / 旗舰槽推荐 + 候选目录；
- **已有 MCP 分档**：每个未分档 MCP 一条建议（只读查询类 → `anschauung`，其余默认 `dasein`，可改或 `unused`）。

用户一次回复完成确认：`approve_plan(plan_id, accept_recommendations=true)`，或带 `model_slots` / `mcp_bindings`。确认前 `approve_plan` 会拒绝（未定模型槽或还有未分档 MCP 都报错），更不会执行。之后新出现的 MCP 保持 `unassigned`，在下次计划卡片里问；指纹里含未分档 MCP 名单，批准后才冒出的新 MCP 会让旧计划失效。

## 5. 计划、批准、执行状态机

```
plan_task ──► pending ──approve_plan──► approved ──execute_plan──► running ──(全部 record_task_result)──► executed / partial
                 │                          │
                 └── revise_plan ──► superseded（旧计划作废）
```

- **指纹**：计划内容的 `sha256` 前 12 位作为 `plan_id = plan_<fp>`，覆盖目标、宿主、上下文路径、预算参考值、生效模型槽、任务档位/模型/强度/方式/依赖/输出、MCP 分档、未分档 MCP 名单。
- `plan_task` 只读、不派活；`approve_plan` 先重算指纹确认计划没过期，再写用户选择并重算（指纹变化会得到新 `plan_id`，旧计划标 `superseded`）。
- `revise_plan` 生成新 pending 计划；旧计划即使已批准也立即 `superseded`。
- `execute_plan` 只接受 `status=approved` 且指纹一致的计划；它**不启动任何进程**，只创建 run（`running`）并返回原生派单指令。

## 6. 同 Agent 原生派单

`execute_plan(plan_id)` 做的事：

1. 为每个 `execution=dispatch` 的任务：
   - 计算安全的产出路径（默认 `outputs/<T>.md`，拒绝 `..`、绝对路径）；
   - 用 `adapters/base.py::build_task_prompt` 生成最小提示词（任务 + 验收 + 文件路径 + 产出绝对路径 +「不读主对话历史 / 不派子代理」约束），写入 `runs/<run-id>/prompts/<T>.md`；
   - 调该宿主适配器的 `build_order(...)` 生成 **派单指令** `{tool, params, notes, depends_on, output...}`。
2. 把结果交给主对话（文本 + `structuredContent`）：只需派出**依赖已满足**的任务（`ready_orders`）；每条指令都包含原样传给宿主原生工具的 `params`（含完整 `prompt`）。
3. 主对话调用自己宿主的原生子代理/模型切换工具：
   - **OpenCode**：`subagent(agent=<tier>, description, model="provider/model#effort", prompt)`（结构来自真实调用实测）。档位权限由 `.opencode/agents/<tier>.md` 控制。
   - **Codex**：`spawn_agent(message, fork_turns="all", model, reasoning_effort)`。**已实测**（codex-cli 0.174.0-alpha.17）：默认即可传 model / reasoning_effort，父 `deepseek-flash#low` 派子 `deepseek-v4-pro#low` 成功返回 OK；但 `fork_turns:"none"` 时子代理收不到任务文本，只有 `fork_turns:"all"` 能正常工作（继承父历史，固定开销更高）。不要开启 `features.multi_agent_v2`（实测会让 root 忽略输入）。五档工具白名单在 Codex 内不存在，五档只体现为模型/强度/提示词差异。
   - **Claude Code**：`Agent`（旧名 `Task`）子代理，`subagent_type/description/model/prompt`；未实机验证，effort 是否生效未确认。
   - **DSH**：原生 `subagent` —— 实际字段是 `description`（必填）、`prompt`（必填），开启模型选择后可选 `provider` / `model` / `reasoning_effort`（provider 与 model 必须成对；来自本机 `@deepseek-ai/dsh-tool-subagent` 包）。实测：headless 通过 `--patch` 打开 `modelSelection`/`modelDiscovery` 后，用允许的父级同路由 `deepseek-official/deepseek-flash#low` 调 `subagent` 成功返回 OK；fresh 会话只允许父级当前路由，换不同模型需先在会话策略里允许路由（尚未实测）。Desktop/Web 预设对 spawn 开启模型选择，headless 默认未开；`.stabschef/local.yaml` 的 `adapters.dsh.provider` 默认 `deepseek-official`。适配器提示主对话如实说明限制，不许改用外部 CLI。
   - **MiniMax Code**：原生 `task` 工具 —— 字段 `description`（必填）、`prompt`（必填）、`agent_name`（`explore` / `worker` / `verifier` 或自定义 Agent 名）、可选 `model`（精确 `<provider>/<model>`，如 `minimax/DeepSeek-Flash`、`minimax/MiniMax-M3.1-Flash`）、`effort`（该模型支持的档位，如 low/medium/high/xhigh/max）、`run_in_background`（适配器固定传 `false` 等结果）。来源：本机安装包 `@mavis/agent-tools/dist/desktop/builtin-defs.js`、`~/.minimax/config.yaml` 的模型表。档位映射：vernunft/anschauung → `explore`，tat/technik/dasein → `worker`（可在 `local.yaml` 的 `adapters.minimax-code.agent_map` 改）。MCP 已写入 `~/.minimax/mcp.json`，**需重启 MiniMax Code 生效；应用内未实机验证**。
4. 主对话每完成一个子任务调用 `record_task_result(plan_id, task_id, status, summary, output, session_id, tokens, cost, error)`：
   - `status` 仅 `succeeded` / `failed`；`succeeded` 要求所有 dispatch 前置任务已 `succeeded`；
   - 记录失败时，把（传递）依赖它的 pending 任务自动标为 `blocked`；
   - 重算 counts、重写 `ledger.json` / `report.html`，并返回下一批 `ready_orders`；
   - 没有 pending 时自动收尾：全部成功 → `executed`，否则 `partial`。
   - `execution=main` 的任务只记 `manual`，由主对话自己完成，不进入派单指令。

**预算**：`budget` 仅是参考对照。计划里给出「固定开销参考合计 + 任务量粗估」，超过参考值时只提示，**不阻断执行**。

## 7. 适配器（原生派单指令）

| 宿主 | `tool` | `params` | 状态 |
|---|---|---|---|
| `opencode` | `subagent` | `agent`, `description`, `model`, `prompt` | 子代理参数结构实测；五档权限模板与固定开销已实测 |
| `codex` | `spawn_agent` | `message`, `fork_turns: "all"`, `model`, `reasoning_effort` | **已实测**（0.174.0-alpha.17）：默认 spawn_agent 可换模型/强度；`fork_turns:"none"` 时子代理收不到任务文本，暂用 `"all"`（继承父历史）；MCP 已装入 Codex 实测 `stabschef_status` |
| `claude-code` | `Agent` | `subagent_type`, `description`, `model`, `prompt` | 未实机验证 |
| `dsh` | `subagent` | `description`, `prompt`, `provider`, `model`, `reasoning_effort` | 本机 `@deepseek-ai/dsh-tool-subagent` 包 schema。**实机验证**（headless + `--patch` 打开 `modelSelection`/`modelDiscovery`）：同一允许路由 `deepseek-official/deepseek-flash#low` 调用 `subagent` 成功返回 OK；fresh 会话只允许父级当前路由，换不同模型需先在会话策略里允许路由（未实测） |
| `minimax-code` | `task` | `description`, `prompt`, `agent_name`, `model`, `effort`, `run_in_background: false` | 按本机 `MiniMax Code 3.1.27` 安装包 `@mavis/agent-tools/dist/desktop/builtin-defs.js` 的 `LocalTaskSchema` 写；模型目录读 `~/.minimax/config.yaml`；角色：vernunft/anschauung→explore，其余→worker。**MCP 与原生 task 派单已端到端实机验证**（`run_20261219T163706_76aeba`：T1 explore 只读返回文本→解锁 T2；T2 worker 写入 `outputs/T2.md`；计划 `executed`、run `succeeded`）；实测限制：task 必须顶层调用（放进 run_code 报 guest_error）、返回不含 token 用量；工作目录为用户主目录（%USERPROFILE%），目标具体项目需设 `STABSCHEF_WORKSPACE` |

## 8. 路由规则（规则为主）

`stabschef/routing.py`：按 `router.yaml` 规则顺序，统计每个规则 `when` 关键词在「标题 + 说明」里出现的总次数，取最高分；平分取靠前规则；全不命中落 `default_tier`。**不调用模型**。

## 9. 省 token 的约束

- 小活不拆：`execution=main` 为默认；dispatch 的固定开销参考值大于任务粗估时，计划里直接给出警告。
- 子任务只拿最小上下文；产出写文件；主对话只收摘要与检查页路径。
- 模型分层：前三档用经济模型的最高强度，第四档用旗舰模型的中间档，第五档拉满。
- 批准前零派单；台账脚本生成（0 token）；未采集的 token 不估算、不编造。
