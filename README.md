# Stabschef（幕僚长）— 五档模型路由器

> **Stabschef (Chief of Staff)** — a 5-tier model router **MCP + Skill** for AI coding agents tackling complex, high-difficulty tasks. Plan first, you approve, then each step is dispatched to the right model & effort **inside the same Agent**. Save tokens, full audit.
>
> 给 AI Agent 用的五档模型路由器：面向复杂、高难度任务，先出计划、你批准再派单，按每一步的难度分配模型与强度——轻活交给便宜模型并拉满强度，重活才请贵模型出马；省 token、可审计。

**版本**：`v0.1.0`（预览版）
**路线**：**同一个 Agent 里换模型**（不是跨 Agent 派给别的软件）
**主要面向**：OpenCode、Codex、Claude Code、DSH（DeepSeek Harness）、MiniMax Code

---

## 它解决什么问题

每个子会话开口前都要先塞进一整套系统提示和工具定义，这部分叫**固定开销**——它跟任务内容无关，是“开口前必花的钱”。OpenCode 参考环境实测：一个挂满 46 个工具的子代理，固定开场约 **3.2 万 token**，而任务本身只有 26 token：

| 固定内容 | 约 token |
|---|---:|
| 46 个工具定义（含 OpenMotion、windows-mcp 等 MCP） | 26,285 |
| MCP 说明 | 3,016 |
| Code Mode 说明 | 2,185 |
| 技能菜单 | 1,835 |
| 系统基础提示等 | 169 |
| **合计估算** | **33,516**（实际计费输入 32,582） |

Stabschef 的做法（全程在**同一个宿主 Agent**内，只换模型/强度/提示词）：

- **先出计划、你批准**：`plan_task` 只读，不派任何子代理；没有批准的 `plan_id` 不能执行。`revise_plan` 会让旧计划作废。
- **五档按需给工具**（OpenCode 参考：用 agent 权限白名单裁剪，固定开销从约 160 到约 32,582）。
- **主对话干净**：子任务只拿「任务 + 文件路径 + 验收标准」，不拿主对话历史；主对话只拿摘要和检查页。
- **台账用脚本生成**：`ledger.json` + `report.html` 由脚本写，不调用模型，0 token。

## 五个档位

| # | 档位 | 中文 | 能用什么 | 模型槽位 · 相对强度 | OpenCode 参考固定开销 |
|---:|---|---|---|---|---:|
| 1 | **Vernunft** | 理性 | 0 工具，纯提示词 | 经济模型 · 最高档 | 160 |
| 2 | **Anschauung** | 直观 | `read` `glob` `grep`（只读） | 经济模型 · 最高档 | 约 927（实测 1,143） |
| 3 | **Tat** | 行动 | 读/搜/改/写/跑命令 | 经济模型 · 最高档 | 2,090 |
| 4 | **Technik** | 技艺 | 宿主内置通用工具，不挂 MCP | 旗舰模型 · 中间档 | 7,815 |
| 5 | **Dasein** | 此在 | 全量工具 + 分给本档的 MCP | 旗舰模型 · 最高档（拉满） | 32,582 |

**强度是相对说法**：`highest` = 该模型支持的最高强度档；`middle` = 中间档（只有两档取低档，只有一档用唯一档）。例如经济模型 `deepseek-v4.1-flash`（low / high / max）前三档取 `max`；旗舰模型 `deepseek-v4-pro`（high / max）Technik 取中间 `high`、Dasein 拉满 `max`。

**固定开销参考值 ≠ 实际任务消耗**：表里的数字只来自 OpenCode 参考环境（默认双 MCP）。换宿主、换 MCP 都会变；`tiers.yaml` 的 `estimated_task_tokens` 也只是任务量的粗估。计划里的「参考估算 = 各档固定开销 + 任务量粗估」，**仅供参考，不据此阻断执行；本项目没有“超预算就停”的规则**。

## 一次完整流程

