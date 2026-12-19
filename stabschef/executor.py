"""Native same-agent dispatch.

Stabschef does NOT launch external agent CLIs any more. `execute_plan` merely
prepares a run and returns native dispatch orders: the main agent executes each
order with its own host-native subagent tool (OpenCode `subagent`, Codex
`spawn_agent`, ...), then reports the result through `record_task_result`.
Only the model / effort / prompt / tool whitelist differ per task — the agent
runtime stays the same.
"""

from __future__ import annotations

import json
import os
import time
from pathlib import Path
from typing import Any

from .adapters import get_adapter
from .adapters.base import build_task_prompt, safe_output_rel
from .config import runs_dir
from .host_limits import host_limitations
from .ledger import write_ledger
from .service import compose_plan
from .util import atomic_write_text, now_iso, read_json, short_hash, write_json

_OK = {"succeeded", "success", "ok", "done"}
_FAIL = {"failed", "failure", "error"}


def _counts(tasks: list[dict[str, Any]]) -> dict[str, int]:
    out: dict[str, int] = {}
    for t in tasks:
        s = str(t.get("status", ""))
        out[s] = out.get(s, 0) + 1
    return out


def _dispatch_ids(run: dict[str, Any]) -> set[str]:
    return {t["id"] for t in run["tasks"] if t.get("execution") == "dispatch"}


def _ready_orders(run: dict[str, Any]) -> list[dict[str, Any]]:
    tasks = {t["id"]: t for t in run["tasks"]}
    disp = _dispatch_ids(run)
    ready: list[dict[str, Any]] = []
    for order in run.get("orders") or []:
        rec = tasks.get(order["task_id"])
        if not rec or rec.get("status") != "pending":
            continue
        deps = [d for d in (order.get("depends_on") or []) if d in disp]
        if all(tasks.get(d, {}).get("status") == "succeeded" for d in deps):
            ready.append(order)
    return ready


def _render_order(order: dict[str, Any]) -> list[str]:
    lines: list[str] = []
    tid = order["task_id"]
    eff = f"#{order['effort']}" if order.get("effort") else ""
    lines.append(f"#### {tid} · {order.get('tier')}（{order.get('tier_title', '')}） · {order.get('model') or '—'}{eff}")
    lines.append(f"- 交给原生工具：`{order.get('tool')}`")
    deps = ", ".join(order.get("depends_on") or []) or "—"
    lines.append(f"- 依赖：{deps} ｜ 产出：`{order.get('output')}`")
    for note in order.get("notes") or []:
        lines.append(f"- 注意：{note}")
    lines.append("- 参数（原样传给上面的原生工具；`params.prompt` 就是完整提示词）：")
    lines.append("```json")
    lines.append(json.dumps(order.get("params") or {}, ensure_ascii=False, indent=2))
    lines.append("```")
    return lines


def _render_task_table(run: dict[str, Any]) -> list[str]:
    lines = ["| 编号 | 子任务 | 档位 | 模型#强度 | 状态 | 依赖 | 会话 / 产出 |", "|---|---|---|---|---|---|---|"]
    for t in run["tasks"]:
        eff = f"#{t['effort']}" if t.get("effort") else ""
        deps = ", ".join(t.get("depends_on") or []) or "—"
        extra = t.get("session_id") or t.get("output") or "—"
        status = t.get("status", "")
        if t.get("error"):
            status += f"（{str(t['error'])[:80]}）"
        lines.append(
            f"| {t['id']} | {t.get('title', '')[:36]} | {t.get('tier', '')} | {(t.get('model') or '—')}{eff} | {status} | {deps} | `{extra}` |"
        )
    return lines


