from __future__ import annotations

import copy
import os
from uuid import uuid4
from .storage import check_id, checked_path, locked, serialized
from .adapters.base import safe_output_rel
from pathlib import Path
from typing import Any

from . import __version__, planning
from .preview import write_preview
from .adapters import adapter_ids, get_adapter
from .catalog import detect_catalog, find_catalog_entry, suggest_slots
from .host_limits import host_limitations
from .config import (
    bootstrap,
    current_mcp_snapshot,
    load_local,
    load_rules,
    load_state,
    local_path,
    normalize_host,
    plans_dir,
    resolve_workspace,
    runs_dir,
    save_local,
    save_state,
)
from .mcp_inventory import UNUSED, suggest_mcp_tier, validate_binding
from .routing import route_tier
from .tiers import TIER_IDS, load_tiers, ordered_tiers, resolve_tier
from .util import canonical_json, now_iso, short_hash, truncate

DEFAULT_PER_TASK_TOKENS = 60000
DEFAULT_PER_RUN_TOKENS = 200000
DEFAULT_ESTIMATED_TASK_TOKENS = 1500


# ---------------------------------------------------------------------------
# Small helpers
# ---------------------------------------------------------------------------


def _task_inputs_from(tasks: list[dict[str, Any]] | None, goal: str) -> list[dict[str, Any]]:
    if not tasks:
        return [{"title": goal, "detail": "", "tier": None, "depends_on": [], "execution": "main"}]
    return tasks


def _normalize_task_inputs(tasks: list[dict[str, Any]] | None, goal: str, rules: dict[str, Any]) -> list[dict[str, Any]]:
    tasks = _task_inputs_from(tasks, goal)
    out: list[dict[str, Any]] = []
    ids: set[str] = set()
    for idx, t in enumerate(tasks):
        if not isinstance(t, dict):
            raise ValueError(f"第 {idx + 1} 个子任务必须是对象")
        title = str(t.get("title") or "").strip()
        if not title:
            raise ValueError(f"第 {idx + 1} 个子任务缺少 title（要做什么）")
        tid = str(t.get("id") or f"T{idx + 1}").strip()
        check_id(tid)
        if tid.casefold() in ids:
            raise ValueError(f"子任务编号重复: {tid}")
        ids.add(tid.casefold())
        detail = str(t.get("detail") or "")
        tier_raw = t.get("tier")
        tier_explicit: str | None = None
        if tier_raw:
            tier_explicit = str(tier_raw).strip().lower()
            if tier_explicit not in TIER_IDS:
                raise ValueError(f"{tid} 的 tier 无效: {tier_raw}（可选: {', '.join(TIER_IDS)}）")
        deps_raw = t.get("depends_on") or []
        if isinstance(deps_raw, str):
            deps_raw = [deps_raw]
        deps = [str(d).strip() for d in deps_raw if str(d).strip()]
        execution = t.get("execution")
        if execution is None:
            execution = "dispatch" if bool(t.get("split")) else "main"
        execution = str(execution).strip().lower()
        if execution not in ("main", "dispatch", "local"):
            raise ValueError(f"{tid} 的 execution 只能是 main、local 或 dispatch")
        est = planning.integer(t.get("estimated_task_tokens", DEFAULT_ESTIMATED_TASK_TOKENS), "estimated_task_tokens", 1)
        extra = planning.extras(t, execution)
        output = str(t.get("output") or t.get("output_path") or f"outputs/{tid}.md")
        rel = safe_output_rel(output, tid)
        if any((other["output"].casefold()+"/").startswith(rel.casefold()+"/")
               or (rel.casefold()+"/").startswith(other["output"].casefold()+"/") for other in out):
            raise ValueError(f"产出路径重复 {rel}")
        out.append(
            {
                "id": tid,
                "title": title,
                "detail": detail,
                "acceptance": str(t.get("acceptance") or ""),
                "tier": tier_explicit,
                "depends_on": deps,
                "execution": execution,
                **extra,
                "estimated_task_tokens": est,
                "output": rel,
            }
        )
    # validate dependencies
    id_list = [t["id"] for t in out]
    for t in out:
        for d in t["depends_on"]:
            if d not in id_list:
                raise ValueError(f"{t['id']} 依赖了不存在的任务 {d}")
            if d == t["id"]:
                raise ValueError(f"{t['id']} 不能依赖自己")
    # cycle detection (Kahn)
    indeg = {t["id"]: len(set(t["depends_on"])) for t in out}
    children: dict[str, list[str]] = {t["id"]: [] for t in out}
    for t in out:
        for d in set(t["depends_on"]):
            children[d].append(t["id"])
    queue = [tid for tid, deg in indeg.items() if deg == 0]
    seen = 0
    while queue:
        cur = queue.pop(0)
        seen += 1
        for ch in children[cur]:
            indeg[ch] -= 1
            if indeg[ch] == 0:
                queue.append(ch)
    if seen != len(out):
        raise ValueError("任务依赖有环，无法生成执行顺序")
    return out


