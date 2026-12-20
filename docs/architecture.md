# v0.2.0 运行手册

## 规划与修改

宿主负责自然语言拆解。MCP 在本地执行规则路由、估算、状态校验、文件统计和报告生成。所有步骤默认使用当前工作区。下面是一份可传给 plan_task 的 JSON，模型名仅作示意。

```json
{
  "goal": "核对订单并修复导出",
  "options": {"strategy":"balanced","main_model":"model-A","planning_tokens":400,"reserve_percent":20,"model_budgets":{"model-A":10000}},
  "budget_tokens": 20000,
  "context_paths":["orders.csv"],
  "tasks":[
    {"id":"T0","execution":"local","title":"核对行数","operation":"count_lines","path":"orders.csv"},
    {"id":"T1","execution":"dispatch","title":"定位问题","tier":"anschauung","depends_on":["T0"],"acceptance":"返回缺失编号","input_tokens":1600,"output_tokens":400,"overhead_tokens":400},
    {"id":"T2","execution":"dispatch","title":"修复并测试","tier":"tat","slot":"flagship","depends_on":["T1"],"acceptance":"产出测试报告","estimated_task_tokens":5000},
    {"id":"T3","execution":"main","title":"交付摘要","depends_on":["T2"]}
  ]
}
```

单行调整用 `revise_plan` 传入以下参数。模型未声明支持的强度会被拒绝。修改编号、删除或添加任务要提交完整 tasks，保持依赖图有效。替换总工作量会清掉旧的输入输出拆分。全量 tasks 和 changes 不可混用。

```json
{"plan_id":"替换为最新计划编号","changes":{"T2":{"slot":"economy","effort":"high"}},"options":{"reserve_percent":15}}
```

## 估算与实测

| 档位 | 均衡槽位 | 均衡强度 | OpenCode 参考开场 Token |
|---|---|---|---:|
| 理性 vernunft | economy | highest | 160 |
| 直观 anschauung | economy | highest | 1,143 |
| 行动 tat | economy | highest | 2,090 |
| 技艺 technik | flagship | middle | 7,815 |
| 此在 dasein | flagship | highest | 32,582 |

- economy 将前四档优先放在经济槽，前两档用最低强度，下一对用中档。quality 将第三档起放在旗舰槽并请求最高强度。显式 slot、effort 优先。不同策略的模型总量可能相同，不能预设节省比例。经济槽与旗舰槽可以相同。
- 主对话保持原模型，不承诺为 main 切换。未指定 main_model 就单列未指定。local 仅允许工作区内普通文件的 count_lines 和 file_size，分别按二进制 LF 行数和字节数统计。拒绝绝对路径、越界和符号链接。不会按自然语言运行任意命令。
- input_tokens 与 output_tokens 成对出现，均不含开场。缓存读包含于输入，推理包含于输出。未知时默认用 estimated_task_tokens（缺省 1,500）的约 75% 和 25%。开场只给派单行加一次，其他宿主应按实情填写 overhead_tokens。主对话已消耗的规划估算单列 planning_tokens，缺失则不计入。
- 总量为规划加各行输入、开场和输出。按模型合计。同一模型名合并。预算为软提示，预留默认 20%，单步参考 60,000，总参考 200,000。model_budgets 的键需匹配确切模型名。预算超额不自动中断宿主。
- 可在 .stabschef/local.yaml 合并下列**虚构费率**，每百万 Token 为一单位。input 是普通输入价，cached 缺省按 input，output 包含推理。只汇总单价齐全的任务部分，不含规划与预留。订阅用量无固定换算时不要设置价格。

```yaml
pricing:
  unit: 示例单位
  per_million:
    model-A: {input: 2, cached: 0.5, output: 8}
    model-B: {input: 1, cached: 0.2, output: 4}
```

## 运行和恢复

- 新计划 pending。revise_plan 会生成新编号，旧版 superseded。approve_plan 按确认写入本地槽位和分档。用户当场修改选择时，可能先保存偏好并返回 pending 的新版，仍然不执行。执行前重新计算配置、适配器、任务与预算指纹。运行中禁止改版和重复启动。
- approved 只可启动一次。任务 pending → issued → succeeded / failed，失败传递到下游 blocked。local 在依赖满足时直接走到终态。没有剩余项时运行 succeeded 或 partial，对应计划 executed 或 partial。执行只回传新发任务，跨进程使用本地文件锁。每次变更都写台账。文件独立原子替换，不提供跨文件事务，宿主进程外部副作用也无法回滚。
- 有依赖时传入上游结论（每项最多 350 字符）与报告路径。依赖成功只说明宿主已回报；文件存在与非空检查不能证明内容正确。遇到进程退出，运行 `stabschef status --workspace . --plan-id PLAN_ID`。按台账核对 issued 任务的真实状态，已完成的回填，无法确认的标为失败并另建计划。终态台账能修正仍显示 running 的计划。
- `record_task_result` 示例为 `{"plan_id":"PLAN_ID","task_id":"T1","status":"succeeded","summary":"定位到订单 102","tokens":{"input":1400,"cache_read":400,"output":300,"reasoning":100},"actual_model":"model-A"}`。只填宿主回报的增量。tokens.total 可以单独使用。范围缺失时不给总数。实际 Token 与预测总量分列。成本 cost 保持原始回报。
- 校准按宿主、执行方式、档位、模型和请求强度分组。成功、确认实际模型与计划一致、回报完整且未手填输入输出拆分时才采样。扣除预计开场后与原工作量比较，保留最近 30 条，3 条起取中位数并限制在 0.5–2 倍。统计量在出计划时冻结，不因后续记录改变旧批准。可备份后移走 usage.json 重新积累。
- 记录在 .stabschef/plans/ 的 JSON 和 HTML、runs/ 下的 ledger.json、report.html、prompts/ 和 outputs/。可能含项目路径和内容，避免提交到公共仓库。保留需要的记录后再迁移。

## 宿主与权限

1. 模型目录优先 STABSCHEF_CATALOG_FILE，然后项目 .stabschef/catalog.json，最后尝试宿主探测。示例 `[{"id":"model-A","variants":["low","high"]},{"id":"model-B","variants":["low","high"]}]`。可在 local.yaml 设置 `model_slots: {economy: model-B, flagship: model-A}`。模型目录的价格和名称只是启发式推荐。
2. MCP 绑定只向对应档位提示允许的服务器。未知用途推荐 unused。宿主最终决定可见工具、网络和写入权限。Codex 的 `adapters: {codex: {fork_turns: none}}` 用于已确认支持独立会话的构建，默认沿用 all。两者都要核验当前工具说明。不要强行用不兼容参数执行。
3. STABSCHEF_APPROVAL=terminal 时，MCP 会拒绝 approve_plan。确认配置后在相同工作区的独立终端运行 `stabschef approve PLAN_ID --workspace . --host codex`，审阅并输入编号。该命令采用所示推荐。返回 pending 时须重新检查。能修改工作区、运行终端的宿主不在这种隔离的保护范围内。
4. 只在信任的项目中启动。命令行的 status 和服务初始化会创建本地状态。模型任务由现有宿主执行。外部进程使用独立的[显式模式](../external/README.md)。
