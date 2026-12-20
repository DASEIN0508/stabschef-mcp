from __future__ import annotations

import argparse
import json
import sys

from . import __version__
from .mcp_server import McpServer, serve_stdio
from .service import StabschefService, render_plan_card


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(prog="stabschef", description="Stabschef helper CLI")
    parser.add_argument("--version", action="store_true", help="print version and exit")
    sub = parser.add_subparsers(dest="cmd")

    p_status = sub.add_parser("status", help="show local Stabschef status (local bootstrap)")
    p_status.add_argument("--workspace", default=None)
    p_status.add_argument("--host", default=None)
    p_status.add_argument("--json", action="store_true")

    p_status.add_argument("--plan-id")
    p_approve = sub.add_parser("approve", help="review plan and confirm in a separate terminal")
    p_approve.add_argument("plan_id")
    p_approve.add_argument("--workspace")
    p_approve.add_argument("--host")

    p_demo = sub.add_parser("demo", help="offline walkthrough with simulated host and usage")
    p_demo.add_argument("--out", default="Stabschef-demo", help="new directory for demo files")

    p_serve = sub.add_parser("serve", help="run the MCP stdio server")
    p_serve.add_argument("--workspace", default=None)
    p_serve.add_argument("--host", default=None)

    ns = parser.parse_args(argv)
    if ns.version:
        print(__version__)
        return
    if ns.cmd == "demo":
        from .demo import walkthrough
        try:
            result = walkthrough(ns.out)
        except FileExistsError:
            parser.error("请使用 --out 指定新目录，演示不会覆盖已有文件")
        print(f"离线模拟完成 · {result['state']} · {ns.out}")
        return
    if ns.cmd == "serve":
        serve_stdio(McpServer(workspace=ns.workspace, host=ns.host))
        return
    if ns.cmd == "approve":
        if not sys.stdin.isatty():
            parser.error("请使用本地交互终端审批")
        svc = StabschefService(workspace=ns.workspace, host=ns.host)
        plan = svc.load_plan(ns.plan_id)
        print(render_plan_card(plan))
        if input("同意当前版本并接受所列建议，请输入完整计划编号 > ").strip() != ns.plan_id:
            parser.error("未批准")
        result = svc.approve_plan(ns.plan_id, accept_recommendations=True)
        print(result["card_markdown"])
        return
    if ns.cmd == "status":
        svc = StabschefService(workspace=ns.workspace, host=ns.host)
        st = svc.status(ns.plan_id)
        print(json.dumps(st, ensure_ascii=False, indent=2) if ns.json else st["markdown"])
        return
    parser.print_help()


if __name__ == "__main__":
    try:
        main()
    except BrokenPipeError:
        pass