def _slot_entry_from_choice(choice: Any, catalog: list[dict[str, Any]]) -> dict[str, Any] | None:
    if choice is None:
        return None
    if isinstance(choice, str):
        model = choice.strip()
        variants: list[str] = []
    elif isinstance(choice, dict):
        model = str(choice.get("model") or "").strip()
        variants = list(choice.get("variants") or [])
    else:
        raise ValueError("model_slots 的每个槽位必须是模型名字符串或 {model, variants} 对象")
    if not model:
        return None
    if not variants:
        entry = find_catalog_entry(catalog, model)
        if entry:
            variants = list(entry.get("variants") or [])
    return {"model": model, "variants": variants}


def _effective_slots(local: dict[str, Any], catalog: list[dict[str, Any]]) -> tuple[dict[str, dict[str, Any]], dict[str, dict[str, Any]]]:
    """Return (effective_slots, status_by_slot).

    effective_slots maps slot -> {model, variants}; status says chosen/suggested/missing.
    """
    suggestions = suggest_slots(catalog)
    chosen = local.get("model_slots") or {}
    effective: dict[str, dict[str, Any]] = {}
    status: dict[str, dict[str, Any]] = {}
    for slot in ("economy", "flagship"):
        raw = chosen.get(slot)
        ent = _slot_entry_from_choice(raw, catalog)
        if ent and ent.get("model"):
            effective[slot] = ent
            status[slot] = {"status": "chosen", "source": "local", **ent}
            continue
        sug = suggestions.get(slot)
        if sug and sug.get("model"):
            ent = {"model": sug["model"], "variants": list(sug.get("variants") or [])}
            effective[slot] = ent
            status[slot] = {
                "status": "suggested",
                "source": "catalog",
                "model": sug["model"],
                "name": sug.get("name", sug["model"]),
                "variants": ent["variants"],
                "reason": sug.get("reason", ""),
                "price_in": sug.get("price_in"),
                "price_out": sug.get("price_out"),
            }
            continue
        effective[slot] = {}
        status[slot] = {"status": "missing", "source": "none", "model": None, "variants": []}
    return effective, status


def _state_catalog(state: dict[str, Any], host: str) -> list[dict[str, Any]]:
    info = (state.get("catalogs") or {}).get(host) or {}
    models = info.get("models") if isinstance(info, dict) else None
    return models if isinstance(models, list) else []


def _order_tasks(tasks: list[dict[str, Any]]) -> list[dict[str, Any]]:
    by_id = {t["id"]: t for t in tasks}
    indeg = {t["id"]: len(set(t.get("depends_on") or [])) for t in tasks}
    children: dict[str, list[str]] = {t["id"]: [] for t in tasks}
    for t in tasks:
        for d in set(t.get("depends_on") or []):
            children[d].append(t["id"])
    queue = [t["id"] for t in tasks if indeg[t["id"]] == 0]
    out = []
    while queue:
        cur = queue.pop(0)
        out.append(by_id[cur])
        for ch in children[cur]:
            indeg[ch] -= 1
            if indeg[ch] == 0:
                queue.append(ch)
    return out


# ---------------------------------------------------------------------------
# Compose plan
# ---------------------------------------------------------------------------