1. **静默激活**：第一次调用 `stabschef_status`，只做本地检查（宿主、已有 MCP、模型目录），写 `.stabschef/state.json`。**不提问、不调模型、不派子代理。**
2. **第一次出计划**：用户给任务 → 主对话用自己当前模型拆任务 → `plan_task`。计划卡片顺带给出：
   - **五档模型选型**：本机探测到的候选 + 经济槽 / 旗舰槽推荐；
   - **已有 MCP 分档**：把宿主里原本配置好的 MCP 逐个列出来并建议档位（默认全量档 Dasein 最安全，只读查询类建议 Anschauung，也可标「不用」）。
3. **一次确认**：用户说「按推荐批准」或指定某个槽位 / MCP 归属 → `approve_plan(plan_id, ...)`。
4. **开始执行**：`execute_plan(plan_id)` **不启动任何外部程序**，只生成提示词、台账和「现在可以派的任务」指令（宿主原生工具名 + 参数 + 完整 prompt）。主对话把 `params` 原样传给自己宿主的原生子代理工具：
   - **OpenCode**：`subagent` 工具，`{agent, description, model, prompt}`（参数结构来自实际调用实测）；档位 agent 文件在 `adapters/opencode/agents/`。
   - **Codex**：原生 `spawn_agent`，`{message, fork_turns: "all", model, reasoning_effort}`。本机 `codex-cli 0.174.0-alpha.17` 实测可用：`spawn_agent` 默认就能传 `model` / `reasoning_effort`，但当前版本 `fork_turns:"none"` 时子代理收不到任务文本，只有 `"all"` 能正常工作（会继承父历史，固定开销更高）。
   - **DSH**：原生 `subagent`，`{description, prompt, provider, model, reasoning_effort}`（结构来自本机 `@deepseek-ai/dsh-tool-subagent` 包）。已实测同一允许路由（`deepseek-official/deepseek-flash#low`）返回 OK；Desktop/Web 预设为 spawn 开启模型选择，headless 预设默认未开（测试时用 `--patch` 打开）；显式路由须在会话允许的路由列表里，换不同模型需先允许该路由（未实测）。
   - **MiniMax Code**：原生 `task`，`{description, prompt, agent_name, model, effort, run_in_background: false}`（结构来自本机安装包 `@mavis/agent-tools/dist/desktop/builtin-defs.js`）。`agent_name` 映射：vernunft/anschauung → `explore`，tat/technik/dasein → `worker`；模型 key 形如 `minimax/DeepSeek-Flash`、`minimax/MiniMax-M3.1-Flash`。**未在 MiniMax Code 界面内实机验证**。
5. **记账**：每个子任务完成（成功或失败）后，主对话调用 `record_task_result(plan_id, task_id, status, summary, output, session_id, tokens, ...)`；工具自动更新台账、重写 `report.html`，并返回下一批可派任务。前置失败时，依赖它的后续任务自动标 `blocked`。
6. 全部记录完，计划状态变成 `executed`（全部成功）或 `partial`（有失败/被阻塞），主对话给用户两三行汇总 + 检查页路径 `.stabschef/runs/<run-id>/report.html`。
7. **以后出现新 MCP**：每次出计划都重新扫描；新 MCP 先标「未分档」，下次计划卡片里问用户放哪一档（或不用），确认前不启用。

## 安装与配置

