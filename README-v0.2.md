> 历史 0.2.0 入口文档。若需要旧版，请使用 [v0.2.0 发布页](https://github.com/DASEIN0508/stabschef-mcp/releases/tag/v0.2.0) 的指定资产；新完整工作流见 [README](README.md)。不要混用两种入口。

# Stabschef · 幕僚长

**先看每一步用谁、做什么、预计花多少，再决定是否开工。**

[快速演示](#一分钟离线演示) · [宿主接入](adapters/README.md) · [预算与协议](docs/architecture.md) · [变更记录](CHANGELOG.md) · [MIT](LICENSE)

Stabschef 是一个本地 stdio MCP 服务，面向已经在使用编程 Agent 的开发者。主对话提出任务清单，幕僚长生成逐步预算和三种模型分配方案。你可以只改一行，确认后再由宿主执行，最后在本地对照预估与回报。

**v0.2.0 候选版**　Python 3.10+ · PyYAML · 无需为幕僚长配置 API Key。使用宿主模型仍可能消耗额度。

## 一分钟离线演示

在源码根目录打开 PowerShell。以下命令使用独立环境，不改宿主设置。首次安装可能需要下载依赖。

```powershell
py -3 -m venv .venv
.\.venv\Scripts\python.exe -m pip install .
.\.venv\Scripts\stabschef.exe demo --out .\Stabschef-demo
Start-Process .\Stabschef-demo\01-before.html
```

若使用交付包里的 wheel，可将第二行末尾的点换为该 wheel 的路径。macOS / Linux 使用以下命令。

```bash
python3 -m venv .venv
.venv/bin/python -m pip install .
.venv/bin/stabschef demo --out Stabschef-demo
```

按编号打开四份 HTML，分别查看原计划、单步改派、审批和对账。演示只写入新目录，使用临时工作区和模拟宿主，无需登录。重复演示时换一个空缺目录名。演示中的费用、模型选择、任务结果及所有 Token 均为样例。

### 示例 · 导出 CSV 时漏掉最后一笔订单

| 步骤 | 验收目标 | 初始安排 | 修改后 | 预计 Token |
|---|---|---|---|---:|
| T0 | 核对三行源文件 | 本地程序 | 不变 | 0 |
| T1 | 定位缺失的订单 102 | Sol | 不变 | 2,400 |
| T2 | 修复末行导出 | Astra | 不变 | 6,400 |
| T3 | 有无末尾换行均导出两笔 | Astra | Sol | 3,600 |
| T4 | 汇总结果与缺失用量 | 主对话 Astra | 不变 | 800 |

规划另计 400。改派 T3 后，Astra 的预估由 11,200 变成 7,600，Sol 由 2,400 变成 6,000。总量均为 13,600。预留 20% 后为 16,320。演示没有调用这些模型，也没有测量订阅扣减。

## 把它接到 Codex

先在目标项目里忽略 `.stabschef/`，再检查实际路径。以下以在源码目录安装的 Windows 入口为例。

```powershell
.\.venv\Scripts\stabschef-mcp.exe --version
.\.venv\Scripts\stabschef.exe status --host codex --workspace C:\work\demo
```

将以下片段合并到宿主 MCP 配置，保留已有配置并替换两处绝对路径。不要把示例路径当作自己的工作区。

```toml
[mcp_servers.stabschef]
command = "C:/tools/stabschef/.venv/Scripts/stabschef-mcp.exe"
env = { STABSCHEF_HOST = "codex", STABSCHEF_WORKSPACE = "C:/work/demo" }
```

如需额外的交互确认，可在同一 env 表加入 `STABSCHEF_APPROVAL = "terminal"`。把 [SKILL.md](SKILL.md) 放入宿主可识别的技能目录，重启后核对工作区、六个工具、模型目录与已启用的原生工具。MCP 服务按行读取标准输入，直接启动时会等待消息。

> 请先用幕僚长列计划。核对 orders.csv 行数，定位导出缺失的原因，修改导出逻辑并验证两种末尾换行。列出每步模型、强度、输入输出、依赖和验收结果。展示三种分配方案，等我确认。不要自行批准。

不知道模型名时先用 `stabschef_status` 核对。可在项目的 `.stabschef/catalog.json` 放入确切可用的模型 ID 和强度档。目录、模型实际授权和切换能力需要分别核验。某些 Codex 版本无法在继承会话的同时换模型，遇到冲突请停止并改计划。

## 六个工具

| 工具 | 用途 |
|---|---|
| `stabschef_status` | 初始化或刷新本地状态。传 `plan_id` 可查版本与待回填编号 |
| `plan_task` | 生成待审计划、逐步预算、三种方案以及静态 HTML |
| `revise_plan` | 调整单步、策略、预算或整份清单，原版本失效 |
| `approve_plan` | 记录明确同意的版本，若实际任务、分档或预算改变则需重新审阅 |
| `execute_plan` | 处理已就绪的内置统计，发出当前可执行的主对话和派单任务 |
| `record_task_result` | 登记成功或失败、产出及已知用量，解锁后续任务，刷新检查页 |

五档 ID 沿用 `vernunft`、`anschauung`、`tat`、`technik`、`dasein`。指定模型槽位不会自动升级工具权限。只读任务返回摘要，写入任务核对实际非空文件。

## 边界与验证

- 默认审批依赖宿主准确传达用户决定。终端模式会拒绝通过 MCP 批准，仍需信任本机账户、宿主和工作区。静态 HTML 不执行任何操作。
- 预算为软提醒。宿主负责模型、工具权限、上下文与实际花费。幕僚长不能读取订阅余额，无法限制未经过它的调用。没有模型用量就留空。
- 发现不明 MCP 时推荐 `unused`。投递给子任务的工具说明只表达请求范围，仍需在宿主中落实权限。原生路线不拉起外部 CLI。
- 旧版工作区先备份，旧计划仅作存档，请在新版本重新规划。跨宿主切换建议分工作区核对模型与分档。
- 验证命令为 `python -m unittest discover -s tests -v` 和 `python benchmarks/wire.py`。本版在 Linux、Python 3.12 测试，包含实际 stdio 服务和模拟宿主。Windows 与真实宿主组合仍需验收。

更多内容见[配置和排障](docs/architecture.md)、[五个适配器](adapters/README.md)和[独立外部执行说明](external/README.md)。
