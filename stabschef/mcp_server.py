from __future__ import annotations

import argparse
import json
import sys
from typing import Any

from . import __version__
from .config import resolve_workspace
from .service import StabschefService

TIER_ENUM = ["vernunft", "anschauung", "tat", "technik", "dasein"]
MCP_BIND_ENUM = ["anschauung", "tat", "technik", "dasein", "unused"]

_TASK_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "id": {"type": "string", "description": "任务编号，如 T1；省略时按顺序生成。"},
        "title": {"type": "string", "description": "这个子任务要做什么（一句话）。"},
        "detail": {"type": "string", "description": "给执行者的任务说明。"},
        "acceptance": {"type": "string", "description": "验收标准。"},
        "tier": {
            "type": "string",
            "enum": TIER_ENUM,
            "description": "显式指定档位；省略时由 router.yaml 的关键词规则决定。",
        },
        "depends_on": {"type": "array", "items": {"type": "string"}, "description": "前置任务编号。"},
        "execution": {
            "type": "string",
            "enum": ["main", "dispatch"],
            "description": "main=主对话自己顺手做（默认）；dispatch=拆成独立子会话派出去。",
        },
        "split": {"type": "boolean", "description": "true 等价于 execution=dispatch。"},
        "estimated_task_tokens": {"type": "integer", "description": "任务本身的预估 token 量，用于判断拆分是否划算。"},
        "output": {"type": "string", "description": "产出文件相对本次 run 目录的路径，默认 outputs/<id>.md。"},
    },
    "required": ["title"],
}

