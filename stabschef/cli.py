from __future__ import annotations

import argparse
import json
import sys

from . import __version__
from .mcp_server import McpServer, serve_stdio
from .service import StabschefService


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(prog="stabschef", description="Stabschef helper CLI")
    parser.add_argument("--version", action="store_true", help="print version and exit")
    sub = parser.add_subparsers(dest="cmd")

    p_status = sub.add_parser("status", help="show local Stabschef status (read-only, silent bootstrap)")
    p_status.add_argument("--workspace", default=None)
    p_status.add_argument("--host", default=None)
    p_status.add_argument("--json", action="store_true")

    p_serve = sub.add_parser("serve", help="run the MCP stdio server")
    p_serve.add_argument("--workspace", default=None)
    p_serve.add_argument("--host", default=None)

    ns = parser.parse_args(argv)
    if ns.version:
        print(__version__)
        return
    if ns.cmd == "serve":
        serve_stdio(McpServer(workspace=ns.workspace, host=ns.host))
        return
    if ns.cmd == "status":
        svc = StabschefService(workspace=ns.workspace, host=ns.host)
        st = svc.status()
        print(json.dumps(st, ensure_ascii=False, indent=2) if ns.json else st["markdown"])
        return
    parser.print_help()


if __name__ == "__main__":
    try:
        main()
    except BrokenPipeError:
        pass