def _summary_markdown(run: dict[str, Any], ready_orders: list[dict[str, Any]] | None = None) -> str:
    lines: list[str] = []
    if run.get("state") == "running":
        lines.append(f"### 同 Agent 原生派单 · `{run['run_id']}`（计划 `{run['plan_id']}`）")
        lines.append("")
        lines.append(
            "**请用你自己宿主原生的子代理 / 同会话模型切换工具执行下面的派单，不要启动外部 CLI，也不要把活交给别的 Agent 软件。**"
        )
        lines.append("")
        lines.extend(_render_task_table(run))
        lines.append("")
        ready = ready_orders if ready_orders is not None else _ready_orders(run)
        if ready:
            lines.append(f"#### 现在可以派的任务（{len(ready)} 个）")
            lines.append("")
            for order in ready:
                lines.extend(_render_order(order))
                lines.append("")
        else:
            lines.append("#### 现在没有可派的任务（等待前置任务成功或全部已记录）")
            lines.append("")
        lines.append("#### 派完之后怎么做")
        lines.append("")
        lines.append(
            "每完成一个子任务（成功或失败都要记），调用 `record_task_result`："
            "`plan_id`、`task_id`、`status`（`succeeded` 或 `failed`）、`summary`（一两句结论）、"
            "可选 `output` / `session_id` / `tokens` / `cost` / `error`。"
            "不知道 token 就不要传，绝不要估算。"
        )
        lines.append("`record_task_result` 会返回下一批可派任务；后置任务必须等前置任务成功记录后才能派。")
        lines.append("`execution=main` 的行由主对话自己完成，不需要记录。")
        manual = [t["id"] for t in run["tasks"] if t.get("status") == "manual"]
        if manual:
            lines.append(f"主对话自办（不计入子代理消耗，请先自己做完）：{', '.join(manual)}")
    else:
        lines.append(f"### 执行结果 · `{run['run_id']}`（{run.get('state')}）")
        lines.append("")
        lines.extend(_render_task_table(run))
        lines.append("")
        manual = [t["id"] for t in run["tasks"] if t.get("status") == "manual"]
        if manual:
            lines.append(f"主对话自办：{', '.join(manual)}")
        lines.append(f"检查页（脚本生成，0 token）：`{run.get('report_path', '')}`")
    return "\n".join(lines).strip() + "\n"


def _write_run(run_dir: Path, run: dict[str, Any]) -> None:
    run["counts"] = _counts(run["tasks"])
    paths = write_ledger(run_dir, run)
    run["report_path"] = paths["report"]
    run["ledger_path"] = paths["ledger"]