TOOLS: list[dict[str, Any]] = [
    {
        "name": "stabschef_status",
        "description": (
            "查看 Stabschef 状态（只读，本地检查，不调用模型）。首次激活时调用一次即可，不要向用户提问。"
            "返回宿主、五档模型槽位、已配置 MCP 及其分档状态。"
        ),
        "inputSchema": {"type": "object", "properties": {}, "additionalProperties": False},
    },
    {
        "name": "plan_task",
        "description": (
            "只读地生成一份待批准的计划表（不派活、不调用额外模型）。"
            "主对话先用自己当前的模型把目标拆成 tasks，再调用本工具；router 按规则给每个任务定档位、模型槽位与强度、"
            "估算固定开销、算预算。第一次出计划时会返回「五档模型选型」和「已有 MCP 分档」两块，需要用户确认。"
            "必须等用户明确批准后才调用 approve_plan / execute_plan。"
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "goal": {"type": "string", "description": "用户要完成的总目标（一句话）。"},
                "tasks": {"type": "array", "items": _TASK_SCHEMA, "description": "主对话拆分出的子任务；省略时整个目标作为单个任务。"},
                "context_paths": {"type": "array", "items": {"type": "string"}, "description": "相关文件路径（子代理只拿路径，不拿主对话历史）。"},
                "budget_tokens": {"type": "integer", "description": "可选：覆盖本次预算上限（token 估算）。"},
            },
            "required": ["goal"],
        },
    },
    {
        "name": "revise_plan",
        "description": "按用户意见修改计划，生成新的待批准 plan_id；旧计划与其批准一律作废。",
        "inputSchema": {
            "type": "object",
            "properties": {
                "plan_id": {"type": "string"},
                "goal": {"type": "string"},
                "tasks": {"type": "array", "items": _TASK_SCHEMA},
                "context_paths": {"type": "array", "items": {"type": "string"}},
                "budget_tokens": {"type": "integer"},
            },
            "required": ["plan_id"],
        },
    },
    {
        "name": "approve_plan",
        "description": (
            "记录用户对计划（以及模型槽位 / 已有 MCP 分档）的批准，写入 .stabschef/local.yaml。"
            "只有在用户明确说「按推荐批准」或给出具体选择后才调用。accept_recommendations=true 表示采纳推荐的经济/旗舰模型"
            "以及所有未分档 MCP 的建议档位；也可以只用来更新用户指定的 model_slots / mcp_bindings。"
            "返回最终 approved 的 plan_id（可能与传入的 plan_id 不同，之后 execute_plan 用它）。"
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "plan_id": {"type": "string"},
                "accept_recommendations": {"type": "boolean", "description": "采纳所有推荐（模型槽位 + MCP 分档）。"},
                "model_slots": {
                    "type": "object",
                    "description": "用户指定的模型槽位，例如 {\"economy\": \"deepseek-v4.1-flash\", \"flagship\": \"deepseek-v4-pro\"}。",
                    "properties": {
                        "economy": {"anyOf": [{"type": "string"}, {"type": "object", "properties": {"model": {"type": "string"}, "variants": {"type": "array", "items": {"type": "string"}}}, "required": ["model"]}]},
                        "flagship": {"anyOf": [{"type": "string"}, {"type": "object", "properties": {"model": {"type": "string"}, "variants": {"type": "array", "items": {"type": "string"}}}, "required": ["model"]}]},
                    },
                    "additionalProperties": False,
                },
                "mcp_bindings": {
                    "type": "object",
                    "description": "用户指定的 MCP 分档，例如 {\"openmotion\": \"dasein\", \"niche-xyz\": \"tat\"}；unused 表示不用。",
                    "additionalProperties": {"type": "string", "enum": MCP_BIND_ENUM},
                },
                "budget_tokens": {"type": "integer", "description": "可选：调整本次预算上限并写入本地配置。"},
            },
            "required": ["plan_id"],
        },
    },
    {
        "name": "execute_plan",
        "description": (
            "开始执行已批准的计划（同 Agent 原生派单）：不启动任何外部 CLI，而是生成提示词、台账和「派单指令」——"
            "对每个 execution=dispatch 的任务给出宿主原生的子代理工具名和参数（OpenCode 用 subagent，Codex 用 spawn_agent 等），"
            "由主对话自己在当前 Agent 里调用。主对话每完成一个子任务（成功或失败）后调用 record_task_result 记录，全部记录完计划自动收尾。"
            "execution=main 的任务只列出来由主对话自己完成。没有用户批准的计划会被拒绝。"
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "plan_id": {"type": "string", "description": "approve_plan 返回的 approved plan_id。"},
            },
            "required": ["plan_id"],
        },
    },
    {
        "name": "record_task_result",
        "description": (
            "主对话用宿主原生子代理完成一个派单任务后，把结果记回 Stabschef：更新台账并重写 report.html；"
            "并返回下一批可派的任务。状态只有 succeeded / failed；失败会把依赖它的后续任务自动标为 blocked。"
            "不知道 token / session_id 就不要传，不要估算。"
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "plan_id": {"type": "string"},
                "task_id": {"type": "string", "description": "任务编号，如 T1。"},
                "status": {"type": "string", "enum": ["succeeded", "failed"]},
                "summary": {"type": "string", "description": "子代理返回的一两句结论。"},
                "output": {"type": "string", "description": "产出文件路径（如 outputs/T1.md）。"},
                "session_id": {"type": "string", "description": "子代理会话 ID（宿主显示了才传）。"},
                "tokens": {
                    "type": "object",
                    "description": "可选：宿主显示了 token 用量才传，例如 {\"input\": 123, \"output\": 45}；不知道就省略。",
                },
                "cost": {"type": ["number", "string", "null"], "description": "可选：宿主显示了费用才传。"},
                "error": {"type": "string", "description": "失败原因（status=failed 时填写）。"},
            },
            "required": ["plan_id", "task_id", "status"],
        },
    },
]


def _plan_agent_text(plan: dict[str, Any]) -> str:
    card = plan.get("card_markdown") or plan.get("summary_markdown") or ""
    if plan.get("status") == "approved":
        hint = (
            f"（给主对话：已批准，approved_plan_id=`{plan['plan_id']}`。现在可以调用 execute_plan(plan_id=\"{plan['plan_id']}\")；"
            "如果计划里有 execution=main 的行，先自己做完它们。不要把主对话历史带给子任务。）"
        )
    else:
        hint = (
            f"（给主对话：把上面的计划卡片给用户看，等用户明确回复。用户说「按推荐批准」就调用 "
            f"approve_plan(plan_id=\"{plan['plan_id']}\", accept_recommendations=true)；用户有指定就用 model_slots / mcp_bindings 传入；"
            "然后用返回的 plan_id 调用 execute_plan。用户没批准前不要派任何子代理、也不要调用 execute_plan。）"
        )
    return card.rstrip() + "\n\n---\n" + hint