def compose_plan(
    *,
    workspace: Path,
    host: str,
    state: dict[str, Any],
    local: dict[str, Any],
    tiers_doc: dict[str, Any],
    rules: dict[str, Any],
    goal: str,
    tasks: list[dict[str, Any]] | None,
    context_paths: list[str] | None,
    budget_tokens_arg: int | None,
    options=None,
    basis=None,
) -> dict[str, Any]:
    opts = planning.options(options)
    basis = planning.historical_basis(workspace) if basis is None else basis
    goal = str(goal or "").strip()
    if not goal:
        raise ValueError("goal 不能为空：请用一句话说明要完成什么")
    context_paths = [str(p) for p in (context_paths or [])]
    catalog = _state_catalog(state, host)
    tiers = tiers_doc["tiers"]
    normalized = _normalize_task_inputs(tasks, goal, rules)
    effective, slot_status = _effective_slots(local, catalog)

    # Resolve every tier once.
    tier_resolved: dict[str, dict[str, Any]] = {}
    effective_for_resolve = {k: {"model": v.get("model"), "variants": v.get("variants")} for k, v in effective.items()}
    for tid in TIER_IDS:
        tier_resolved[tid] = resolve_tier(tid, tiers_doc, effective_for_resolve, catalog)

    rows: list[dict[str, Any]] = []
    warnings: list[str] = []
    for t in normalized:
        if t.get("tier"):
            rid = {"tier": t["tier"], "rule_id": "explicit", "matched": [], "why": "调用方显式指定"}
        else:
            rid = route_tier(t["title"], t["detail"], rules)
        res = tier_resolved[rid["tier"]]
        row = {
            "id": t["id"],
            "title": t["title"],
            "detail": t["detail"],
            "acceptance": t["acceptance"],
            "tier": rid["tier"],
            "tier_title": tiers[rid["tier"]].get("title", rid["tier"]),
            "tier_english": tiers[rid["tier"]].get("english", ""),
            "rule_id": rid["rule_id"],
            "why": rid["why"],
            "model": res["model"],
            "effort": res["effort"],
            "effort_policy": res["effort_policy"],
            "slot": res["slot"],
            "resolved": res["resolved"],
            "tools": res["tools"],
            "baseline_tokens": res["baseline_tokens"],
            "execution": t["execution"],
            "depends_on": t["depends_on"],
            "estimated_task_tokens": t["estimated_task_tokens"],
            "output": t["output"],
            "warnings": list(res["warnings"]),
        }
        rows.append(row)

    order = [t["id"] for t in _order_tasks(rows)]

    # Budget
    rb = rules.get("budget") or {}
    lb = local.get("budget") or {}
    limit = budget_tokens_arg if budget_tokens_arg is not None else lb.get("per_run_tokens", rb.get("per_run_tokens", DEFAULT_PER_RUN_TOKENS))
    per_run = planning.integer(limit, "per_run_tokens", 1)
    per_task = planning.integer(lb.get("per_task_tokens", rb.get("per_task_tokens", DEFAULT_PER_TASK_TOKENS)), "per_task_tokens", 1)
    budget = planning.compare(rows, normalized, effective, opts, host, basis, per_run, per_task)
    planning.price_rows(rows, budget, local.get("pricing"))
    if budget["over_budget"]:
        warnings.append(f"超过参考值 {per_run:,} Token，仅提示，批准后仍可继续")
    elif budget["with_reserve"] > per_run:
        warnings.append("考虑预留后可能超过运行参考值")
    if budget["exceeded_models"]:
        warnings.append("模型预算超出参考值 " + ", ".join(budget["exceeded_models"]))
    used = {r["slot"] for r in rows if r["execution"] == "dispatch"}
    models_needed = any(slot_status[s]["status"] != "chosen" for s in used)
    servers = current_mcp_snapshot(state, host)
    bindings = local.get("mcp_bindings") or {}
    mcp_view: list[dict[str, Any]] = []
    for srv in servers:
        name = srv.get("name")
        if not name:
            continue
        sug = suggest_mcp_tier(name, srv.get("description", ""))
        binding = bindings.get(name)
        mcp_view.append(
            {
                "name": name,
                "source": srv.get("source", ""),
                "description": srv.get("description", ""),
                "binding": binding,
                "status": "bound" if binding else "unassigned",
                "suggested_tier": sug["tier"],
                "reason": sug["reason"],
            }
        )
    mcp_needed = any(m["status"] == "unassigned" for m in mcp_view)

    for row in rows:
        row["mcp"] = sorted(m["name"] for m in mcp_view
                            if row["execution"] == "dispatch"
                            and (m.get("binding") or m["suggested_tier"]) == row["tier"])
    # Fingerprint source excludes metadata / status.
    if host == "codex" and used:
        fork = local["adapters"].get("codex", {}).get("fork_turns", "all")
        if fork not in ("all", "none"):
            raise ValueError("请先设置有效的 fork_turns")
        warnings.append(f"Codex 请求 fork_turns={fork}，请先确认宿主允许指定模型和强度。继承父历史会增加输入。")
    if used and effective["economy"].get("model") and effective["economy"].get("model") == effective["flagship"].get("model"):
        warnings.append("两个槽位使用同一模型，切换槽位未必改变资源消耗")
    mode = local.get("execution_mode", "native")
    if mode not in ("native","external_cli"):
        raise ValueError("execution_mode 必须是 native 或 external_cli")
    if mode == "external_cli" and any(r["execution"] != "dispatch" for r in rows):
        raise ValueError("外部模式仅支持纯 dispatch 任务")
    fp_src = {
        "mode":mode,
        "version": __version__,
        "workspace": str(workspace),
        "adapters": local.get("adapters", {}),
        "rules": rules,
        "tiers": tiers_doc,
        "servers": sorted((m["name"],m["source"],m["description"],m["suggested_tier"]) for m in mcp_view),
        "goal": goal,
        "host": host,
        "context_paths": context_paths,
        "budget": budget,
        "options": opts,
        "effective_slots": effective,
        "tasks": rows,
        "inputs": normalized,
        "mcp_bindings": {k: bindings.get(k) for k in sorted(bindings)},
        "mcp_unassigned": sorted(m["name"] for m in mcp_view if m.get("status") == "unassigned"),
    }
    fp = short_hash(canonical_json(fp_src), 64)
    plan = {
        "version": 2,
        "mode":mode,
        "tool_version": __version__,
        "plan_id": f"plan_{uuid4().hex}",
        "fingerprint": fp,
        "status": "pending",
        "created_at": now_iso(),
        "updated_at": now_iso(),
        "host": host,
        "goal": goal,
        "context_paths": context_paths,
        "task_inputs": normalized,
        "tasks": rows,
        "order": order,
        "effective_slots": effective,
        "slots": {
            s: {
                "status": slot_status[s]["status"],
                "model": effective.get(s, {}).get("model"),
                "variants": effective.get(s, {}).get("variants", []),
                **(
                    {"reason": slot_status[s].get("reason", ""), "name": slot_status[s].get("name")}
                    if slot_status[s]["status"] == "suggested"
                    else {}
                ),
            }
            for s in ("economy", "flagship")
        },
        "selection": {
            "needed": bool(models_needed or mcp_needed),
            "models_needed": models_needed,
            "mcp_needed": mcp_needed,
            "catalog": catalog,
            "model_slots": slot_status,
            "mcp_servers": mcp_view,
        },
        "budget": budget,
        "options": opts,
        "basis": basis,
        "warnings": warnings,
        "budget_tokens_arg": budget_tokens_arg,
    }
    return plan