需要 **Python 3.10+**，推荐 [uv](https://docs.astral.sh/uv/)。MCP 服务走 stdio。

### 1. 启动 MCP 服务

发布后（从 GitHub）：

```bash
uvx --from git+https://github.com/DASEIN0508/stabschef-mcp stabschef-mcp
```

或者先装成工具再作为命令使用：

```bash
uv tool install "git+https://github.com/DASEIN0508/stabschef-mcp"
stabschef-mcp
```

> ⚠ 不要把 `uv run --directory <仓库>` 当作 MCP 启动命令：它会把进程工作目录改成仓库路径，Stabschef 会把仓库当成用户项目工作区。用 `uvx`、`uv tool install` 或用已安装的入口（如 `.venv/Scripts/stabschef-mcp.exe`）。

**Codex（`~/.codex/config.toml`）**：

```toml
[mcp_servers.stabschef]
command = "uvx"
args = ["--from", "git+https://github.com/DASEIN0508/stabschef-mcp", "stabschef-mcp"]
env = { STABSCHEF_HOST = "codex" }
startup_timeout_sec = 60
```

> 本机 `codex-cli 0.174.0-alpha.17` 默认的 `spawn_agent` 就能传 `model` / `reasoning_effort`，**不需要**额外开启 feature；实测给 `codex exec` 加 `features.multi_agent_v2.enabled=true` 反而会让它忽略输入提示，别开。
> 注意：从本地克隆目录运行时，**不要**用 `uv run --directory <仓库>` 作为 MCP 命令（它会把服务工作目录改成仓库，而不是用户项目）；用 `uvx`、`uv tool install` 或已安装的入口点。

**Claude Code（项目 `.mcp.json`）**：

```json
{
  "mcpServers": {
    "stabschef": {
      "command": "uvx",
      "args": ["--from", "git+https://github.com/DASEIN0508/stabschef-mcp", "stabschef-mcp"],
      "env": { "STABSCHEF_HOST": "claude-code" }
    }
  }
}
```

**OpenCode**：在 `opencode.json(c)` 的 `mcp` 里登记同一个 stdio 命令，`env` 设置 `STABSCHEF_HOST=opencode`；另外把 `adapters/opencode/agents/*.md` 复制到工作区 `.opencode/agents/`（或全局 agents 目录）。

**MiniMax Code**：编辑 `%USERPROFILE%\.minimax\mcp.json`（改前先备份），在 `mcpServers` 里加一项（本机已按这样装好）：

```json
"stabschef": {
  "type": "stdio",
  "enabled": true,
  "configured": true,
  "builtin": false,
  "description": "Stabschef 五档模型路由器 MCP（同 Agent 计划 → 批准 → 原生派单 → 记账）",
  "command": "<仓库目录>\\.venv\\Scripts\\stabschef-mcp.exe",
  "args": [],
  "env": { "STABSCHEF_HOST": "minimax-code" }
}
```

改完需要**重启 MiniMax Code**（或重新加载会话）才会去启动这个 MCP；本机安装后运行时清单没有立刻刷新，应用内调用尚未验证。MiniMax Code 是 GUI 应用，没有找到可脚本化的 Agent CLI（只有一个管理 Connector 的 `mcode-tools` CLI）。

**DSH**：暂未发现 DSH 桌面/headless 的 MCP 客户端入口；目前通过宿主配置设置 `STABSCHEF_HOST=dsh`，让 Stabschef 生成 DSH 原生 `subagent` 派单指令（已实测同一允许路由）。模型目录没有稳定文件可读，首次计划时手动给模型名或用 `catalog.json`。

### 2. 安装 Skill

把仓库根目录的 [`SKILL.md`](./SKILL.md) 放进宿主 skills 目录。Codex 是 `~/.codex/skills/stabschef/SKILL.md`（Windows 上建议存成 UTF-8 with BOM，否则 PowerShell 读中文可能乱码）：

```powershell
New-Item -ItemType Directory -Force "$env:USERPROFILE\.codex\skills\stabschef" | Out-Null
Copy-Item "<仓库目录>\SKILL.md" "$env:USERPROFILE\.codex\skills\stabschef\SKILL.md"
```

### 3. 本地文件（各项目自己生成，不进仓库）

```
<workspace>/.stabschef/
├─ state.json        # 静默激活/扫描快照：宿主、模型目录、检测到的 MCP
├─ router.yaml       # 规则表（首次激活从 rules/router.example.yaml 复制）
├─ local.yaml        # 本机选择：模型槽位、MCP 分档、适配器配置
├─ catalog.json      # 可选：手动模型目录
├─ mcp_servers.yaml  # 可选：手动列出 MCP（宿主配置读不到时）
├─ plans/<plan_id>.json
└─ runs/<run-id>/    # prompts/ patches/ outputs/ ledger.json report.html
```

`router.yaml` 规则示例：

```yaml
version: 1
default_tier: tat
budget:            # 仅供参考对照，不会阻断执行
  per_run_tokens: 200000
  per_task_tokens: 60000
rules:
  - id: pure_text
    when: [翻译, 改写, 润色, 分类, 抽取, 总结]
    tier: vernunft
  # ...
```

`local.yaml`（`approve_plan` 自动写入）：

```yaml
version: 1
model_slots:
  economy:  { model: deepseek-flash, variants: [low, high, max] }
  flagship: { model: deepseek-v4-pro, variants: [low, high, max] }
mcp_bindings:
  openmotion: dasein
  docs-search: anschauung
  legacy-mcp: unused
```

## 宿主适配器状态

| 宿主 | 派单方式 | 模型目录探测 | 已有 MCP 探测 | 实机验证状态 |
|---|---|---|---|---|
| **OpenCode** | 原生 `subagent` 工具（`agent` / `description` / `model` / `prompt`） | 手动给名 / `catalog.json` | `opencode.json(c)` 的 `mcp.servers` | 子代理参数结构与五档固定开销已实测；MCP 全套计划流程未在 OpenCode 实机跑 |
| **Codex** | 原生 `spawn_agent`（`message` / `fork_turns:"all"` / `model` / `reasoning_effort`） | 读 `~/.codex/models.json` | 读 `~/.codex/config.toml` 的 `mcp_servers`（自动排除 stabschef 自身） | **MCP 已装入本机 Codex 并实测**（Codex 调用 `stabschef_status` 成功、工作区正确）；**原生换模型已实测**：父 `deepseek-flash#low` → `spawn_agent(model="deepseek-v4-pro", reasoning_effort="low", fork_turns="all")` → 返回 OK；`fork_turns:"none"` 在本机 alpha 上子代理收不到任务文本，所以暂用 `"all"` |
| **Claude Code** | 原生子代理 `Agent`（`subagent_type` / `model` / `prompt`） | 内置别名目录（haiku/sonnet/opus + low..max），按账号确认 | 读项目 `.mcp.json`、`~/.claude.json` | 本机装了 Claude Code CLI 2.1.332（桌面也有快捷方式），但 `claude -p` 返回 `Not logged in · Please run /login`（0 token、未进入模型）→ **因未登录未能实机验证** |
| **DSH** | 原生 `subagent`（`description` / `prompt` / `provider` / `model` / `reasoning_effort`） | 无稳定目录可读 → 手动给模型名 | 用 `.stabschef/mcp_servers.yaml` 手动列 | **已实测原生子代理**：headless 加 `--patch` 打开 `modelSelection` / `modelDiscovery` 后，`subagent(provider="deepseek-official", model="deepseek-flash", reasoning_effort="low", …)` 成功、最终返回 OK。全新会话只允许父级同路由；**换不同模型需先在 DSH 会话策略里允许路由，尚未实测** |
| **MiniMax Code** | 原生 `task`（`description` / `prompt` / `agent_name` / `model` / `effort` / `run_in_background:false`） | 读 `~/.minimax/config.yaml` 的 `provider.models`（`minimax/MiniMax-M3`, `minimax/MiniMax-M3.1-Flash`, `minimax/MiniMax-M4`, `minimax/DeepSeek-Flash`；有 effortOptions 的去掉 `default` 作为强度档） | 读 `~/.minimax/mcp.json` 的 `mcpServers`（排除 stabschef 自身；本机看到 `openmotion`、`openmotion-local`） | **MCP 与原生 `task` 派单均已实机验证**：MCP `stabschef_status` 调用成功；修正只读角色 prompt 后复测通过（`run_20261219T163706_76aeba`，`plan_c8452e874c2a`）：T1 anschauung → `explore` 只读返回文本，`record_task_result` 解锁 T2；T2 tat → `worker` 成功写入并读回 `outputs/T2.md`；计划 `executed`，run `succeeded`。注意：`task` 必须顶层调用（放进 `run_code` 会 `guest_error`）；`task` 返回不含 token 用量，台账 token 为未采集 |

**已知限制**：

- **固定开销参考值只来自 OpenCode**，不能当 Codex / DSH / Claude Code 的真实数字。计划卡片明确标注“仅供参考，不阻断执行”。
- 之前做过的**外部 CLI 派单适配器**（调 `codex exec`、`dsh headless --patch` 等）不在默认 MCP 流程里；它们保留在 [`external/`](./external/README.md) 文件夹作为另一个可选模式（Codex / DSH 当时实机跑通过，Claude Code / OpenCode CLI 未实跑）。
- OpenCode 的五个档位权限白名单模板需要复制到工作区 `.opencode/agents/`；模板 `technik.md` 里的 MCP 拒绝名单要按本机实际 MCP 前缀修改。
- Codex 原生 `spawn_agent` 换模型/强度已实测可用，但本机 alpha 版里 `fork_turns:"none"` 时子代理收不到任务文本（只有环境消息、回问候），目前只能用 `fork_turns:"all"` 继承父对话历史，子代理固定开销会更高；等新版 Codex 修好 `"none"` 后可改回。也不要在 config 里开 `features.multi_agent_v2`——实测会让 `codex exec` 忽略输入。
- Claude Code：本机已安装 CLI 但未登录（`claude -p` 返回 `Not logged in · Please run /login`，0 token），原生子代理 `Agent` 未实机验证；按子任务设 effort 是否生效也未确认。
- DSH 的原生 `subagent` 已实测成功（同一允许路由 `deepseek-official/deepseek-flash#low` 返回 OK），但换成不同模型需要在 DSH 会话策略里先记录/允许路由（fresh 会话只允许父级当前路由），这一步尚未实测。
- MiniMax Code：Stabschef MCP + 原生 `task` 派单已完整实测通过（2026-12-19）：MCP 连接成功；两轮修正后复测 `run_20261219T163706_76aeba`（`plan_c8452e874c2a`）——T1 `anschauung` → `explore` 只读子会话返回文本，`record_task_result` 后解锁 T2；T2 `tat` → `worker` 子会话成功写入并读回 `outputs/T2.md`（三行：`0` / `由 Stabschef 实测任务 T2 生成` / `2026-12-19`）；计划 `executed`、run `succeeded`、`report.html` 已生成。MiniMax Code 的两个实测限制：`task` 必须顶层调用（放进 `run_code` 报 `guest_error`）；`task` 返回缺少 `model_verdict` / `file_change` / token 用量，台账 token 为「未采集」。另：MiniMax Code 启动 MCP 时的工作目录是用户主目录（%USERPROFILE%）；要用在具体项目上，需在 `mcp.json` 的 `env` 里设置 `STABSCHEF_WORKSPACE`。
- MiniMax 模型接口另行实测过：在同一 OpenCode 里用 `opencode-go/minimax-m3.1-flash#low` 派子代理成功返回 OK（输入 31,951 / 输出 4 / 思考 4 token）。
- 台账里的 token / 费用只有在主对话 `record_task_result` 时传了才记录；没有宿主级自动采集，未提供就显示「未采集」，不估算。

## 另一个模式：外部 Agent CL​I 派单（保留在 `external/` 文件夹）

主路线是“同一个 Agent 里换模型”。之前验证过的**外部 Agent CLI 派单**（启动 `codex exec` / `dsh headless` / `claude -p` / `opencode run` 子进程）没有删除，单独保留在 [`external/`](./external/README.md) 文件夹，作为另一个可选模式：

- 默认 MCP 流程**不会**使用它（`execute_plan` 只出原生派单指令）；
- 用法：先用 Stabschef 批准计划，再运行 `uv run python -m external.runner --workspace <项目> --plan-id <plan_id> --host codex`；
- Codex 与 DSH 的 CLI 适配器曾在 2026-12-19 实机跑通最小任务；Claude Code / OpenCode CLI 适配器未实跑；详见 [`external/README.md`](./external/README.md)。

## 开发与测试

```bash
uv run python -m unittest discover -s tests -v
```

当前测试覆盖：强度换算、关键词路由、目录探测与槽位推荐、MCP 探测与分档（排除 stabschef 自身）、计划 → 批准 → 修订 → 执行闸门、参考预算不阻断、原生派单依赖顺序与失败自动 blocked、自定义产出路径与路径穿越过滤、各宿主原生派单指令格式、外部 CLI 适配器命令构造、MCP 协议 `initialize` / `tools/list` / 完整 plan → approve → execute → record 闭环。

更多设计细节见 [`docs/architecture.md`](./docs/architecture.md)。

## 许可证

[MIT](./LICENSE) © 2026 DASEIN0508