def _run_agent_text(run: dict[str, Any]) -> str:
    text = run.get("summary_markdown") or ""
    if run.get("state") == "running":
        hint = (
            "（给主对话：严格按上面的原生派单说明做——只派「现在可以派的任务」，用你自己宿主原生的子代理工具"
            "（OpenCode: subagent；Codex: spawn_agent；其他见 order 的 tool/notes），绝不启动外部 CLI；"
            "每个子任务结束（成功或失败）后都调用 record_task_result 记录；token/session 不知道就不传。）"
        )
        return text.rstrip() + "\n\n---\n" + hint
    manual = [t["id"] for t in run.get("tasks", []) if t.get("status") == "manual"]
    hint = "（给主对话：用两三行把结果和检查页路径告诉用户；完整台账在 ledger.json / report.html，不要重新读整份日志来总结，除非用户要求。）"
    if manual:
        hint += f" 主对话自办任务 {', '.join(manual)} 请你自己完成，不要再派子代理。"
    return text.rstrip() + "\n\n---\n" + hint


class McpServer:
    def __init__(
        self,
        workspace: str | None = None,
        host: str | None = None,
        service: StabschefService | None = None,
    ) -> None:
        self.workspace = workspace
        self.host = host
        self._service = service
        self.client_info: dict[str, Any] = {}
        self.client_capabilities: dict[str, Any] = {}

    def service(self) -> StabschefService:
        if self._service is None:
            self._service = StabschefService(
                workspace=self.workspace or resolve_workspace(None),
                host=self.host,
                client_info=self.client_info,
            )
        return self._service

    # -- tool dispatch -----------------------------------------------------

    def call_tool(self, name: str, arguments: dict[str, Any] | None) -> tuple[str, dict[str, Any]]:
        args = arguments or {}
        svc = self.service()
        if name == "stabschef_status":
            st = svc.status()
            text = st["markdown"] + (
                "\n\n---\n（给主对话：首次激活保持安静，不用向用户提问；等用户给出任务后，用你自己当前的模型拆分任务并调用 plan_task。"
                "第一次的计划卡片会顺带给出五档模型选型与已有 MCP 分档，让用户确认。）"
            )
            return text, st
        if name == "plan_task":
            plan = svc.plan_task(
                goal=args.get("goal", ""),
                tasks=args.get("tasks"),
                context_paths=args.get("context_paths"),
                budget_tokens=args.get("budget_tokens"),
            )
            return _plan_agent_text(plan), plan
        if name == "revise_plan":
            plan = svc.revise_plan(
                plan_id=args.get("plan_id", ""),
                goal=args.get("goal"),
                tasks=args.get("tasks"),
                context_paths=args.get("context_paths"),
                budget_tokens=args.get("budget_tokens"),
            )
            return _plan_agent_text(plan), plan
        if name == "approve_plan":
            plan = svc.approve_plan(
                plan_id=args.get("plan_id", ""),
                accept_recommendations=bool(args.get("accept_recommendations", False)),
                model_slots=args.get("model_slots"),
                mcp_bindings=args.get("mcp_bindings"),
                budget_tokens=args.get("budget_tokens"),
            )
            return _plan_agent_text(plan), plan
        if name == "execute_plan":
            run = svc.execute_plan(plan_id=args.get("plan_id", ""))
            return _run_agent_text(run), run
        if name == "record_task_result":
            run = svc.record_task_result(
                plan_id=args.get("plan_id", ""),
                task_id=args.get("task_id", ""),
                status=args.get("status", ""),
                summary=args.get("summary"),
                output=args.get("output"),
                session_id=args.get("session_id"),
                tokens=args.get("tokens"),
                cost=args.get("cost"),
                error=args.get("error"),
            )
            return _run_agent_text(run), run
        raise ValueError(f"未知工具: {name}")

    # -- JSON-RPC ----------------------------------------------------------

    def handle_message(self, msg: Any) -> dict[str, Any] | None:
        if not isinstance(msg, dict) or msg.get("jsonrpc") != "2.0":
            return {"jsonrpc": "2.0", "id": None, "error": {"code": -32600, "message": "Invalid Request"}}
        method = msg.get("method")
        req_id = msg.get("id")
        params = msg.get("params") or {}
        if method == "initialize":
            self.client_info = params.get("clientInfo") or {}
            self.client_capabilities = params.get("capabilities") or {}
            return {
                "jsonrpc": "2.0",
                "id": req_id,
                "result": {
                    "protocolVersion": params.get("protocolVersion") or "2025-06-18",
                    "capabilities": {"tools": {"listChanged": False}},
                    "serverInfo": {"name": "stabschef-mcp", "version": __version__},
                    "instructions": (
                        "Stabschef (Chief of Staff) is a five-tier model router. "
                        "First activation is silent: call stabschef_status once, do not ask setup questions. "
                        "For any task: plan_task -> show plan and selection blocks to user -> wait for explicit approval -> "
                        "approve_plan -> execute_plan. Never dispatch subagents before approval."
                    ),
                },
            }
        if req_id is None:
            # Notifications (initialized, cancelled, ...) never get a response.
            return None
        if method == "ping":
            return {"jsonrpc": "2.0", "id": req_id, "result": {}}
        if method == "tools/list":
            return {"jsonrpc": "2.0", "id": req_id, "result": {"tools": TOOLS}}
        if method == "resources/list":
            return {"jsonrpc": "2.0", "id": req_id, "result": {"resources": []}}
        if method == "prompts/list":
            return {"jsonrpc": "2.0", "id": req_id, "result": {"prompts": []}}
        if method == "tools/call":
            name = params.get("name") if isinstance(params, dict) else None
            arguments = params.get("arguments") if isinstance(params, dict) else None
            try:
                if not isinstance(name, str) or not name:
                    raise ValueError("缺少工具名")
                text, structured = self.call_tool(name, arguments if isinstance(arguments, dict) else {})
                result: dict[str, Any] = {
                    "content": [{"type": "text", "text": text}],
                    "structuredContent": structured,
                    "isError": False,
                }
                return {"jsonrpc": "2.0", "id": req_id, "result": result}
            except Exception as exc:  # noqa: BLE001 - surface as a tool error to the model
                return {
                    "jsonrpc": "2.0",
                    "id": req_id,
                    "result": {
                        "content": [{"type": "text", "text": f"错误：{exc}"}],
                        "isError": True,
                    },
                }
        return {"jsonrpc": "2.0", "id": req_id, "error": {"code": -32601, "message": f"Method not found: {method}"}}


