# 外部 CLI · 可选兼容入口

常规 MCP 使用原生派单。外部执行显式启动另一进程，需要独立审阅可执行文件、参数、工作区、权限和成本。旧计划不能当作新版本的执行授权。

- 仅支持纯 dispatch 任务。默认 native 计划只能预演外部命令，不得用于真正的外部运行。
- 需要外部运行时，在独立可信工作区的 .stabschef/local.yaml 设置 `execution_mode: external_cli` 后重新规划和批准。不要在服务端自动切换。原生 execute_plan 会拒绝外部计划。
- 预演使用 `python -m external.runner --workspace . --host codex --plan-id PLAN_ID --dry-run`。会写入预演记录，计划仍为 approved。确认后去掉 --dry-run 即启动真实进程，可能产生费用。支持 codex、opencode、claude-code、dsh。没有 MiniMax 外部适配器。
- Codex 和 DSH 的最高档默认 workspace-write，Claude Code 动手档及以上使用 default。宿主设置与自定义参数可能覆盖限制。外部脚本的权限和日志需单独管理。只测试了命令生成和预演，未调用真实供应商。外部台账保留兼容格式，完整的校准和回填功能请使用原生流程。
