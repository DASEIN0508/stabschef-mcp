"""Deterministic comparisons. The host supplies tasks, main model and optional estimates."""
from __future__ import annotations

import math
from pathlib import Path
from statistics import median

from .storage import checked_path
from .tiers import pick_effort
from .util import read_json

STRATEGIES = {"economy": "经济", "balanced": "均衡", "quality": "质量"}
EXTRAS = {"slot", "effort", "input_tokens", "output_tokens", "cached_tokens",
          "reasoning_tokens", "overhead_tokens", "operation", "path"}


def integer(x, name, minimum=0):
    if type(x) is not int or x < minimum or x > 10**12:
        raise ValueError(f"{name} 必须是 {minimum} 至 10^12 的整数")
    return x


def options(settings):
    result = dict(strategy="balanced", reserve_percent=20, planning_tokens=None,
                  main_model=None, model_budgets={})
    if settings:
        if not isinstance(settings, dict) or set(settings) - set(result):
            raise ValueError("未知规划选项")
        result.update(settings)
    if result["strategy"] not in STRATEGIES:
        raise ValueError("strategy 应为 economy / balanced / quality")
    if integer(result["reserve_percent"], "reserve_percent") > 100:
        raise ValueError("预留比例不得高于 100%")
    if result["planning_tokens"] is not None:
        integer(result["planning_tokens"], "planning_tokens")
    if not isinstance(result["model_budgets"], dict):
        raise ValueError("model_budgets 必须按模型名提供")
    for key, value in result["model_budgets"].items():
        integer(value, key, 1)
    if result["main_model"] is not None and not isinstance(result["main_model"], str):
        raise ValueError("main_model 必须是字符串")
    return result


def extras(task, execution):
    d = {k: task[k] for k in EXTRAS if task.get(k) is not None}
    if execution == "local":
        path = d.get("path", "")
        if set(d) != {"operation", "path"} or d.get("operation") not in {"count_lines", "file_size"}:
            raise ValueError("local 只接受 count_lines / file_size 和工作区相对路径 path")
        if not path or Path(path).is_absolute() or ".." in Path(path).parts or ":" in path:
            raise ValueError("本地操作需要工作区内的相对路径")
        return d
    if "operation" in d or "path" in d:
        raise ValueError("只有 local 可配置 operation 和 path")
    if execution == "main" and ("effort" in d or "slot" in d):
        raise ValueError("主对话沿用当前模型和强度，如需指定请使用 dispatch")
    if d.get("slot", "economy") not in ("economy", "flagship"):
        raise ValueError("slot 必须是 economy 或 flagship")
    for k in d:
        if k.endswith("_tokens"):
            integer(d[k], k)
    if ("input_tokens" in d) != ("output_tokens" in d):
        raise ValueError("input_tokens 与 output_tokens 需要成对提供")
    return d


def measure_file(workspace, task):
    path = checked_path(workspace, workspace / task["path"])
    if not path.is_file():
        raise ValueError("文件不存在或不是普通文件")
    if task["operation"] == "file_size":
        return f"{path.stat().st_size} bytes"
    with path.open("rb") as stream:
        return f"{sum(1 for _ in stream)} lines"


def sample_key(host, execution, tier, model, effort):
    import json
    return json.dumps([host, execution, tier, model, effort], ensure_ascii=False)


def historical_basis(workspace):
    data = read_json(checked_path(workspace, workspace / ".stabschef" / "usage.json"), {})
    return {k: {"ratio": round(max(0.5, min(2, median(v.values()))), 4), "n": len(v)}
            for k, v in data.items() if isinstance(v, dict) and len(v) >= 3}


