# Stabschef v0.3.8 | 从规划到跨 Agent 委派

**Public Beta / 公开测试版**

这次，我们把幕僚长从五档模型规划器推进为一个更完整的本地 MCP 工作流：在你确认需求、看清预计消耗、核对中文和英文指令之后，再决定是否开工。

### 本次新增（相对公开 v0.2.0）

- 经济与重型双模式：经济模式按五档分配任务，重型模式优先复杂任务的完成度。
- 多宿主 A 端：WorkBuddy、DSH、OpenCode；重型 B 端仅 Codex 或 Claude Code。DSH 不再作为重型外部工作端。
- 重型任务在批准前显示原始中文、优化中文、优化说明、实际英文和中文回译。
- 后台任务返回进度和可核验回执，默认 6 小时兜底；失败和超时不自动重发。
- 可选任务验收只列完成项、缺项与证据，不自动打回或重做。
- Token 区间和订阅百分比预测接口、本地样本校准、安全算术。
- 修复 Windows 安装器对 py 启动器的单一路径依赖；新增 CLI 旧固定路径诊断及经确认的迁移；保留原模型、供应商和账号设置。

### 内测迭代：遇到的问题与改进

- Beta 3：Windows 安装脚本依赖不存在的 Python 启动器；改为优先检测可用的 uv/Python。
- Beta 4–6：经济五档分布补齐；重型尝试过分档等待与桌面交接，最终恢复后台原生 CLI 并统一 6 小时兜底。明确终态、报错、回执；失败不自动重发。
- Beta 7：补全中文提示优化和中英回译，实际英文、核验稿和审批绑定。实机验证暴露出预测偏差与过严的字面检查，列入后续优化。
- Beta 8：调整 A/B 分工，新增 CLI 失效路径诊断及用户确认后的兼容迁移；三个 A 端有不同安装入口。

以上内部构建用于开发验证，不作为独立公开下载版本；之前已公开的 v0.2.0 继续保留。

### 实际验证与限制

Linux 上 81 项自动测试通过；真实 DSH 客户端已调用 MCP，使用本机模拟模型。Codex/Claude CLI 的回执解析在本地模拟环境通过。历史 Beta 3 / Beta 7 的 Windows OpenCode 实机记录已经核对：经济任务交付与重型 Codex 英文派单、560 秒成功终态、逐项验收均有记录。当前发布候选尚需真实宿主回归、账号/供应商与实际节省额度测试。真实重型 CLI 累计 Token 大幅超出预计，绝大部分输入属于缓存；实际费用与订阅扣减未知。后续重点是提升额度预测、完善独立审查与宿主接入体验。

详细阅读 [测试记录](https://github.com/DASEIN0508/stabschef-mcp/blob/v0.3.8/本次验证.md) 与 [路线图](https://github.com/DASEIN0508/stabschef-mcp/blob/v0.3.8/ROADMAP.md)。

### 安装与升级

从 Assets 下载完整 ZIP，解压，运行 01-Install.cmd，选择 A 端与项目；用 02-Verify.cmd 做离线验证，再启用宿主中的 MCP。请先备份旧 .stabschef/，旧计划存档后重新规划。CLI 路径修复和旧超时迁移必须本人确认。首次信任不可跳过。

建议先试规划，不批准外部执行。真实模型调用消耗你所配置的模型或订阅额度。欢迎在 Issues 分享脱敏复现步骤。

---

**English summary:** Economy and Heavy modes, five-tier reporting, three A-side hosts, Codex/Claude Code-only Heavy delegation, bilingual prompt review, background receipts, advisory consumption forecasts, and optional acceptance reports. This is a pre-release with 81 Linux automated tests and a real DSH client using a simulated model. Real Windows OpenCode workflows were recorded on Beta 3 and Beta 7; the current release candidate requires regression testing. Actual billing and savings remain unverified.
