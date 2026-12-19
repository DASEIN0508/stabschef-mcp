# External Agent CLI mode（保留的外部派单模式）

这是**另一条路线**，和主路线（同一个 Agent 里换模型）分开保存：由外部脚本启动**另一个 Agent 的 CLI 进程**
（`codex exec`、`dsh headless`、`claude -p`、`opencode run`）来执行已批准计划里的子任务。

> 默认的 MCP 流程（`execute_plan` → `record_task_result`）**不会**用到这个文件夹。
> 这是给“需要借用别的 Agent 的运行时/工具”时用的可选模式，单独放在 `external/` 里保留。

## 之前实测过什么（2026-12-19，本机 Windows，最小任务「只回 OK」，`tat` 档 `deepseek-flash#max`）

| 适配器 | 当时结果 |
|---|---|
| `codex.py` → `codex exec --json … -` | ✅ 成功（约 12 秒返回 OK，解析 `thread_id`，token 回填：16,690 输入 / 406 输出 / 341 思考 / 16,384 缓存） |
| `dsh.py` → `dsh --profile headless --patch <overlay> --json --permission-mode … -` | ✅ 成功（10.67 秒返回 OK，解析 `sessionId`，两步用量合计输入 7,139 / 输出 1,410 / 缓存读 8,192；overlay 打开了本地凭据插件并覆盖模型/强度） |
| `claude_code.py` | 命令构造按 `claude --help` 写，**未实机验证**（按用户要求跳过） |
| `opencode.py` | 顶层的独立会话命令，**未用这个 runner 实跑过** |

## 怎么用

1. 照常通过 Stabschef MCP 出计划并批准（`plan_task` → `approve_plan`），拿到 `plan_id`。
2. 不用 MCP 的 `execute_plan`（那是原生同 Agent 路线），改成在仓库目录运行：

```bash
uv run python -m external.runner --workspace <项目目录> --plan-id <plan_id> --host codex
# 或者 --host dsh / claude-code / opencode；加 --dry-run 只演练不启动进程
```

或者从 Python 调 `external.runner.run_plan(service, plan_id, dry_run=False)`。

命令参数在 `<项目>/.stabschef/local.yaml` 的 `adapters.<host>` 里配：

```yaml
adapters:
  codex:
    command: "C:\\Program Files\\WindowsApps\\OpenAI.Codex_...\\app\\resources\\codex.exe"   # 或 PATH 里的 codex
    sandbox: { dasein: workspace-write }   # 可选覆盖
    timeout_s: 1800
  dsh:
    command: "C:\\Users\\w\\AppData\\Local\\Programs\\DeepSeek Harness\\resources\\runtime\\cli\\bin\\dsh.cmd"
    provider: deepseek-official
    timeout_s: 600
  claude-code:
    command: claude
    mcp_definitions: {}       # 若某档绑定了 MCP，这里放原始定义才能 --strict-mcp-config 只加载它
  opencode:
    command: opencode-cli
```

## 注意

- 这是**跨 Agent** 路线：子任务跑在 Codex / DSH 等自己的提示词、工具循环里，跟主对话不是同一个运行时。结果质量、权限、会话记录、token 采集都和主路线不同。
- 它**同样遵守计划闸门**：只接受 `status=approved` 且指纹一致的计划；执行后会写同样的 `ledger.json` / `report.html`，并把计划标成 `executed` / `partial`。
- DSH 的 `--patch` overlay 写在本次 run 的 `patches/<T>.yml`，不改用户 profile；依赖 DSH 本地凭据插件能读到桌面端已存的 Key，读不到时请导出 `DEEPSEEK_API_KEY`。