# ---------------------------------------------------------------------------
# Rendering
# ---------------------------------------------------------------------------


def _short_model(row: dict[str, Any]) -> str:
    if not row.get("model"):
        return "待选模型"
    eff = row.get("effort")
    return f"{row['model']}{' #' + eff if eff else '（默认强度）'}"


def render_plan_card(plan: dict[str, Any], tiers_doc: dict[str, Any] | None = None) -> str:
    lines: list[str] = []
    status = plan.get("status", "pending")
    lines.append(f"## 计划 `{plan['plan_id']}`（{'等待批准' if status == 'pending' else status}）")
    lines.append("")
    lines.append(f"**目标**　{planning.cell(plan.get('goal', ''))}")
    lines.append("")
    lines.append("**执行方式**　" + ("原生宿主" if plan.get("mode") == "native" else "外部 CLI，将启动独立进程"))
    lines.extend(planning.budget_lines(plan))
    all_warn: list[str] = list(plan.get("warnings") or [])
    for r in plan.get("tasks", []):
        for w in r.get("warnings") or []:
            all_warn.append(f"{r['id']}：{w}")
    if all_warn:
        lines.append("")
        lines.append("**注意**")
        for w in all_warn:
            lines.append(f"- ⚠ {w}")

    sel = plan.get("selection") or {}
    slots = sel.get("model_slots") or {}
    if sel.get("models_needed"):
        lines.append("")
        lines.append("### 五档模型选型（首次请确认）")
        cat = sel.get("catalog") or []
        econ = slots.get("economy") or {}
        flag = slots.get("flagship") or {}
        if not cat and (econ.get("status") == "missing" or flag.get("status") == "missing"):
            lines.append("- 没有探测到模型目录：请直接告诉我两个模型名——**经济槽**（给 Vernunft / Anschauung / Tat 用）和**旗舰槽**（给 Technik / Dasein 用）。")
        else:
            for key, label, usage in (
                ("economy", "经济槽", "Vernunft / Anschauung / Tat（均衡策略默认最高强度，逐项设置优先）"),
                ("flagship", "旗舰槽", "Technik（中间档）、Dasein（最高强度档）"),
            ):
                s = slots.get(key) or {}
                if s.get("status") == "missing":
                    lines.append(f"- **{label}**：尚未选定。用于 {usage}。")
                    continue
                variants = "/".join(s.get("variants") or []) or "未知强度档"
                src = "当前已选" if s.get("status") == "chosen" else "推荐"
                reason = f"；{s.get('reason')}" if s.get("reason") else ""
                lines.append(f"- **{label}**（{usage}）→ {src} `{s.get('model')}`（强度档 {variants}{reason}）")
            if cat:
                lines.append("- 候选模型（来自你本机）：")
                for m in cat[:12]:
                    v = "/".join(m.get("variants") or []) or "无强度档"
                    price = ""
                    if isinstance(m.get("price_in"), (int, float)) and isinstance(m.get("price_out"), (int, float)):
                        price = f"，标价 {m['price_in']}/{m['price_out']}"
                    lines.append(f"  - `{m.get('id')}`（{m.get('name', '')}，强度档 {v}{price}）")
                if len(cat) > 12:
                    lines.append(f"  - …共 {len(cat)} 个")
        lines.append("- 回复「按推荐批准」就采用推荐；想换就说「经济槽用 X」「旗舰槽用 Y」。")

    if sel.get("mcp_needed"):
        lines.append("")
        lines.append("### 已有 MCP 分档（调度建议，工具权限由宿主控制）")
        for m in sel.get("mcp_servers") or []:
            if m.get("status") != "unassigned":
                continue
            lines.append(f"- `{m['name']}` → 建议 **{m['suggested_tier']}**：{m.get('reason', '')}")
        lines.append("- 回复「按推荐批准」就全部按建议分档；也可说「`名字` 放 Tat」「`名字` 不用」。")
    elif (sel.get("mcp_servers") or []):
        # already bound: show compact summary only once there is something to say
        pass

    lines.append("")
    if status == "pending":
        lines.append("> 还没开始执行：你批准之后才会派子代理。批准前主对话不调用 `approve_plan` / `execute_plan`。")
    elif status == "approved":
        lines.append("> 已批准，可以 `execute_plan`。")
    if plan.get("preview_path"):
        lines.append(f"预算报表 `{plan['preview_path']}`")
    return "\n".join(lines).strip() + "\n"


