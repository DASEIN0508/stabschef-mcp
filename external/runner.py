"""External-Agent CLI dispatcher (the preserved alternative to the native route).

Not used by the default MCP flow. Run it manually after approving a plan with
Stabschef's MCP tools / CLI:

    uv run python -m external.runner --workspace <project> --plan-id plan_xxx

It launches external Agent CLIs (Codex / DSH / Claude Code / OpenCode) as
subprocesses, one per dispatch task, writes the same ledger/report format, and
marks the plan executed/partial. All earlier live CLI notes (Codex `exec`,
DSH `--profile headless --patch ...`) belong to this folder.
"""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

from stabschef.adapters.base import build_task_prompt, safe_output_rel
from stabschef.config import runs_dir
from stabschef.ledger import write_ledger
from stabschef.service import StabschefService, compose_plan
from stabschef.util import atomic_write_text, now_iso, short_hash

from uuid import uuid4
from stabschef.storage import serialized
from . import claude_code, codex, dsh, opencode
from .base import CommandSpec

ADAPTERS = {"codex": codex, "claude-code": claude_code, "dsh": dsh, "opencode": opencode}


def _extract_usage(host: str, stdout: str) -> tuple[dict[str, Any] | None, Any]:
    text = stdout or ""
    if host == "codex":
        for line in reversed(text.splitlines()):
            line = line.strip()
            if not line.startswith("{"):
                continue
            try:
                obj = json.loads(line)
            except Exception:
                continue
            if isinstance(obj, dict) and obj.get("type") == "turn.completed" and isinstance(obj.get("usage"), dict):
                u = obj["usage"]
                return {
                    "input": u.get("input_tokens"),
                    "output": u.get("output_tokens"),
                    "reasoning": u.get("reasoning_output_tokens"),
                    "cache_read": u.get("cached_input_tokens"),
                    "cache_write": u.get("cache_write_input_tokens"),
                }, None
    elif host == "dsh":
        totals = {"input": 0, "output": 0, "reasoning": None, "cache_read": 0, "cache_write": 0}
        found = False
        for line in text.splitlines():
            line = line.strip()
            if not line.startswith("{"):
                continue
            try:
                obj = json.loads(line)
            except Exception:
                continue
            if isinstance(obj, dict) and obj.get("phase") == "step_end" and isinstance(obj.get("usage"), dict):
                u = obj["usage"]
                found = True
                totals["input"] += int(u.get("inputTokens") or 0)
                totals["output"] += int(u.get("outputTokens") or 0)
                totals["cache_read"] += int(u.get("cacheReadTokens") or 0)
                totals["cache_write"] += int(u.get("cacheWriteTokens") or 0)
        if found:
            return totals, None
    elif host == "claude-code":
        try:
            obj = json.loads(text)
        except Exception:
            obj = None
        if isinstance(obj, dict):
            u = obj.get("usage") if isinstance(obj.get("usage"), dict) else {}
            tokens = {
                "input": u.get("input_tokens"),
                "output": u.get("output_tokens"),
                "reasoning": None,
                "cache_read": u.get("cache_read_input_tokens"),
                "cache_write": u.get("cache_creation_input_tokens"),
            }
            return (tokens if any(v is not None for v in tokens.values()) else None), (obj.get("total_cost_usd") or obj.get("cost_usd"))
    return None, None


def _last_json_result(host: str, stdout: str) -> str | None:
    text = (stdout or "").strip()
    if not text:
        return None
    if host == "claude-code":
        try:
            obj = json.loads(text)
            if isinstance(obj, dict):
                for key in ("result", "text", "message"):
                    if isinstance(obj.get(key), str) and obj[key].strip():
                        return obj[key].strip()
        except Exception:
            pass
    for line in reversed(text.splitlines()):
        line = line.strip()
        if not line.startswith("{"):
            continue
        try:
            obj = json.loads(line)
        except Exception:
            continue
        if isinstance(obj, dict):
            for key in ("result", "final_message", "finalMessage", "text", "message", "content"):
                v = obj.get(key)
                if isinstance(v, str) and v.strip():
                    return v.strip()
    return text if len(text) <= 20000 else text[-20000:]


def _wrap_cmd(argv: list[str]) -> list[str]:
    if os.name == "nt" and argv and str(argv[0]).lower().endswith((".cmd", ".bat")):
        return ["cmd.exe", "/d", "/c", *[str(a) for a in argv]]
    return [str(a) for a in argv]


