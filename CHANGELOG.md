# Changelog

## v0.3.8 · 公开测试版（发布稿）

基于内部 Beta 8 候选。合并完整双模式工作流、三种 A 端、后台重型 CLI、中文优化与中英核验、额度预估、任务验收。内部 Beta 3–8 的改进见下方开发记录。发行构建统一为 0.3.8。

## 0.3.0 Beta 8 · A/B 端与路径兼容
- A 端安装支持 WorkBuddy、DSH、OpenCode。重型 B 端目标严格限制 Codex / Claude Code；DSH 作为 A 端，不再外派为工作执行者。可选验收仍另设，只报告。
- 支持 CLI 存在性与失效固定路径诊断，用户确认后备份并使用稳定 PATH 命令名，保持其他设置，派单前比对实际解析路径。绝不因路径失效擅自切换提供商或启动模型。
- WorkBuddy 首次设置提供连接器信任、开启与实际调用检查指南。首次信任受宿主权限控制，不伪造启用。DSH 原生客户端提供项目配置、技能及 TUI launcher；OpenCode V2 项目配置安全合并或生成手动片段，保留已有配置。

## 0.2.0 · 2026-12-20 · release candidate

- Review per-step budgets, model allocation and three strategy summaries before execution. Export inert HTML previews and run a simulated offline demo.
- Track main tasks, deterministic file measurements and native orders together. Validate result files and keep reported totals separate from projections.
- Prevent duplicate issuance, prevent stale approvals and separate native runs from external commands. Support optional terminal confirmation.
- Breaking changes include fresh plan IDs, re-review on changed assignments, mandatory main-task reports, text results for read-only roles, and compact MCP responses. Keep old plans as archives and replan.
- Run the local tests and simulated stdio benchmark. Live host support remains version-dependent.


## 0.1.0 · 2026-12-19 · Preview

Initial public preview of a local MCP service, a workflow Skill and five native order builders.

### Included

- Six tools for status, planning, revision, approval, native run preparation and result recording.
- Five routing presets, two model slots, deterministic keyword rules and advisory token estimates.
- Best-effort model and MCP configuration discovery. Selections are stored locally. Hosts enforce their own tool permissions.
- Local JSON ledgers and HTML reports. A separate experimental runner can start external CLIs.
- 24 repository tests including in-process protocol checks, order construction and a dry run of the external runner.

### Project verification record · Windows · 2026-12-19

- **MiniMax Code 3.1.27**. After restart the six tools were available. The first run exposed a read-only role mismatch. After a prompt change, plan `plan_c8452e874c2a` and run `run_20261219T163706_76aeba` completed. An explore child returned text. Recording it unlocked the worker, which wrote and read back `outputs/T2.md`. The plan ended as `executed`, the run as `succeeded`, with an HTML report. The tested host required top-level `task`, did not supply usage, model verdict or file-change fields, and launched the MCP server from the home directory.
- **Codex CLI 0.174.0-alpha.17**. The MCP status call and a separate native child request from `deepseek-flash#low` to `deepseek-v4-pro#low` succeeded. The tested build inherited history with `fork_turns="all"` and lost the task message with `"none"`. An experiment with `features.multi_agent_v2` affected prompt delivery in that build.
- **OpenCode 2.6.4**. Order parameters and tier input references were observed. A MiniMax model returned OK in OpenCode. A complete Stabschef integration in OpenCode remains unverified.
- **DeepSeek Harness**. A headless test with model selection enabled returned OK on the allowed parent route. Switching to another route and the integrated MCP workflow remain unverified.
- **Claude Code CLI 2.1.332**. Login was unavailable. The native integration remains unverified.
- **External CLI**. Earlier independent smoke tests returned OK with Codex and DSH. See [external mode](external/README.md) for scope and permissions.

For current behavior, including the distinction between requested settings and reported usage, see the [architecture notes](docs/architecture.md).

## 0.3.0-beta.3 — 完整功能试用

- 明确经济五档路由和重型外部 Agent 委派分流。
- 提问选模式，复述时询问重型任务验收，批准具体报表版本后执行。
- 增加条件双向翻译约束检查、安全本地算术、订阅额度读取与本地历史预测。
- 增加真实外部 CLI 严格终态解析、防重复派单及仅汇报的可选任务验收。
- 保留独立审查升级策略但默认不启用；无强制预算上限、无自动返工。
- 原始六工具入口与历史版本测试保留，新入口使用完整流程工具。

## 0.3.0 Beta 4
- 经济规划明确展示五档任务数、占比、模型及 Token 区间，未使用档也展示。
- 重型任务按难度设置默认等待时间（15/45/120 分钟）；本地显式 timeout_s 仍有效，可经用户确认升级。执行中提供事件进度、会话和终态/退出码诊断；超时不得自动重发。
- 对 Codex/Claude 的全部需求、执行步骤进行更严格英文校验，阻止用新增反引号掩盖中文指令；派单前再次核验并保存实际输入回执/hash。DSH 保留中文。
- 无成功终态、超时等不再误报登录故障；无额外模型成本的失败验收记录。

## 0.3.0 Beta 6 · 后台双向反馈版
- 根据用户最新选择，以 Beta 4 的真实后台 CLI 派发与回执为基础，不要求 Codex 桌面发送或复制会话链接。
- 取消简单/中等/复杂三档等待限制，所有任务默认统一 6 小时兜底；CLI 提前结束则立即返回结果、真实可用状态和 Token。此限制并非预计任务耗时或预算上限。
- 本地 timeout_s 明确配置仍有效，可经本人同意迁移为 null；支持自行设置 5–86400 秒（最多 24 小时）。不自动重发失败或超时任务。
- 保留经济五档分布、英文派单回执、可选任务验收、额度估计。安装识别已知 B3/B4/B5 技能并备份。

## 0.3.0 Beta 7
- 重型计划先明确中文提示词优化，逐项呈现原始中文、优化中文、优化说明、实际英文和根据英文独立回译的中文；DSH 展示中文优化前后及实际中文。
- 核心工具生成可直接展示的核验报告与本地 Markdown 完整稿，审批绑定核验内容；缺字段、检查失真、稿件改动必须重新规划。无新增模型调用；仍由宿主语义自检，不声称数学证明语义等价。
- 保持 Beta 6 后台 CLI、6 小时统一兜底、经济五档、预算和任务验收行为，不变更用户账号。