def serve_stdio(server: McpServer | None = None) -> None:
    if hasattr(sys.stdin, "reconfigure"):
        sys.stdin.reconfigure(encoding="utf-8")
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    srv = server or McpServer()
    for raw in sys.stdin:
        line = raw.strip()
        if not line:
            continue
        try:
            msg = json.loads(line)
        except json.JSONDecodeError:
            resp = {"jsonrpc": "2.0", "id": None, "error": {"code": -32700, "message": "Parse error"}}
        else:
            try:
                resp = srv.handle_message(msg)
            except Exception as exc:  # noqa: BLE001 - keep the server alive
                rid = msg.get("id") if isinstance(msg, dict) else None
                resp = {"jsonrpc": "2.0", "id": rid, "error": {"code": -32603, "message": f"Internal error: {exc}"}}
        if resp is not None:
            sys.stdout.write(json.dumps(resp, ensure_ascii=False) + "\n")
            sys.stdout.flush()


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description="Stabschef MCP server (stdio transport)")
    parser.add_argument("--workspace", default=None, help="Project workspace (default: $STABSCHEF_WORKSPACE or cwd)")
    parser.add_argument("--host", default=None, help="codex | claude-code | dsh | opencode (default: auto-detect)")
    parser.add_argument("--version", action="store_true", help="Print version and exit")
    ns = parser.parse_args(argv)
    if ns.version:
        print(__version__)
        return
    srv = McpServer(workspace=ns.workspace, host=ns.host)
    try:
        serve_stdio(srv)
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