def _run_task(*, row, plan, host, adapter, local, workspace, run_dir, run_id, dry_run, timeout_s) -> dict[str, Any]:
    tid = row["id"]
    prompt_path = run_dir / "prompts" / f"{tid}.md"
    rel = safe_output_rel(row.get("output"), tid)
    output_path = run_dir / rel
    prompt_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    task = dict(row)
    task["output_path"] = str(output_path)
    prompt = build_task_prompt(task=task, run_id=run_id, workspace=str(workspace), output_abs="" if row["tier"] in ("vernunft","anschauung") else str(output_path), context_paths=list(plan.get("context_paths") or []))
    atomic_write_text(prompt_path, prompt)
    tier_mcps = [name for name, tier in (local.get("mcp_bindings") or {}).items() if tier == row["tier"]]
    spec: CommandSpec = adapter.build_command(
        tier_id=row["tier"],
        resolved={"model": row.get("model"), "effort": row.get("effort")},
        task=row,
        workspace=str(workspace),
        prompt_file=str(prompt_path),
        output_file=str(output_path),
        run_id=run_id,
        prompt=prompt,
        local=local,
        tier_mcps=tier_mcps,
        run_dir=str(run_dir),
    )
    rec: dict[str, Any] = {
        "id": tid, "title": row.get("title", ""), "tier": row["tier"], "tier_title": row.get("tier_title", ""),
        "model": row.get("model"), "effort": row.get("effort"), "execution": "dispatch", "status": "pending",
        "session_id": None, "tokens": None, "cost": None, "duration_s": None, "output": rel,
        "error": "", "note": "", "notes": list(spec.notes), "command": list(spec.argv), "prompt_file": f"prompts/{tid}.md",
    }
    if dry_run:
        rec["status"] = "dry_run"
        rec["note"] = "dry_run：没有真正启动外部 CLI"
        return rec
    env = os.environ.copy()
    env.update({k: str(v) for k, v in spec.env.items()})
    env["STABSCHEF_WORKSPACE"] = str(workspace)
    started = time.monotonic()
    stdout = stderr = ""
    try:
        proc = subprocess.run(_wrap_cmd(spec.argv), input=spec.stdin, capture_output=True, text=True, encoding="utf-8", errors="replace", cwd=str(workspace), env=env, timeout=timeout_s)
        stdout, stderr = proc.stdout or "", proc.stderr or ""
        rec["status"] = "succeeded" if proc.returncode == 0 else "failed"
        if proc.returncode != 0:
            rec["error"] = (stderr.strip() or stdout.strip() or f"exit code {proc.returncode}")[-2000:]
    except subprocess.TimeoutExpired:
        rec["status"] = "timeout"
        rec["error"] = f"超时（>{timeout_s:.0f}s）"
    except Exception as exc:  # noqa: BLE001
        rec["status"] = "failed"
        rec["error"] = f"启动失败: {exc}"
    rec["duration_s"] = round(time.monotonic() - started, 2)
    logs_dir = run_dir / "logs"
    logs_dir.mkdir(parents=True, exist_ok=True)
    atomic_write_text(logs_dir / f"{tid}.stdout.log", stdout)
    atomic_write_text(logs_dir / f"{tid}.stderr.log", stderr)
    rec["logs"] = {"stdout": f"logs/{tid}.stdout.log", "stderr": f"logs/{tid}.stderr.log"}
    parse = getattr(adapter, "parse_session_id", None)
    rec["session_id"] = parse(stdout) if callable(parse) else None
    rec["tokens"], rec["cost"] = _extract_usage(host, stdout)
    if rec["status"] == "succeeded" and not output_path.exists():
        final = _last_json_result(host, stdout)
        if final:
            atomic_write_text(output_path, final.rstrip() + "\n")
            rec["note"] = "产出文件由宿主 stdout 自动写入"
    return rec