def _with_card(plan: dict[str, Any]) -> dict[str, Any]:
    out = copy.deepcopy(plan)
    out["card_markdown"] = render_plan_card(plan)
    return out


# ---------------------------------------------------------------------------
# Service
# ---------------------------------------------------------------------------


class StabschefService:
    def __init__(
        self,
        workspace: str | Path | None = None,
        host: str | None = None,
        client_info: dict[str, Any] | None = None,
    ) -> None:
        self._explicit_host = host
        self.workspace = resolve_workspace(workspace)
        self.client_info = client_info
        with locked(self.workspace):
            self.host = self._resolve_host()
            self._reload()

    def _resolve_host(self) -> str:
        import os

        if self._explicit_host:
            return normalize_host(self._explicit_host)
        env_host = os.environ.get("STABSCHEF_HOST")
        if env_host:
            return normalize_host(env_host)
        from .config import infer_host_from_client_info

        inferred = infer_host_from_client_info(self.client_info)
        if inferred != "unknown":
            return inferred
        state = load_state(self.workspace)
        return normalize_host(state.get("host") or "unknown")

    def _reload(self) -> None:
        state, local, tiers_doc, catalog = bootstrap(self.workspace, host=self.host)
        self.state = state
        self.local = local
        self.tiers_doc = tiers_doc
        self.catalog = catalog
        self.rules = load_rules(self.workspace)
        if self.host == "unknown":
            self.host = normalize_host(state.get("host") or "unknown")

    # -- plan storage ------------------------------------------------------

    def _plan_path(self, plan_id: str) -> Path:
        check_id(plan_id)
        return checked_path(self.workspace, plans_dir(self.workspace) / f"{plan_id}.json")

    def load_plan(self, plan_id: str) -> dict[str, Any]:
        from .util import read_json

        p = self._plan_path(plan_id)
        plan = read_json(p, None)
        if not isinstance(plan, dict) or plan.get("plan_id") != plan_id:
            raise ValueError(f"找不到计划 {plan_id}；请先调用 plan_task")
        if plan.get("version") != 2:
            raise ValueError("旧版计划仅供存档，请在新版本重新规划")
        return plan

    def _save_plan(self, plan: dict[str, Any]) -> dict[str, Any]:
        from .util import write_json

        clean = {k: v for k, v in plan.items() if k != "card_markdown"}
        clean["updated_at"] = now_iso()
        path = self._plan_path(clean["plan_id"])
        page = path.with_suffix(".html")
        clean["preview_path"] = str(page)
        write_json(path, clean)
        write_preview(page, clean)
        self.state["last_plan_id"] = clean["plan_id"]
        save_state(self.workspace, self.state)
        return _with_card(clean)

    # -- status ------------------------------------------------------------

    @serialized
    def status(self, plan_id=None) -> dict[str, Any]:
        self._reload()
        if plan_id:
            from .executor import load_run
            plan = self.load_plan(plan_id)
            view = {k: plan[k] for k in ("plan_id","status","host","goal")}
            if plan.get("run_id") and plan.get("mode") == "native":
                root, run = load_run(self, plan)
                if run["state"] != "running" and plan["status"] == "running":
                    plan.update(status=run["plan_status"], executed_at=run["finished_at"])
                    self._save_plan(plan)
                    view["status"] = plan["status"]
                view.update({k:run[k] for k in ("run_id","state","counts","report_path","ledger_path","accounting")})
                view["issued"] = [t["id"] for t in run["tasks"] if t["status"] == "issued"]
                view["markdown"] = (f"{plan_id} · {view['status']} · 待回填 {view['issued']}。"
                                    f"请核对宿主记录，禁止重复派单。台账 {view['ledger_path']}")
            else:
                view["markdown"] = render_plan_card(plan)
            return view
        lines: list[str] = []
        host_label = {"codex": "Codex", "claude-code": "Claude Code", "dsh": "DeepSeek Harness (DSH)", "opencode": "OpenCode（参考宿主）", "minimax-code": "MiniMax Code"}.get(self.host, "未识别")
        lines.append(f"**Stabschef 状态** — 宿主：{host_label}；工作区：`{self.workspace}`")
        if self.host == "unknown":
            lines.append("- 未识别宿主：请设置 `STABSCHEF_HOST=codex|claude-code|dsh|minimax-code|opencode`。")
        if self.host not in adapter_ids():
            lines.append(f"- 当前宿主还没有已登记的适配器（可用：{', '.join(adapter_ids())}）；可以先出计划，暂不能派单。")
        lims = host_limitations(self.host)
        if lims:
            lines.append("")
            lines.append("**本宿主已知限制**")
            for lim in lims:
                lines.append(f"- {lim}")

        suggestions = suggest_slots(self.catalog)
        local_slots = self.local.get("model_slots") or {}
        slot_lines = []
        for s in ("economy", "flagship"):
            chosen = local_slots.get(s)
            if chosen:
                entry = _slot_entry_from_choice(chosen, self.catalog) or {}
                slot_lines.append(f"- {s}: 已选 `{entry.get('model')}`（强度档 {'/'.join(entry.get('variants') or []) or '未知'}）")
            elif s in suggestions:
                sg = suggestions[s]
                slot_lines.append(f"- {s}: 还没选；本机推荐 `{sg['model']}`（{sg.get('reason', '')}）")
            else:
                slot_lines.append(f"- {s}: 还没选；也没有探测到模型目录，请在第一次出计划时告诉我模型名")
        lines.append("")
        lines.append("**模型槽位**")
        lines.extend(slot_lines)

        # tiers
        effective, _ = _effective_slots(self.local, self.catalog)
        lines.append("")
        lines.append("**五档**")
        for tid, t in ordered_tiers(self.tiers_doc):
            res = resolve_tier(tid, self.tiers_doc, effective, self.catalog)
            model_txt = f"`{res['model']}#{res['effort']}`" if res.get("model") and res.get("effort") else (f"`{res['model']}`" if res.get("model") else "（未选模型）")
            lines.append(
                f"- {tid}（{t.get('title', '')}）: 模型 {model_txt} · 固定开销约 {int(t.get('baseline_tokens') or 0):,} token（参考）"
            )

        servers = current_mcp_snapshot(self.state, self.host)
        bindings = self.local.get("mcp_bindings") or {}
        mcp_rows = []
        for srv in servers:
            name = srv.get("name")
            if not name:
                continue
            sug = suggest_mcp_tier(name, srv.get("description", ""))
            mcp_rows.append(
                {
                    "name": name,
                    "source": srv.get("source", ""),
                    "binding": bindings.get(name),
                    "suggested_tier": sug["tier"],
                    "reason": sug["reason"],
                    "status": "bound" if bindings.get(name) else "unassigned",
                }
            )
        lines.append("")
        lines.append("**MCP 分档**")
        if not mcp_rows:
            lines.append("- 没发现已配置的 MCP（或当前宿主无法读取，可在 `.stabschef/mcp_servers.yaml` 手动列出）。")
        for m in mcp_rows:
            if m["binding"]:
                lines.append(f"- `{m['name']}` → {m['binding']}")
            else:
                lines.append(f"- `{m['name']}` → 未分档（建议 {m['suggested_tier']}；第一次出计划时会请你确认）")
        pending_mcp = [m["name"] for m in mcp_rows if m["status"] == "unassigned"]
        unassigned_slots = []
        for s in ("economy", "flagship"):
            raw = local_slots.get(s)
            ok = bool((raw.get("model") if isinstance(raw, dict) else raw))
            if not ok:
                unassigned_slots.append(s)

        catalog_models = [
            {"id": m.get("id"), "name": m.get("name"), "variants": m.get("variants"), "price_in": m.get("price_in"), "price_out": m.get("price_out")}
            for m in (self.catalog or [])
        ]
        return {
            "host": self.host,
            "host_label": host_label,
            "approval_mode": os.getenv("STABSCHEF_APPROVAL", "host"),
            "host_supported": self.host in adapter_ids(),
            "workspace": str(self.workspace),
            "state_dir": str(self.workspace / ".stabschef"),
            "tiers_ready": True,
            "model_slots": {
                "chosen": {s: _slot_entry_from_choice(local_slots.get(s), self.catalog) for s in ("economy", "flagship")},
                "suggestions": suggestions,
                "unassigned": unassigned_slots,
            },
            "catalog": catalog_models,
            "mcp_servers": mcp_rows,
            "pending_mcp": pending_mcp,
            "limitations": lims,
            "last_plan_id": self.state.get("last_plan_id"),
            "markdown": "\n".join(lines),
        }

    # -- plan / revise / approve ------------------------------------------

    @serialized
    def plan_task(
        self,
        goal: str,
        tasks: list[dict[str, Any]] | None = None,
        context_paths: list[str] | None = None,
        budget_tokens: int | None = None,
        options: dict | None = None,
    ) -> dict[str, Any]:
        self._reload()
        plan = compose_plan(
            workspace=self.workspace,
            host=self.host,
            state=self.state,
            local=self.local,
            tiers_doc=self.tiers_doc,
            rules=self.rules,
            goal=goal,
            tasks=tasks,
            context_paths=context_paths,
            budget_tokens_arg=budget_tokens,
            options=options,
        )
        return self._save_plan(plan)

    @serialized
    def revise_plan(
        self,
        plan_id: str,
        goal: str | None = None,
        tasks: list[dict[str, Any]] | None = None,
        context_paths: list[str] | None = None,
        budget_tokens: int | None = None,
        options: dict | None = None,
        changes: dict | None = None,
    ) -> dict[str, Any]:
        self._reload()
        old = self.load_plan(plan_id)
        if old.get("status") not in {"pending", "approved"}:
            raise ValueError("只能修改待批或已批准且尚未运行的计划")
        new_goal = old.get("goal") if goal is None else goal
        new_tasks = copy.deepcopy(old.get("task_inputs")) if tasks is None else tasks
        if changes:
            if tasks is not None:
                raise ValueError("tasks 全量替换与 changes 局部修改只能选一个")
            lookup = {t["id"]: t for t in new_tasks}
            for tid, patch in changes.items():
                if tid not in lookup or not isinstance(patch, dict) or set(patch) - (set(lookup[tid]) | planning.EXTRAS) or "id" in patch:
                    raise ValueError(f"无效单步修改 {tid}")
                lookup[tid].update(patch)
                if "estimated_task_tokens" in patch and not {"input_tokens", "output_tokens"} & patch.keys():
                    for field in ("input_tokens","output_tokens","cached_tokens","reasoning_tokens"):
                        lookup[tid].pop(field, None)
        new_ctx = old.get("context_paths") if context_paths is None else context_paths
        new_budget_arg = old.get("budget_tokens_arg") if budget_tokens is None else budget_tokens
        new_plan = compose_plan(
            workspace=self.workspace,
            host=self.host,
            state=self.state,
            local=self.local,
            tiers_doc=self.tiers_doc,
            rules=self.rules,
            goal=str(new_goal or ""),
            tasks=new_tasks,
            context_paths=new_ctx or [],
            budget_tokens_arg=new_budget_arg,
            options={**old.get("options", {}), **(options or {})},
        )
        old["status"] = "superseded"
        old["superseded_by"] = new_plan["plan_id"]
        old["updated_at"] = now_iso()
        self._save_plan(old)
        return self._save_plan(new_plan)

    @serialized
    def approve_plan(
        self,
        plan_id: str,
        *,
        accept_recommendations: bool = False,
        model_slots: dict[str, Any] | None = None,
        mcp_bindings: dict[str, str] | None = None,
        budget_tokens: int | None = None,
    ) -> dict[str, Any]:
        self._reload()
        old = self.load_plan(plan_id)
        if old.get("status") == "superseded":
            raise ValueError(f"计划 {plan_id} 已被新版本取代（{old.get('superseded_by')}）；请用最新的 plan_id")
        if old.get("status") == "executed":
            raise ValueError("该计划已经执行过；如需重跑请先 plan_task")
        if old.get("status") not in ("pending", "approved"):
            raise ValueError(f"计划状态异常: {old.get('status')}")

        # Freshness check: recompute with current config, before applying new choices.
        current = compose_plan(
            workspace=self.workspace,
            host=self.host,
            state=self.state,
            local=self.local,
            tiers_doc=self.tiers_doc,
            rules=self.rules,
            goal=old.get("goal", ""),
            tasks=old.get("task_inputs") or [],
            context_paths=old.get("context_paths") or [],
            budget_tokens_arg=old.get("budget_tokens_arg"),
            options=old.get("options"), basis=old.get("basis"),
        )
        if current["fingerprint"] != old.get("fingerprint") or current["tasks"] != old["tasks"] or current["budget"] != old["budget"]:
            raise ValueError("计划内容或本地配置在预览后发生变化，请用 revise_plan 重新生成后再批准")
        if old.get("status") == "approved" and (model_slots or mcp_bindings or budget_tokens is not None):
            raise ValueError("已批准的计划只能通过 revise_plan 修改")
        if old.get("status") == "approved":
            return _with_card(old)

        local_new = copy.deepcopy(self.local)
        catalog = _state_catalog(self.state, self.host)
        suggestions = suggest_slots(catalog)

        # --- model slots ---
        slots_in = model_slots or {}
        unknown = [k for k in slots_in if k not in ("economy", "flagship")]
        if unknown:
            raise ValueError(f"未知模型槽位: {', '.join(unknown)}（只有 economy / flagship）")
        new_slots: dict[str, Any] = {}
        for s in ("economy", "flagship"):
            raw = local_new.get("model_slots", {}).get(s)
            ent = _slot_entry_from_choice(raw, catalog)
            if s in slots_in and slots_in[s] is not None:
                ent2 = _slot_entry_from_choice(slots_in[s], catalog)
                if not ent2 or not ent2.get("model"):
                    raise ValueError(f"{s} 槽位没有给出模型名")
                ent = ent2
            if (not ent or not ent.get("model")) and accept_recommendations:
                sug = suggestions.get(s)
                if sug and sug.get("model"):
                    ent = {"model": sug["model"], "variants": list(sug.get("variants") or [])}
            if ent and ent.get("model"):
                new_slots[s] = {"model": ent["model"], "variants": list(ent.get("variants") or [])}
        missing = [s for s in sorted({t["slot"] for t in old["tasks"] if t["execution"] == "dispatch"}) if s not in new_slots]
        if missing:
            hint = "；当前没有模型目录推荐，请在 model_slots 里明确给出模型名" if not suggestions else ""
            raise ValueError(f"模型槽位还没定: {', '.join(missing)}{hint}。请告诉我经济槽和旗舰槽各用什么模型")
        local_new["model_slots"] = new_slots

        # --- mcp bindings ---
        servers = current_mcp_snapshot(self.state, self.host)
        names = [s.get("name") for s in servers if s.get("name")]
        bindings_new = dict(local_new.get("mcp_bindings") or {})
        for name, tier in (mcp_bindings or {}).items():
            if name not in names:
                raise ValueError(f"未发现 MCP {name}，请先核对当前目录")
            bindings_new[str(name)] = validate_binding(tier)
        if accept_recommendations:
            for srv in servers:
                name = srv.get("name")
                if name and not bindings_new.get(name):
                    bindings_new[name] = suggest_mcp_tier(name, srv.get("description", ""))["tier"]
        unassigned = [n for n in names if not bindings_new.get(n)]
        if unassigned:
            raise ValueError(
                "还有未分档的 MCP: " + ", ".join(f"`{n}`" for n in unassigned)
                + "。请用 mcp_bindings 指定（anschauung / tat / technik / dasein / unused），或用 accept_recommendations=true 接受推荐分档"
            )
        local_new["mcp_bindings"] = bindings_new

        # Compose the candidate with new choices.
        candidate = compose_plan(
            workspace=self.workspace,
            host=self.host,
            state=self.state,
            local=local_new,
            tiers_doc=self.tiers_doc,
            rules=self.rules,
            goal=old.get("goal", ""),
            tasks=old.get("task_inputs") or [],
            context_paths=old.get("context_paths") or [],
            budget_tokens_arg=budget_tokens if budget_tokens is not None else old.get("budget_tokens_arg"),
            options=old.get("options"), basis=old.get("basis"),
        )
        # All tiers must now be resolvable.
        unresolved = sorted({r["tier"] for r in candidate["tasks"] if not r.get("resolved") and r["execution"] == "dispatch"})
        if unresolved:
            raise ValueError("以下档位还没解析出模型: " + ", ".join(unresolved))
        if candidate.get("selection", {}).get("models_needed") and any(t["execution"] == "dispatch" for t in old["tasks"]):
            # after approval local slots are chosen, so this should not happen
            raise ValueError("批准后模型槽位仍未落定，请检查所选模型名")

        # A change in the actual work or priced preview needs its own confirmation.
        changed = (candidate["budget"] != old["budget"] or candidate["tasks"] != old["tasks"]
                   or any(bindings_new.get(m["name"]) != (m["binding"] or m["suggested_tier"])
                          for m in old["selection"]["mcp_servers"]))
        # Save explicit workspace preferences. No work is issued here.
        save_local(self.workspace, local_new)
        self.local = local_new
        candidate["status"] = "pending" if changed else "approved"
        candidate["approved_at"] = now_iso()
        candidate["approval"] = {
            "accept_recommendations": bool(accept_recommendations),
            "model_slots": {s: new_slots[s]["model"] for s in new_slots},
            "mcp_bindings": bindings_new,
        }
        if changed:
            candidate.pop("approved_at")
            candidate.pop("approval")
            candidate["warnings"].append("模型、预算或分档已变化，请复核新版后再次批准")
        if candidate["fingerprint"] == old["fingerprint"]:
            candidate["plan_id"] = old["plan_id"]
            candidate["created_at"] = old["created_at"]
        if candidate["plan_id"] != old["plan_id"]:
            old["status"] = "superseded"
            old["superseded_by"] = candidate["plan_id"]
            old["updated_at"] = now_iso()
            self._save_plan(old)
        out = self._save_plan(candidate)
        return out

    # Native same-agent dispatch (implemented in executor.py)
    @serialized
    def execute_plan(self, plan_id: str) -> dict[str, Any]:
        from .executor import execute_plan

        self._reload()
        return execute_plan(self, plan_id)

    @serialized
    def record_task_result(
        self,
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
        actual_model: str | None = None,
    ) -> dict[str, Any]:
        from .executor import record_task_result

        self._reload()
        return record_task_result(
            self,
            plan_id,
            task_id,
            status,
            summary=summary,
            output=output,
            session_id=session_id,
            tokens=tokens,
            cost=cost,
            error=error,
            actual_model=actual_model,
        )
