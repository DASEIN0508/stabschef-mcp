from __future__ import annotations

import html
from pathlib import Path
from typing import Any

from .util import write_json

_STATUS_COLORS = {
    "succeeded": "#1f883d",
    "failed": "#cf222e",
    "timeout": "#cf222e",
    "blocked": "#9a6700",
    "dry_run": "#0969da",
    "manual": "#57606a",
    "pending": "#57606a",
    "running": "#0969da",
}


def _fmt_num(v: Any) -> str:
    if v is None:
        return "—"
    try:
        return f"{int(v):,}"
    except (TypeError, ValueError):
        return html.escape(str(v))


def render_report_html(run: dict[str, Any]) -> str:
    e = html.escape
    rows: list[str] = []
    for t in run.get("tasks", []):
        color = _STATUS_COLORS.get(str(t.get("status")), "#57606a")
        tok = t.get("tokens") or {}
        if isinstance(tok, dict) and any(tok.get(k) is not None for k in ("input", "output", "reasoning", "cache_read", "cache_write")):
            tokens = (
                f"进 {_fmt_num(tok.get('input'))} · 出 {_fmt_num(tok.get('output'))} · 思 {_fmt_num(tok.get('reasoning'))}"
                f" · 缓存读 {_fmt_num(tok.get('cache_read'))} / 写 {_fmt_num(tok.get('cache_write'))}"
            )
        else:
            tokens = "—（未采集）"
        cost = "—" if t.get("cost") is None else e(str(t.get("cost")))
        sess = e(str(t.get("session_id") or "—"))
        out = t.get("output") or ""
        out_html = f'<a href="{e(str(out))}">{e(str(out))}</a>' if out else "—"
        err = e(str(t.get("error") or ""))[:600]
        note = e(str(t.get("note") or ""))
        dur = f"{t.get('duration_s'):.1f}s" if isinstance(t.get("duration_s"), (int, float)) else "—"
        err_html = f'<br><span class="err">{err}</span>' if err else ""
        note_html = f'<br><span class="muted">{note}</span>' if note else ""
        row = (
            "<tr>"
            f"<td><b>{e(str(t.get('id', '')))}</b><br><span class='muted'>{e(str(t.get('title', '')))}</span></td>"
            f"<td>{e(str(t.get('tier', '')))}</td>"
            f"<td>{e(str(t.get('model') or '—'))}{'#' + e(str(t.get('effort'))) if t.get('effort') else ''}</td>"
            f"<td><span class='badge' style='background:{color}'>{e(str(t.get('status', '')))}</span></td>"
            f"<td>{e(dur)}</td>"
            f"<td>{tokens}<br><span class='muted'>费用 {cost}</span></td>"
            f"<td><code>{sess}</code></td>"
            f"<td>{out_html}{err_html}{note_html}</td>"
            "</tr>"
        )
        rows.append(row)

    counts: dict[str, int] = {}
    for t in run.get("tasks", []):
        s = str(t.get("status", ""))
        counts[s] = counts.get(s, 0) + 1
    count_txt = " · ".join(f"{e(k)} {v}" for k, v in sorted(counts.items())) or "无任务"
    budget = run.get("budget") or {}
    budget_txt = (
        f"预算上限 {_fmt_num(budget.get('per_run_tokens'))} token · "
        f"估算固定开销 {_fmt_num(budget.get('estimated_fixed_tokens'))} + 任务量 {_fmt_num(budget.get('estimated_work_tokens'))} "
        f"= {_fmt_num(budget.get('estimated_total_tokens'))}"
    )
    title = f"Stabschef 执行台账 · {e(str(run.get('run_id', '')))}"
    return f"""<!doctype html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{title}</title>
<style>
  :root {{ color-scheme: light; }}
  body {{ font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", "Microsoft YaHei", sans-serif; margin: 24px; color: #1f2328; background: #fff; }}
  h1 {{ font-size: 22px; margin: 0 0 6px; }}
  .muted {{ color: #57606a; font-size: 12px; }}
  .meta {{ margin: 10px 0 16px; padding: 12px 14px; background: #f6f8fa; border: 1px solid #d0d7de; border-radius: 8px; }}
  .meta div {{ margin: 3px 0; }}
  table {{ border-collapse: collapse; width: 100%; font-size: 13px; }}
  th, td {{ border: 1px solid #d0d7de; padding: 8px 9px; vertical-align: top; text-align: left; }}
  th {{ background: #f6f8fa; white-space: nowrap; }}
  .badge {{ color: #fff; padding: 2px 8px; border-radius: 999px; font-size: 12px; white-space: nowrap; }}
  code {{ font-family: ui-monospace, SFMono-Regular, Consolas, monospace; font-size: 12px; }}
  .err {{ color: #cf222e; }}
  a {{ color: #0969da; }}
  footer {{ margin-top: 18px; color: #57606a; font-size: 12px; }}
</style>
</head>
<body>
<h1>Stabschef 执行台账</h1>
<div class="muted">{e(str(run.get('goal', '')))}</div>
<div class="meta">
  <div><b>运行</b>：<code>{e(str(run.get('run_id', '')))}</code> ｜ <b>计划</b>：<code>{e(str(run.get('plan_id', '')))}</code> ｜ <b>宿主</b>：{e(str(run.get('host', '')))}</div>
  <div><b>状态</b>：{count_txt} ｜ <b>开始</b> {e(str(run.get('started_at', '')))} ｜ <b>结束</b> {e(str(run.get('finished_at', '')))}</div>
  <div><b>预算</b>：{budget_txt}</div>
</div>
<table>
<thead><tr><th>任务</th><th>档位</th><th>模型#强度</th><th>状态</th><th>耗时</th><th>Token</th><th>会话 / 记录</th><th>结果</th></tr></thead>
<tbody>
{''.join(rows)}
</tbody>
</table>
<footer>本检查页由 <code>stabschef/ledger.py</code> 根据本次执行记录脚本生成，不经过模型，不消耗 token。Token/费用列未采集时会显示「—（未采集）」，不估算、不编造。</footer>
</body>
</html>
"""


def write_ledger(run_dir: Path, run: dict[str, Any]) -> dict[str, str]:
    run_dir.mkdir(parents=True, exist_ok=True)
    ledger_path = run_dir / "ledger.json"
    html_path = run_dir / "report.html"
    write_json(ledger_path, run)
    html_path.write_text(render_report_html(run), encoding="utf-8")
    return {"ledger": str(ledger_path), "report": str(html_path)}