def _assignment(t, row, strategy, slots, opts):
    if t["execution"] == "local":
        return "local", "本地程序", None
    if t["execution"] == "main":
        return "main", opts["main_model"] or "主对话（未指定）", None
    slot, policy = row["slot"], row["effort_policy"]
    if strategy == "economy" and row["tier"] != "dasein":
        slot = "economy"
        policy = "middle" if row["tier"] in ("tat", "technik") else "lowest"
    elif strategy == "quality":
        if row["tier"] not in ("vernunft", "anschauung"):
            slot = "flagship"
        policy = "highest"
    slot = t.get("slot", slot)
    selected = slots[slot]
    variants = selected.get("variants") or []
    effort = t.get("effort", pick_effort(variants, policy))
    if "effort" in t and effort not in variants and strategy != opts["strategy"]:
        effort = pick_effort(variants,policy)
    elif "effort" in t and effort not in variants:
        raise ValueError(f"{t['id']} 需要先在所选模型的 variants 中声明强度 {effort}")
    return slot, selected.get("model"), effort


def _estimate(task, row, host, model, effort, basis):
    local = task["execution"] == "local"
    fixed = task.get("overhead_tokens", row["baseline_tokens"] if task["execution"] == "dispatch" else 0)
    work = 0 if local else task["estimated_task_tokens"]
    output = task.get("output_tokens", work // 4)
    inp = task.get("input_tokens", work - output)
    cached, reasoning = task.get("cached_tokens", 0), task.get("reasoning_tokens", 0)
    if cached > inp or reasoning > output:
        raise ValueError("缓存读或推理用量不能超过所属输入或输出")
    key = sample_key(host, task["execution"], row["tier"], model, effort)
    history = basis.get(key, {})
    raw = inp + output
    explicit = "input_tokens" in task
    ratio = 1 if explicit else history.get("ratio", 1)
    inp, output = max(cached, round(inp * ratio)), max(reasoning, round(output * ratio))
    if not local and not raw:
        raise ValueError("非本地任务需要正数工作量")
    return dict(input=inp + fixed, output=output, cached=cached, reasoning=reasoning,
                overhead=fixed, total=inp + fixed + output, raw_work=raw,
                samples=history.get("n", 0), factor=ratio,
                source="local" if local else "explicit" if explicit else "history" if history else "heuristic",
                overhead_source="explicit" if "overhead_tokens" in task else
                "OpenCode reference" if fixed else "none")


def compare(rows, tasks, slots, opts, host, basis, limit, per_task):
    plans = []
    selected = None
    for strategy in STRATEGIES:
        by_model = {}
        assignments = []
        planning = opts["planning_tokens"]
        if planning is not None:
            by_model[opts["main_model"] or "主对话（未指定）"] = planning
        for row, t in zip(rows, tasks):
            slot, model, effort = _assignment(t, row, strategy, slots, opts)
            est = _estimate(t, row, host, model, effort, basis)
            label = model or f"待选 {slot}"
            by_model[label] = by_model.get(label, 0) + est["total"]
            assignments.append(dict(id=t["id"], slot=slot, model=model, effort=effort, estimate=est))
        total = sum(by_model.values())
        reserve = math.ceil(total * opts["reserve_percent"] / 100)
        plans.append(dict(strategy=strategy, by_model=by_model, total=total,
                          with_reserve=total + reserve, unresolved=any(not a["model"] for a in assignments)))
        if strategy == opts["strategy"]:
            selected = assignments, plans[-1]
    assignments, chosen = selected
    for row, a, t in zip(rows, assignments, tasks):
        row.update(a)
        row["resolved"] = bool(row["model"])
        row["warnings"] = []
        est = a["estimate"]
        if est["overhead"] > est["total"] - est["overhead"]:
            row["warnings"].append("开场开销大于工作量，建议评估合并到主对话")
        if est["total"] > per_task:
            row["warnings"].append(f"超过单步参考值 {per_task:,}")
        if row["execution"] == "dispatch" and not row["model"]:
            row["warnings"].append("待选择模型")
        if t["execution"] == "local":
            row.update(operation=t["operation"], path=t["path"], tools=[], output="")
    total = chosen["total"]
    fixed = sum(a["estimate"]["overhead"] for a in assignments)
    exceeded = [k for k, amount in opts["model_budgets"].items() if chosen["by_model"].get(k, 0) > amount]
    return dict(per_run_tokens=limit, per_task_tokens=per_task, estimated_fixed_tokens=fixed,
                estimated_work_tokens=total - fixed - (planning or 0), planning_tokens=planning,
                estimated_total_tokens=total, with_reserve=chosen["with_reserve"],
                reserve_percent=opts["reserve_percent"], by_model=chosen["by_model"], strategies=plans,
                over_budget=total > limit, exceeded_models=exceeded,
                over_tasks=[r["id"] for r in rows if r["estimate"]["total"] > per_task])


def cell(value):
    return " ".join(str(value).split()).replace("|", "｜").replace("<", "＜").replace(">", "＞")


def budget_lines(plan):
    b = plan["budget"]
    title = STRATEGIES[plan["options"]["strategy"]]
    result = [f"**{title}方案 · {b['estimated_total_tokens']:,} Token**　含 {b['reserve_percent']}% 预留约 {b['with_reserve']:,}",
              "", "|步骤|任务与验收|执行 · 档位|模型 / 强度|输入（含开场）|输出|合计|前置|",
              "|---|---|---|---|---:|---:|---:|---|"]
    by_id = {r["id"]:r for r in plan["tasks"]}
    for tid in plan["order"]:
        row = by_id[tid]
        est = row["estimate"]
        model = row["model"] or "待选"
        label = " / ".join(filter(None, (model, row["effort"])))
        task = " · ".join(filter(None, (row["title"], row.get("operation"), row.get("path"), row["acceptance"])))
        mode = row["execution"] + (" · " + row["tier_title"] if row["execution"] != "local" else "")
        result.append(f"|{tid}|{cell(task)}|{mode}|{cell(label)}|{est['input']:,}（{est['overhead']:,}）|"
                      f"{est['output']:,}|{est['total']:,}|{', '.join(row['depends_on']) or '—'}|")
    planning = b["planning_tokens"]
    note = "未提供，未计入总数" if planning is None else f"{planning:,}，已计入"
    result.extend(["", f"主对话规划开销 {note}。运行参考值 {b['per_run_tokens']:,}。", "",
                   "|方案|按模型预计 Token|合计|含预留|", "|---|---|---:|---:|"])
    for alt in b["strategies"]:
        parts = " · ".join(f"{cell(k)} {v:,}" for k, v in alt["by_model"].items())
        result.append(f"|{STRATEGIES[alt['strategy']]}|{parts}|{alt['total']:,}|{alt['with_reserve']:,}|")
    result += ["", "开场默认参考 OpenCode，其他宿主可信度低。未拆分的工作量按输入 75%、输出 25% 估算。"
               "缓存与推理分别包含在输入和输出内。估算不能换算成订阅余额。"]
    if b.get("cost_label"):
        result.append(f"任务费用估算 {cell(b['cost_label'])}，仅按本地每百万费率计算，不含规划与预留。")
    if any(t["estimate"]["source"] == "history" for t in plan["tasks"]):
        result.append("已按同宿主、执行方式、档位、模型及强度的本地记录校准。")
    return result


def price_rows(rows, budget, table):
    """Optional estimates from a user-supplied rate card, never subscription balances."""
    if not table:
        return
    unit = table.get("unit")
    if not isinstance(unit,str) or not unit.strip():
        raise ValueError("pricing.unit 应指定费用单位")
    total = 0.0
    complete = True
    for row in rows:
        if row["execution"] == "local":
            continue
        prices = table.get("per_million",{}).get(row["model"])
        if not prices:
            complete = False
            continue
        rates = prices.get("input"), prices.get("output"), prices.get("cached",prices.get("input"))
        if any(type(x) not in (int,float) or not math.isfinite(x) or x < 0 for x in rates):
            raise ValueError("pricing 需要有效的每百万输入和输出单价")
        est = row["estimate"]
        value = ((est["input"] - est["cached"]) * rates[0] + est["output"] * rates[1]
                 + est["cached"] * rates[2])/1_000_000
        row["estimated_cost"] = {"unit":unit,"amount":round(value,9)}
        total += value
    budget["cost_label"] = f"{total:.6f} {unit}" if complete else "缺少部分模型单价，未汇总"