@serialized
def run_plan(service: StabschefService, plan_id: str, dry_run: bool = False, adapter_override: Any = None) -> dict[str, Any]:
    service._reload()
    plan = service.load_plan(plan_id)
    if not dry_run and (plan.get("mode") != "external_cli" or adapter_override is not None):
        raise ValueError("外部运行需独立配置 execution_mode 为 external_cli 后重新规划和批准")
    if any(t["execution"] != "dispatch" for t in plan["tasks"]):
        raise ValueError("外部运行仅支持纯 dispatch")
    if plan.get("status") != "approved":
        raise ValueError(f"计划 {plan_id} 当前状态是 {plan.get('status')}，请先用 plan_task / approve_plan")
    current = compose_plan(
        workspace=service.workspace, host=service.host, state=service.state, local=service.local,
        tiers_doc=service.tiers_doc, rules=service.rules, goal=plan.get("goal", ""),
        tasks=plan.get("task_inputs") or [], context_paths=plan.get("context_paths") or [],
        budget_tokens_arg=plan.get("budget_tokens_arg"), options=plan.get("options"), basis=plan.get("basis"),
    )
    if current["fingerprint"] != plan.get("fingerprint") or any(current[k] != plan[k] for k in ("tasks","order","mode")):
        raise ValueError("计划批准后本地配置或规则被改动过；请重新 plan_task / approve_plan")
    host = service.host
    adapter = adapter_override or ADAPTERS.get(host)
    if adapter is None:
        raise ValueError(f"宿主 {host!r} 没有外部 CLI 适配器（可用: {', '.join(ADAPTERS)}）")
    unresolved = [r["id"] for r in plan["tasks"] if r.get("execution") == "dispatch" and not r.get("resolved")]
    if unresolved:
        raise ValueError("以下任务还没解析出模型: " + ", ".join(unresolved))

    started_at = now_iso()
    run_id = "run_" + uuid4().hex
    run_dir = runs_dir(service.workspace) / run_id
    run_dir.mkdir(parents=True, exist_ok=True)
    if not dry_run:
        plan.update(status="running", run_id=run_id)
        service._save_plan(plan)
    local = service.local
    timeout_s = 1800.0
    try:
        timeout_s = float(((local.get("adapters") or {}).get(host) or {}).get("timeout_s") or timeout_s)
    except (TypeError, ValueError):
        pass
    ok_statuses = {"succeeded", "dry_run"} if dry_run else {"succeeded"}

    by_id = {r["id"]: r for r in plan["tasks"]}
    records: dict[str, dict[str, Any]] = {}
    for r in plan["tasks"]:
        if r.get("execution") != "dispatch":
            records[r["id"]] = {
                "id": r["id"], "title": r.get("title", ""), "tier": r.get("tier", ""), "tier_title": r.get("tier_title", ""),
                "model": r.get("model"), "effort": r.get("effort"), "execution": "main", "status": "manual",
                "session_id": None, "tokens": None, "cost": None, "duration_s": None, "output": "",
                "error": "", "note": "主对话自办",
            }
    for tid in plan.get("order") or [r["id"] for r in plan["tasks"]]:
        r = by_id[tid]
        if r.get("execution") != "dispatch":
            continue
        deps = [d for d in (r.get("depends_on") or []) if by_id.get(d, {}).get("execution") == "dispatch"]
        bad = [d for d in deps if records.get(d, {}).get("status") not in ok_statuses]
        if bad:
            records[tid] = {
                "id": tid, "title": r.get("title", ""), "tier": r.get("tier", ""), "tier_title": r.get("tier_title", ""),
                "model": r.get("model"), "effort": r.get("effort"), "execution": "dispatch", "status": "blocked",
                "session_id": None, "tokens": None, "cost": None, "duration_s": None, "output": f"outputs/{tid}.md",
                "error": f"前置任务未成功: {', '.join(bad)}", "note": "",
            }
            continue
        records[tid] = _run_task(row=r, plan=plan, host=host, adapter=adapter, local=local, workspace=service.workspace, run_dir=run_dir, run_id=run_id, dry_run=dry_run, timeout_s=timeout_s)

    ordered = [records[r["id"]] for r in plan["tasks"] if r["id"] in records]
    counts: dict[str, int] = {}
    for t in ordered:
        counts[t["status"]] = counts.get(t["status"], 0) + 1
    disp = [t["status"] for t in ordered if t.get("execution") == "dispatch"]
    if dry_run:
        state = "dry_run"
    elif all(s == "succeeded" for s in disp):
        state = "succeeded"
    elif any(s == "succeeded" for s in disp):
        state = "partial"
    else:
        state = "failed"
    run = {
        "version": 1, "mode": "external_cli", "run_id": run_id, "plan_id": plan_id, "host": host, "goal": plan.get("goal", ""),
        "started_at": started_at, "finished_at": now_iso(), "dry_run": bool(dry_run), "budget": plan.get("budget", {}),
        "tasks": ordered, "counts": counts, "state": state,
    }
    paths = write_ledger(run_dir, run)
    run["report_path"], run["ledger_path"] = paths["report"], paths["ledger"]
    if not dry_run:
        plan["status"] = "executed" if state == "succeeded" else "partial"
        plan["executed_at"] = run["finished_at"]
        plan["run_id"] = run_id
        service._save_plan(plan)
    lines = [f"### 外部 Agent 派单结果 `{run_id}`（{state}）", ""]
    for t in ordered:
        lines.append(f"- {t['id']} · {t['tier']} · {t.get('model')}#{t.get('effort')} · **{t['status']}**" + (f" · {t['error'][:120]}" if t.get("error") else ""))
    lines.append("")
    lines.append(f"检查页：`{run['report_path']}`")
    run["summary_markdown"] = "\n".join(lines) + "\n"
    return run


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser(description="Stabschef external-Agent CLI dispatcher (optional mode)")
    ap.add_argument("--workspace", default=None)
    ap.add_argument("--host", default=None, choices=list(ADAPTERS.keys()))
    ap.add_argument("--plan-id", required=True)
    ap.add_argument("--dry-run", action="store_true")
    ns = ap.parse_args(argv)
    svc = StabschefService(workspace=ns.workspace, host=ns.host)
    run = run_plan(svc, ns.plan_id, dry_run=ns.dry_run)
    print(run["summary_markdown"])
    print("ledger:", run["ledger_path"])


if __name__ == "__main__":
    main()
