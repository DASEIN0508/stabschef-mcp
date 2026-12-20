"""Accounting uses inclusive input/output totals. Never infer measured usage."""
from __future__ import annotations

import math

from .planning import integer, sample_key
from .storage import checked_path
from .util import read_json, write_json


def validate_usage(tokens, cost):
    if cost is not None and not isinstance(cost, str):
        if type(cost) not in (int, float) or not math.isfinite(cost) or cost < 0:
            raise ValueError("费用应为非负数或带单位的文本")
    if tokens is None:
        return
    if not isinstance(tokens, dict) or set(tokens) - {"input","output","reasoning","cache_read","cache_write","total"}:
        raise ValueError("请使用 input、output、total、reasoning、cache_read、cache_write")
    for k, v in tokens.items():
        integer(v, k)
    if "input" in tokens and tokens.get("cache_read",0) + tokens.get("cache_write",0) > tokens["input"]:
        raise ValueError("缓存读写之和不得超过输入")
    if "output" in tokens and tokens.get("reasoning",0) > tokens["output"]:
        raise ValueError("推理 Token 应包含在输出内")
    if "total" in tokens:
        parts = tokens.get("input", 0) + tokens.get("output", 0)
        if parts > tokens["total"] or ("input" in tokens and "output" in tokens and parts != tokens["total"]):
            raise ValueError("总用量与输入输出不一致")


def reconcile(run):
    measured = 0
    known = 0
    missing = 0
    left = 0
    groups = {}
    for task in run["tasks"]:
        usage = task.get("tokens") or {}
        actual = usage.get("total")
        if "input" in usage and "output" in usage:
            actual = usage["input"] + usage["output"]
        estimate = task["estimate"]["total"]
        task["actual_tokens"] = actual
        task["delta_tokens"] = None if actual is None else actual - estimate
        key = task.get("actual_model") or ("本地程序" if task["execution"]=="local" else "实际模型未回报")
        group = groups.setdefault(key, {"reported":0,"missing":0,"projected":0})
        if task["status"] == "blocked":
            continue
        if actual is None:
            left += estimate
            group["projected"] += estimate
            if task["status"] in ("failed","succeeded"):
                missing += 1
                group["missing"] += 1
        else:
            measured += 1
            known += actual
            group["reported"] += actual
            group["projected"] += actual
    b = run["budget"]
    projection = known + left + (b["planning_tokens"] or 0)
    run["accounting"] = dict(reported_task_tokens=known if measured else None,
                             measured_tasks=measured, missing_completed=missing,
                             projected_tokens=projection,
                             remaining_projection=b["per_run_tokens"]-projection,
                             over_reference=projection > b["per_run_tokens"], by_model=groups)


def learn(workspace, run):
    """Update at terminal transitions only. Samples are keyed for idempotent retries."""
    path = checked_path(workspace, workspace/".stabschef"/"usage.json")
    data = read_json(path, {})
    for t in run["tasks"]:
        est = t["estimate"]
        if (t["status"] != "succeeded" or not t["actual_tokens"] or not est["raw_work"]
                or t["execution"] == "local" or est["source"] == "explicit"
                or not t.get("actual_model") or t["actual_model"] != t["model"]):
            continue
        net = t["actual_tokens"] - est["overhead"]
        if net <= 0:
            continue
        key = sample_key(run["host"], t["execution"], t["tier"], t["actual_model"], t["effort"])
        samples = data.setdefault(key,{})
        samples[run["run_id"] + "/" + t["id"]] = round(net/est["raw_work"],6)
        while len(samples)>30:
            samples.pop(next(iter(samples)))
    if data:
        write_json(path, data)