def execute_plan(service: Any, plan_id: str) -> dict[str, Any]:
    plan = service.load_plan(plan_id)
    if plan.get("status") != "approved":
        raise ValueError(
            f"计划 {plan_id} 当前状态是 {plan.get('status')}，只有已批准（approved）的计划才能执行；请先 approve_plan"
        )
    current = compose_plan(
        workspace=service.workspace,
        host=service.host,
        state=service.state,
        local=service.local,
        tiers_doc=service.tiers_doc,
        rules=service.rules,
        goal=plan.get("goal", ""),
        tasks=plan.get("task_inputs") or [],
        context_paths=plan.get("context_paths") or [],
        budget_tokens_arg=plan.get("budget_tokens_arg"),
    )
    if current["fingerprint"] != plan.get("fingerprint"):
        raise ValueError("计划批准后本地配置或规则被改动过，指纹不一致；请重新 plan_task / approve_plan")

    host = service.host
    adapter = get_adapter(host)
    if adapter is None or not hasattr(adapter, "build_order"):
        raise ValueError(
            f"宿主 {host!r} 没有已登记的原生派单适配器（可用: opencode / codex / claude-code / dsh）；请设置 STABSCHEF_HOST 后重试。"
        )
    unresolved = [r["id"] for r in plan["tasks"] if r.get("execution") == "dispatch" and not r.get("resolved")]
    if unresolved:
        raise ValueError("以下要派出的子任务还没解析出模型: " + ", ".join(unresolved))

    started_at = now_iso()
    run_id = "run_" + time.strftime("%Y%m%dT%H%M%S", time.gmtime()) + "_" + short_hash(plan_id + started_at, 6)
    run_dir = runs_dir(service.workspace) / run_id
    run_dir.mkdir(parents=True, exist_ok=True)
    local = service.local
    context_paths = list(plan.get("context_paths") or [])
    order_pos = {tid: i for i, tid in enumerate(plan.get("order") or [t["id"] for t in plan["tasks"]])}

    orders: list[dict[str, Any]] = []
    records: dict[str, dict[str, Any]] = {}
    for row in plan["tasks"]:
        tid = row["id"]
        if row.get("execution") != "dispatch":
            records[tid] = {
                "id": tid,
                "title": row.get("title", ""),
                "tier": row.get("tier", ""),
                "tier_title": row.get("tier_title", ""),
                "model": row.get("model"),
                "effort": row.get("effort"),
                "execution": "main",
                "depends_on": list(row.get("depends_on") or []),
                "status": "manual",
                "session_id": None,
                "tokens": None,
                "cost": None,
                "output": "",
                "summary": "",
                "error": "",
                "note": "主对话自办；请在派单前先自己完成",
            }
            continue
        rel = safe_output_rel(row.get("output"), tid)
        abs_out = str(run_dir / rel)
        prompt_path = run_dir / "prompts" / f"{tid}.md"
        prompt_text = build_task_prompt(
            task=row,
            run_id=run_id,
            workspace=str(service.workspace),
            output_abs=abs_out,
            context_paths=context_paths,
        )
        atomic_write_text(prompt_path, prompt_text)
        order = adapter.build_order(
            tier_id=row["tier"],
            resolved={"model": row.get("model"), "effort": row.get("effort")},
            task=row,
            prompt=prompt_text,
            run_id=run_id,
            output_rel=rel,
            output_abs=abs_out,
            workspace=str(service.workspace),
            local=local,
        )
        order = dict(order)
        order.update(
            {
                "task_id": tid,
                "title": row.get("title", ""),
                "tier": row["tier"],
                "tier_title": row.get("tier_title", ""),
                "model": row.get("model"),
                "effort": row.get("effort"),
                "depends_on": list(row.get("depends_on") or []),
                "output": rel,
                "output_abs": abs_out,
                "prompt_file": f"prompts/{tid}.md",
            }
        )
        order["notes"] = list(order.get("notes") or []) + [f"宿主限制：{x}" for x in host_limitations(host)]
        orders.append(order)
        records[tid] = {
            "id": tid,
            "title": row.get("title", ""),
            "tier": row["tier"],
            "tier_title": row.get("tier_title", ""),
            "model": row.get("model"),
            "effort": row.get("effort"),
            "execution": "dispatch",
            "depends_on": list(row.get("depends_on") or []),
            "status": "pending",
            "session_id": None,
            "tokens": None,
            "cost": None,
            "output": rel,
            "prompt_file": f"prompts/{tid}.md",
            "summary": "",
            "error": "",
            "note": "等待主对话用宿主原生子代理派单",
        }

    orders.sort(key=lambda o: order_pos.get(o["task_id"], 999))
    run: dict[str, Any] = {
        "version": 2,
        "mode": "native",
        "run_id": run_id,
        "plan_id": plan_id,
        "host": host,
        "goal": plan.get("goal", ""),
        "started_at": started_at,
        "finished_at": None,
        "state": "running",
        "budget": plan.get("budget", {}),
        "orders": orders,
        "tasks": [records[r["id"]] for r in plan["tasks"]],
    }
    _write_run(run_dir, run)

    plan["status"] = "running"
    plan["run_id"] = run_id
    plan["started_at"] = started_at
    saved_plan = service._save_plan(plan)

    run["ready_orders"] = _ready_orders(run)
    run["summary_markdown"] = _summary_markdown(run, run["ready_orders"])
    run["plan_status"] = saved_plan.get("status")
    return run


