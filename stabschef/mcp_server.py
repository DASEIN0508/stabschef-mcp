from __future__ import annotations

import argparse
import json
import os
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
            "enum": ["main", "dispatch", "local"],
            "description": "main 为主对话，dispatch 为宿主派单，local 仅做内置文件统计。",
        },
        "slot": {"type":"string","enum":["economy","flagship"]},
        "effort": {"type":"string"},
        "operation": {"type":"string","enum":["count_lines","file_size"]},
        "path": {"type":"string"},
        **{k: {"type":"integer","minimum":0} for k in (
            "input_tokens","output_tokens","reasoning_tokens","cached_tokens","overhead_tokens")},
        "split": {"type": "boolean", "description": "true 等价于 execution=dispatch。"},
        "estimated_task_tokens": {"type": "integer", "description": "任务本身的预估 token 量，用于判断拆分是否划算。"},
        "output": {"type": "string", "description": "产出文件相对本次 run 目录的路径，默认 outputs/<id>.md。"},
    },
    "required": ["title"],
}

_OPTIONS = {"type":"object", "additionalProperties":False, "properties":{
    "strategy":{"type":"string","enum":["economy","balanced","quality"]},
    "planning_tokens":{"type":"integer","minimum":0},
    "main_model":{"type":"string"},
    "model_budgets":{"type":"object","additionalProperties":{"type":"integer","minimum":1}},
    "reserve_percent":{"type":"integer","minimum":0,"maximum":100},
}}

