"""Portable, inert preflight report. Approval remains a separate action."""
from html import escape

from .planning import STRATEGIES
from .util import atomic_write_text


def e(value):
    return escape(str(value))


def write_preview(path, plan):
    b = plan["budget"]
    strategy = plan["options"]["strategy"]
    status = {"pending":"待批准","approved":"已批准","superseded":"已失效","running":"执行中",
              "executed":"已完成","partial":"部分完成"}.get(plan["status"], plan["status"])
    rows = []
    by_id = {r["id"]:r for r in plan["tasks"]}
    for tid in plan["order"]:
        t = by_id[tid]
        est = t["estimate"]
        task = " · ".join(filter(None,[t["title"],t.get("operation"),t.get("path")]))
        acceptance = t["acceptance"] or t["detail"] or "未指定验收条件"
        kind = t["tier_title"] if t["execution"] != "local" else "文件统计"
        used = t.get("mcp", [])
        meta = f'{kind} / {t["execution"]}' + (" · MCP " + ", ".join(used) if used else "")
        rows.append(f"""<tr><td class="id">{e(tid)}</td>
        <td><b>{e(task)}</b><small>{e(acceptance)}</small></td>
        <td>{e(t["model"] or "待选")} · {e(t["effort"] or "—")}<small>{e(meta)}</small></td>
        <td>{est['input']:,}<small>开场 {est['overhead']:,}</small></td>
        <td>{est['output']:,}</td><td><b>{est['total']:,}</b></td>
        <td>{e(" / ".join(t['depends_on']) or "—")}</td></tr>""")
    cards = []
    for case in b["strategies"]:
        active = case["strategy"] == strategy
        items = "".join(f"<div>{e(k)}<b>{v:,}</b></div>" for k,v in case["by_model"].items())
        marker = "当前方案" if active else "待配置" if case["unresolved"] else "备选"
        cards.append(f"""<section class="{'active' if active else ''}">
        <header><b>{STRATEGIES[case['strategy']]}</b><small>{marker}</small></header>
        {items}</section>""")
    notices = [*plan.get("warnings",[])]
    for row in plan["tasks"]:
        notices.extend(row["id"]+" "+w for w in row["warnings"])
    notices.extend(f"{d['name']} 建议 {d['suggested_tier']}，待确认"
                   for d in plan["selection"]["mcp_servers"] if d["status"]=="unassigned")
    banner = "".join(f"<p>{e(n)}</p>" for n in notices)
    planning = b["planning_tokens"]
    cost = b.get("cost_label", "未配置单价")
    atomic_write_text(path, f"""<!doctype html><html lang="zh-CN"><head><meta charset="utf-8">
    <meta name="viewport" content="width=device-width, initial-scale=1">
    <meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline'">
    <title>Stabschef · {e(plan['goal'])}</title><style>
    *{{box-sizing:border-box}}body{{margin:0;background:#f2f1e9;color:#142e2a;font:15px/1.5 system-ui,"Microsoft YaHei",sans-serif;font-variant-numeric:tabular-nums}}
    main{{max-width:1220px;margin:auto;padding:3.3vw}}header,section div,.hero{{display:flex;align-items:center;justify-content:space-between;gap:12px}}
    .top{{border-bottom:1px solid #8c9c93;padding-bottom:16px;letter-spacing:2px;font:700 14px monospace}}
    .pill{{background:#174e43;color:#fff;padding:6px 14px;border-radius:20px;letter-spacing:1px}}
    h1{{font-size:clamp(23px,3vw,40px);margin:18px 0 4px;line-height:1.3}}small,footer{{display:block;color:#546a65;font-size:13px;font-weight:400}}
    .hero{{padding:14px 0 28px;flex-wrap:wrap}}.total{{font:bold 42px/1.35 monospace;letter-spacing:-2px}}.num{{text-align:right}}
    .choices{{display:grid;grid-template-columns:repeat(3,1fr);gap:14px;margin-bottom:26px}}section{{padding:16px 21px;border:1px solid #c2cec5;background:#fafbf8;border-radius:10px}}
    section header{{padding-bottom:10px;border-bottom:1px solid #b5c5b9;margin-bottom:8px;font-size:18px}}section div{{padding-top:4px}}
    .active{{background:#12493d;color:#fff}}.active small{{color:#bff3d8}}article{{overflow:auto}}table{{width:100%;border-collapse:collapse;min-width:790px}}
    th,td{{padding:13px 10px;text-align:left;border-bottom:1px solid #c4cfc8}}th{{font-size:13px;color:#49635b;background:#e3e9e1}}td:nth-child(n+4),th:nth-child(n+4){{text-align:right}}
    td.id{{color:#21755d;font:bold 16px monospace}}.warn{{color:#854000}}footer{{border-top:1px solid #8c9c93;padding-top:15px;margin-top:24px;overflow-wrap:anywhere}}
    @media(max-width:740px){{.choices{{grid-template-columns:1fr}}.num{{text-align:left}}}}@media print{{main{{padding:0}}.active{{color:#111}}.active small{{color:#333}}}}
    </style></head><body><main>
    <header class="top"><b>STABSCHEF　/　幕僚长</b><span class="pill">{e(status)}</span></header>
    <div class="hero"><div><h1>{e(plan["goal"])}</h1>
    <small>{e(plan["host"])} · {e(plan["mode"])} · 规划 {f"{planning:,}" if planning is not None else "未提供，未计入"} · 任务费用估算 {e(cost)}</small></div>
    <div class="num"><div class="total">{b['estimated_total_tokens']:,}</div>
    <small>预计 Token　含 {b['reserve_percent']}% 预留 {b['with_reserve']:,}</small></div></div>
    <div class="choices">{''.join(cards)}</div>
    <article><table><thead><tr><th>步骤</th><th>任务与验收</th><th>建议模型与强度</th>
    <th>输入</th><th>输出</th><th>预计 Token</th><th>前置</th></tr></thead><tbody>{''.join(rows)}</tbody></table></article>
    <div class="warn">{banner}</div>
    <footer>静态快照 · 编号 {e(plan["plan_id"])} · 预算参考 {b["per_run_tokens"]:,} Token<br>
    请按当前编号在宿主或独立终端确认。模型和工具由宿主执行。默认开场参考 OpenCode，其他宿主可信度低。未提供输入输出比例时按 75% 与 25% 估计。<br>
    未采集用量不等于零。费用仅按本地费率表估算，未计规划费用和预留，不代表订阅余额。</footer>
    </main></body></html>""")