def record_task_result(
    service: Any,
    plan_id: str,
    task_id: str,
    status: str,
    *,
    summary: str | None = None,
    output: str | None = None,
    session_id: str | None = None,
    tokens: Any = None,
    cost: Any = None,
    error: str | None = None,
) -> dict[str, Any]:
    plan = service.load_plan(plan_id)
    if plan.get("status") != "running" or not plan.get("run_id"):
        raise ValueError(f"计划 {plan_id} 不在执行中（当前状态 {plan.get('status')}）；请先 execute_plan")
    run_dir = runs_dir(service.workspace) / plan["run_id"]
    run = read_json(run_dir / "ledger.json", None)
    if not isinstance(run, dict):
        raise ValueError(f"找不到执行记录 {run_dir / 'ledger.json'}")

    raw_status = str(status or "").strip().lower()
    if raw_status in _OK:
        st = "succeeded"
    elif raw_status in _FAIL:
        st = "failed"
    else:
        raise ValueError("status 只能是 succeeded 或 failed")

    tasks = {t["id"]: t for t in run["tasks"]}
    rec = tasks.get(task_id)
    if rec is None:
        raise ValueError(f"未知任务 {task_id}；本计划任务有: {', '.join(tasks)}")
    if rec.get("execution") != "dispatch":
        raise ValueError(f"{task_id} 是主对话自办（main）任务，不需要也不能用 record_task_result 记录")
    if rec.get("status") != "pending":
        raise ValueError(f"{task_id} 已经记录过（当前状态 {rec.get('status')}），不能重复记录")

    disp = _dispatch_ids(run)
    deps = [d for d in (rec.get("depends_on") or []) if d in disp]
    if st == "succeeded":
        for d in deps:
            if tasks.get(d, {}).get("status") != "succeeded":
                raise ValueError(
                    f"{task_id} 的前置任务 {d} 还没有成功记录（当前 {tasks.get(d, {}).get('status')}）；请先完成并记录前置任务"
                )

    rec["status"] = st
    if summary is not None:
        rec["summary"] = str(summary)[:8000]
    if output:
        rec["output"] = str(output)
    if session_id:
        rec["session_id"] = str(session_id)
    if tokens is not None:
        if not isinstance(tokens, dict):
            raise ValueError("tokens 必须是对象，例如 {\"input\": 123, \"output\": 45}")
        rec["tokens"] = tokens
    if cost is not None:
        rec["cost"] = cost
    if st == "succeeded":
        rec["error"] = ""
        rec["note"] = "主对话已记录"
    else:
        rec["error"] = str(error or "子代理报告失败")[:2000]
        rec["note"] = "主对话已记录（失败）"
        # Any still-pending dependents can never run: mark them blocked (transitively).
        changed = True
        while changed:
            changed = False
            for t in run["tasks"]:
                if t.get("execution") == "dispatch" and t.get("status") == "pending":
                    tdeps = [d for d in (t.get("depends_on") or []) if d in disp]
                    bad = [d for d in tdeps if tasks.get(d, {}).get("status") in ("failed", "blocked")]
                    if bad:
                        t["status"] = "blocked"
                        t["error"] = f"前置任务未成功: {', '.join(bad)}"
                        t["note"] = "自动跳过（前置任务失败）"
                        changed = True

    pending = [t for t in run["tasks"] if t.get("execution") == "dispatch" and t.get("status") == "pending"]
    if not pending:
        disp_tasks = [t for t in run["tasks"] if t.get("execution") == "dispatch"]
        all_ok = all(t.get("status") == "succeeded" for t in disp_tasks)
        run["state"] = "succeeded" if all_ok else "partial"
        run["finished_at"] = now_iso()
        plan["status"] = "executed" if all_ok else "partial"
        plan["executed_at"] = run["finished_at"]
        plan["run_id"] = run["run_id"]
        service._save_plan(plan)
    else:
        run["state"] = "running"

    _write_run(run_dir, run)
    ready = _ready_orders(run)
    run["ready_orders"] = ready
    run["summary_markdown"] = _summary_markdown(run, ready)
    run["plan_status"] = plan.get("status")
    return run