TOOLS: list[dict[str, Any]] = [
    {
        "name": "stabschef_status",
        "description": (
            "查看 Stabschef 状态（写入本地状态，不调用模型）。首次激活时调用一次即可，不要向用户提问。"
            "返回宿主、五档模型槽位、已配置 MCP 及其分档状态。"
        ),
        "inputSchema": {"type": "object", "properties": {"plan_id":{"type":"string","description":"查询进度，不重发已签发的任务"}}, "additionalProperties": False},
    },
    {
        "name": "plan_task",
        "description": (
            "生成并保存一份待批准的计划表（不派活、不调用额外模型）。"
            "主对话先用自己当前的模型把目标拆成 tasks，再调用本工具；router 按规则给每个任务定档位、模型槽位与强度、"
            "估算固定开销、算预算。第一次出计划时会返回「五档模型选型」和「已有 MCP 分档」两块，需要用户确认。"
            "必须等用户明确批准后才调用 approve_plan / execute_plan。"
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "goal": {"type": "string", "description": "用户要完成的总目标（一句话）。"},
                "options": _OPTIONS,
                "tasks": {"type": "array", "items": _TASK_SCHEMA, "description": "主对话拆分出的子任务；省略时整个目标作为单个任务。"},
                "context_paths": {"type": "array", "items": {"type": "string"}, "description": "相关文件路径（仅传入路径，是否继承历史取决于宿主）。"},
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
                "options": _OPTIONS,
                "tasks": {"type": "array", "items": _TASK_SCHEMA},
                "changes": {"type":"object","description":"按任务 id 修改字段，例如 T2 的 slot"},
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
            "若返回 pending 则重新展示，等待再次批准。"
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
                "budget_tokens": {"type": "integer", "description": "调整本计划的参考值，变化后需重新审阅。"},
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
            "main 成功需回填摘要，local 仅执行内置只读操作。没有用户批准的计划会被拒绝。"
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
            "主对话或子任务结束后，把结果记回 Stabschef：更新台账并重写 report.html；"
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
                "actual_model": {"type":"string","description":"仅回填宿主确认的实际模型"},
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
    if plan.get("mode") == "external_cli":
        return card + "外部计划不得经原生 execute_plan 运行。"
    if plan.get("status") != "approved" and os.environ.get("STABSCHEF_APPROVAL","host") != "host":
        return card + f"独立审批开启，等待用户在本机运行 stabschef approve {plan['plan_id']}，请勿代批。"
    if plan.get("status") == "approved":
        hint = (
            f"（给主对话：已批准，approved_plan_id=`{plan['plan_id']}`。现在可以调用 execute_plan(plan_id=\"{plan['plan_id']}\")；"
            "只处理本次新发任务，main 行同样需要回填。不要把主对话历史带给子任务。）"
        )
    else:
        hint = (
            f"（给主对话：把上面的计划卡片给用户看，等用户明确回复。用户说「按推荐批准」就调用 "
            f"approve_plan(plan_id=\"{plan['plan_id']}\", accept_recommendations=true)；用户有指定就用 model_slots / mcp_bindings 传入；"
            "只有返回 approved 才能使用新编号执行，pending 必须重审。用户没批准前不要派任何子代理、也不要调用 execute_plan。）"
        )
    return card.rstrip() + "\n\n---\n" + hint


def _run_result(run):
    # The full set of orders and the audit log stay on disk.
    keys = ("run_id", "state", "plan_id", "plan_status", "counts", "host", "mode",
            "report_path", "ledger_path", "learning_warning", "local_results")
    compact = {k:run[k] for k in keys if k in run}
    compact["accounting"] = {k:v for k,v in run["accounting"].items() if k != "by_model"}
    compact["ready_orders"] = [{k:v for k,v in order.items() if k not in ("notes","tier_title")}
                               for order in run["ready_orders"]]
    return run["summary_markdown"], compact


def _plan_result(plan):
    omit = {"basis", "task_inputs", "effective_slots", "card_markdown", "selection"}
    data = {k:v for k,v in plan.items() if k not in omit}
    data["selection"] = {k:v for k,v in plan["selection"].items() if k != "catalog"}
    return _plan_agent_text(plan), data


def _validate(schema, value, path="arguments"):
    if "anyOf" in schema:
        for alt in schema["anyOf"]:
            try:
                _validate(alt,value,path)
                return
            except ValueError:
                pass
        raise ValueError(f"{path} 结构不符合约定")
    expected = schema.get("type")
    types = {str:"string",list:"array",dict:"object",bool:"boolean",int:"integer",float:"number",type(None):"null"}
    allowed = expected if isinstance(expected,list) else [expected]
    if expected and types.get(type(value)) not in allowed and not (type(value) is int and "number" in allowed):
        raise ValueError(f"{path} 应为 {expected}")
    if "enum" in schema and value not in schema["enum"]:
        raise ValueError(f"{path} 不在可选值中")
    if type(value) is int and (value < schema.get("minimum",value) or value > schema.get("maximum",value)):
        raise ValueError(f"{path} 数值越界")
    if isinstance(value,dict):
        for key in schema.get("required",[]):
            if key not in value:
                raise ValueError(f"缺少 {path}.{key}")
        for key, data in value.items():
            rule = schema.get("properties",{}).get(key, schema.get("additionalProperties",True))
            if rule is False:
                raise ValueError(f"未知字段 {path}.{key}")
            if isinstance(rule,dict):
                _validate(rule,data,f"{path}.{key}")
    if isinstance(value,list) and "items" in schema:
        for index, item in enumerate(value):
            _validate(schema["items"], item, f"{path}[{index}]")


_TASK_SCHEMA["additionalProperties"] = False
for tool in TOOLS:
    tool["inputSchema"]["additionalProperties"] = False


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
        args = {} if arguments is None else arguments
        spec = next((t for t in TOOLS if t["name"] == name),None)
        if not spec:
            raise ValueError(f"未知工具 {name}")
        _validate(spec["inputSchema"], args)
        svc = self.service()
        if name == "stabschef_status":
            st = svc.status(args.get("plan_id"))
            if args.get("plan_id"):
                return st.pop("markdown"), st
            text = st["markdown"] + (
                "\n\n---\n（给主对话：首次激活保持安静，不用向用户提问；等用户给出任务后，用你自己当前的模型拆分任务并调用 plan_task。"
                "第一次的计划卡片会顺带给出五档模型选型与已有 MCP 分档，让用户确认。）"
            )
            return text, st
        if name == "plan_task":
            plan = svc.plan_task(
                goal=args.get("goal", ""),
                tasks=args.get("tasks"),
                options=args.get("options"),
                context_paths=args.get("context_paths"),
                budget_tokens=args.get("budget_tokens"),
            )
            return _plan_result(plan)
        if name == "revise_plan":
            plan = svc.revise_plan(
                plan_id=args.get("plan_id", ""),
                goal=args.get("goal"),
                changes=args.get("changes"),
                tasks=args.get("tasks"),
                options=args.get("options"),
                context_paths=args.get("context_paths"),
                budget_tokens=args.get("budget_tokens"),
            )
            return _plan_result(plan)
        if name == "approve_plan":
            if os.environ.get("STABSCHEF_APPROVAL", "host") != "host":
                raise ValueError("已启用独立审批，请由用户在本机运行 stabschef approve PLAN_ID")
            plan = svc.approve_plan(
                plan_id=args.get("plan_id", ""),
                accept_recommendations=bool(args.get("accept_recommendations", False)),
                model_slots=args.get("model_slots"),
                mcp_bindings=args.get("mcp_bindings"),
                budget_tokens=args.get("budget_tokens"),
            )
            return _plan_result(plan)
        if name == "execute_plan":
            run = svc.execute_plan(plan_id=args.get("plan_id", ""))
            return _run_result(run)
        if name == "record_task_result":
            run = svc.record_task_result(
                plan_id=args.get("plan_id", ""),
                task_id=args.get("task_id", ""),
                status=args.get("status", ""),
                summary=args.get("summary"),
                output=args.get("output"),
                session_id=args.get("session_id"),
                actual_model=args.get("actual_model"),
                tokens=args.get("tokens"),
                cost=args.get("cost"),
                error=args.get("error"),
            )
            return _run_result(run)
        raise ValueError(f"未知工具: {name}")

    # -- JSON-RPC ----------------------------------------------------------

    def handle_message(self, msg: Any) -> dict[str, Any] | None:
        if not isinstance(msg, dict) or msg.get("jsonrpc") != "2.0":
            return {"jsonrpc": "2.0", "id": None, "error": {"code": -32600, "message": "Invalid Request"}}
        method = msg.get("method")
        req_id = msg.get("id")
        if not isinstance(method,str):
            return {"jsonrpc":"2.0","id":req_id,"error":{"code":-32600,"message":"Invalid Request"}}
        if req_id is None:
            return None
        params = msg.get("params", {})
        if not isinstance(params,dict):
            return {"jsonrpc":"2.0","id":req_id,"error":{"code":-32602,"message":"Invalid params"}}
        if method == "initialize":
            supported = ("2025-06-18", "2025-03-26", "2024-11-05", "2025-11-25")
            protocol = params.get("protocolVersion")
            self.client_info = params.get("clientInfo") or {}
            self.client_capabilities = params.get("capabilities") or {}
            return {
                "jsonrpc": "2.0",
                "id": req_id,
                "result": {
                    "protocolVersion": protocol if protocol in supported else supported[0],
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
                text, structured = self.call_tool(name, arguments)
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
            sys.stdout.write(json.dumps(resp, ensure_ascii=False, separators=(",",":")) + "\n")
            sys.stdout.flush()


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description="Stabschef MCP server (stdio transport)")
    parser.add_argument("--workspace", default=None, help="Project workspace (default: $STABSCHEF_WORKSPACE or cwd)")
    parser.add_argument("--host", default=None, help="codex | claude-code | dsh | opencode | minimax-code (default: auto-detect)")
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
