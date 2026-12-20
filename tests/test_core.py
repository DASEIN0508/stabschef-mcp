from __future__ import annotations

import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from stabschef.adapters import claude_code, codex, dsh, minimax_code, opencode
from stabschef.adapters.base import safe_output_rel
from stabschef.catalog import detect_catalog, suggest_slots
from stabschef.config import load_local, load_rules
from stabschef.mcp_inventory import suggest_mcp_tier, validate_binding
from stabschef.mcp_server import TOOLS, McpServer
from stabschef.routing import route_tier
from stabschef.service import StabschefService
from stabschef.tiers import load_tiers, pick_effort

CATALOG = [
    {"id": "flash", "name": "Flash", "variants": ["low", "high", "max"], "price_in": 0.15, "price_out": 0.6},
    {"id": "pro", "name": "Pro", "variants": ["high", "max"], "price_in": 0.66, "price_out": 1.98},
]


def _write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


class BaseTmp(unittest.TestCase):
    def setUp(self) -> None:
        self._td = tempfile.TemporaryDirectory(prefix="stabschef-test-")
        self.root = Path(self._td.name)
        self.ws = self.root / "ws"
        self.ws.mkdir()
        self.codex_home = self.root / "codex-home"
        self.codex_home.mkdir()
        self.xdg = self.root / "xdg"
        self.xdg.mkdir()
        self.catalog_file = self.root / "catalog.json"
        self.catalog_file.write_text(json.dumps(CATALOG), encoding="utf-8")
        self.env_patch = mock.patch.dict(
            os.environ,
            {
                "STABSCHEF_CATALOG_FILE": str(self.catalog_file),
                "CODEX_HOME": str(self.codex_home),
                "XDG_CONFIG_HOME": str(self.xdg),
                "STABSCHEF_HOST": "",
            },
            clear=False,
        )
        self.env_patch.start()

    def tearDown(self) -> None:
        self.env_patch.stop()
        self._td.cleanup()


class TestTierMath(unittest.TestCase):
    def test_pick_effort(self) -> None:
        self.assertEqual(pick_effort(["low", "high", "max"], "highest"), "max")
        self.assertEqual(pick_effort(["low", "high", "max"], "middle"), "high")
        self.assertEqual(pick_effort(["high", "max"], "middle"), "high")
        self.assertEqual(pick_effort(["high", "max"], "highest"), "max")
        self.assertEqual(pick_effort(["low", "medium", "high", "xhigh", "max"], "middle"), "high")
        self.assertEqual(pick_effort([], "highest"), None)
        self.assertEqual(pick_effort(["low", "high"], "lowest"), "low")
        self.assertEqual(pick_effort(["low", "max"], "xhigh"), "xhigh")

    def test_tiers_have_five(self) -> None:
        doc = load_tiers()
        self.assertEqual(list(doc["tiers"].keys()), ["vernunft", "anschauung", "tat", "technik", "dasein"])
        self.assertEqual(doc["tiers"]["vernunft"]["effort"], "highest")
        self.assertEqual(doc["tiers"]["technik"]["effort"], "middle")
        self.assertEqual(doc["tiers"]["dasein"]["effort"], "highest")


class TestRouting(unittest.TestCase):
    def setUp(self) -> None:
        self.rules = load_rules(Path(tempfile.gettempdir()) / "no-such-stab-dir")

    def test_keyword_routes(self) -> None:
        self.assertEqual(route_tier("翻译这段文字", "", self.rules)["tier"], "vernunft")
        self.assertEqual(route_tier("帮我定位登录 bug 的位置", "", self.rules)["tier"], "anschauung")
        self.assertEqual(route_tier("修复登录 bug 并跑测试", "", self.rules)["tier"], "tat")
        self.assertEqual(route_tier("联网查一下最新资料", "", self.rules)["tier"], "technik")
        self.assertEqual(route_tier("用 OpenMotion 做一个视频", "", self.rules)["tier"], "dasein")
        self.assertEqual(route_tier("今天天气不错", "", self.rules)["tier"], "tat")


class TestCatalogAndMcp(BaseTmp):
    def test_catalog_suggestions(self) -> None:
        self.assertEqual(detect_catalog("codex", self.ws)[0]["id"], "flash")
        sug = suggest_slots(CATALOG)
        self.assertEqual(sug["economy"]["model"], "flash")
        self.assertEqual(sug["flagship"]["model"], "pro")

    def test_codex_models_json(self) -> None:
        models = {
            "models": [
                {"slug": "a-flash", "display_name": "A Flash", "supported_reasoning_levels": [{"effort": "low"}, {"effort": "high"}, {"effort": "max"}]},
                {"slug": "a-pro", "display_name": "A Pro", "supported_reasoning_levels": [{"effort": "high"}, {"effort": "max"}]},
            ]
        }
        (self.codex_home / "models.json").write_text(json.dumps(models), encoding="utf-8")
        with mock.patch.dict(os.environ, {"STABSCHEF_CATALOG_FILE": ""}):
            cat = detect_catalog("codex", self.ws)
        self.assertEqual([m["id"] for m in cat], ["a-flash", "a-pro"])
        self.assertEqual(cat[0]["variants"], ["low", "high", "max"])
        self.assertEqual(cat[1]["variants"], ["high", "max"])

    def test_mcp_inventory_and_binding(self) -> None:
        _write(self.ws / ".stabschef" / "mcp_servers.yaml", "- name: openmotion\n- name: docs-search\n- name: mystery\n")
        (self.codex_home / "config.toml").write_text('[mcp_servers.existing]\ncommand = "x"\n', encoding="utf-8")
        svc = StabschefService(workspace=self.ws, host="codex")
        st = svc.status()
        names = [m["name"] for m in st["mcp_servers"]]
        self.assertIn("existing", names)
        self.assertIn("openmotion", names)
        self.assertIn("docs-search", names)
        self.assertEqual(suggest_mcp_tier("docs-search")["tier"], "anschauung")
        self.assertEqual(suggest_mcp_tier("openmotion")["tier"], "dasein")
        self.assertEqual(validate_binding("unused"), "unused")
        with self.assertRaises(ValueError):
            validate_binding("vernunft")


class TestPlanFlow(BaseTmp):
    def _mcp_file(self) -> None:
        _write(self.ws / ".stabschef" / "mcp_servers.yaml", "- name: openmotion\n- name: docs-search\n- name: mystery\n")

    def test_first_plan_selection_approval_and_native_dispatch(self) -> None:
        self._mcp_file()
        svc = StabschefService(workspace=self.ws, host="opencode")
        plan = svc.plan_task(
            "修复登录问题并总结",
            tasks=[
                {"title": "定位登录 bug", "detail": "读代码", "execution": "main"},
                {"title": "修复登录 bug 并跑测试", "tier": "tat", "execution": "dispatch", "depends_on": ["T1"], "estimated_task_tokens": 5000},
                {"title": "用 OpenMotion 做一个视频", "tier": "dasein", "execution": "main"},
                {"title": "查资料并整理", "tier": "technik", "execution": "main"},
            ],
        )
        self.assertEqual(plan["status"], "pending")
        self.assertTrue(plan["selection"]["models_needed"])
        self.assertTrue(plan["selection"]["mcp_needed"])
        card = plan["card_markdown"]
        self.assertIn("五档模型选型", card)
        self.assertIn("已有 MCP 分档", card)
        self.assertIn("openmotion", card)
        self.assertIn("docs-search", card)
        rows = {r["id"]: r for r in plan["tasks"]}
        self.assertEqual(rows["T1"]["model"], "主对话（未指定）")
        self.assertEqual(rows["T2"]["effort"], "max")
        self.assertIsNone(rows["T3"]["effort"])
        self.assertIsNone(rows["T4"]["effort"])
        with self.assertRaises(ValueError):
            svc.execute_plan(plan["plan_id"])

        approved = svc.approve_plan(plan["plan_id"], accept_recommendations=True)
        self.assertEqual(approved["status"], "approved")
        self.assertFalse(approved["selection"]["models_needed"])
        self.assertFalse(approved["selection"]["mcp_needed"])
        loc = load_local(self.ws)
        self.assertEqual(loc["model_slots"]["economy"]["model"], "flash")
        self.assertEqual(loc["model_slots"]["flagship"]["model"], "pro")
        self.assertEqual(loc["mcp_bindings"]["openmotion"], "dasein")
        self.assertEqual(loc["mcp_bindings"]["docs-search"], "anschauung")

        # execute_plan no longer runs anything itself; it prepares native dispatch orders.
        run = svc.execute_plan(approved["plan_id"])
        self.assertEqual(run["state"], "running")
        self.assertEqual(run["mode"], "native")
        self.assertTrue(Path(run["report_path"]).exists())
        self.assertTrue(Path(run["ledger_path"]).exists())
        self.assertEqual([t["status"] for t in run["tasks"] if t["id"] == "T1"], ["issued"])
        self.assertEqual([o["task_id"] for o in run["ready_orders"]], ["T1","T3","T4"])
        for tid in ("T3", "T4", "T1"):
            run = svc.record_task_result(approved["plan_id"], tid, "succeeded", summary="主对话完成")
        order = run["ready_orders"][0]
        self.assertEqual(len(run["ready_orders"]), 1)
        Path(order["output_abs"]).write_text("OK", encoding="utf-8")
        self.assertEqual(order["task_id"], "T2")
        self.assertEqual(order["tool"], "subagent")
        self.assertEqual(order["params"]["agent"], "tat")
        self.assertEqual(order["params"]["model"], "flash#max")
        self.assertIn("子任务 T2", order["params"]["prompt"])
        self.assertIn("prompts/T2.md", next(t["prompt_file"] for t in run["tasks"] if t["id"]=="T2"))
        self.assertEqual(svc.load_plan(approved["plan_id"])["status"], "running")

        run2 = svc.record_task_result(
            approved["plan_id"], "T2", "succeeded",
            summary="修好了，测试通过", session_id="ses_child_1",
            tokens={"input": 1000, "output": 20},
        )
        self.assertEqual(run2["state"], "succeeded")
        self.assertEqual(svc.load_plan(approved["plan_id"])["status"], "executed")
        t2 = [t for t in run2["tasks"] if t["id"] == "T2"][0]
        self.assertEqual(t2["status"], "succeeded")
        self.assertEqual(t2["session_id"], "ses_child_1")
        self.assertEqual(t2["tokens"], {"input": 1000, "output": 20})
        self.assertEqual(run2["ready_orders"], [])
        self.assertIn("检查页", run2["summary_markdown"])

    def test_explicit_choices_and_unassigned_guard(self) -> None:
        self._mcp_file()
        svc = StabschefService(workspace=self.ws, host="codex")
        plan = svc.plan_task("改代码", tasks=[{"title": "修复 bug 并跑测试", "tier": "tat", "execution": "dispatch"}])
        with self.assertRaises(ValueError):
            svc.approve_plan(plan["plan_id"])
        with self.assertRaises(ValueError) as ctx:
            svc.approve_plan(plan["plan_id"], model_slots={"economy": "flash", "flagship": "pro"})
        self.assertIn("MCP", str(ctx.exception))
        with self.assertRaises(ValueError):
            svc.approve_plan(plan["plan_id"], model_slots={"economy": "pro", "flagship": "pro"}, mcp_bindings={"openmotion": "vernunft"})
        approved = svc.approve_plan(
            plan["plan_id"],
            model_slots={"economy": "pro", "flagship": {"model": "pro", "variants": ["high", "max"]}},
            mcp_bindings={"openmotion": "tat", "docs-search": "anschauung", "mystery": "unused"},
        )
        loc = load_local(self.ws)
        self.assertEqual(loc["mcp_bindings"]["mystery"], "unused")
        self.assertEqual(loc["mcp_bindings"]["openmotion"], "tat")
        rows = {r["id"]: r for r in approved["tasks"]}
        self.assertEqual(rows["T1"]["model"], "pro")
        self.assertEqual(rows["T1"]["effort"], "max")
        self.assertEqual(approved["selection"]["mcp_servers"][0]["status"], "bound")

    def test_revise_invalidates_old_plan_and_new_mcp_question(self) -> None:
        self._mcp_file()
        svc = StabschefService(workspace=self.ws, host="codex")
        p1 = svc.plan_task("改代码", tasks=[{"title": "修复 bug 并跑测试", "tier": "tat", "execution": "dispatch"}])
        p2 = svc.revise_plan(p1["plan_id"], goal="改两个地方")
        self.assertNotEqual(p1["plan_id"], p2["plan_id"])
        with self.assertRaises(ValueError):
            svc.approve_plan(p1["plan_id"], accept_recommendations=True)
        svc.approve_plan(p2["plan_id"], accept_recommendations=True)
        _write(
            self.ws / ".stabschef" / "mcp_servers.yaml",
            "- name: openmotion\n- name: docs-search\n- name: mystery\n- name: new-niche-mcp\n",
        )
        p3 = svc.plan_task("再改一处", tasks=[{"title": "修复 bug 并跑测试", "tier": "tat", "execution": "dispatch"}])
        self.assertTrue(p3["selection"]["mcp_needed"])
        self.assertIn("new-niche-mcp", p3["card_markdown"])
        self.assertEqual([m["name"] for m in p3["selection"]["mcp_servers"] if m["status"] == "unassigned"], ["new-niche-mcp"])
        with self.assertRaises(ValueError):
            svc.approve_plan(p3["plan_id"])
        p3b = svc.approve_plan(p3["plan_id"], mcp_bindings={"new-niche-mcp": "tat"})
        self.assertEqual(p3b["status"], "pending")
        self.assertEqual(svc.approve_plan(p3b["plan_id"])["status"], "approved")

    def test_budget_estimate_is_informational_only(self) -> None:
        self._mcp_file()
        svc = StabschefService(workspace=self.ws, host="codex")
        plan = svc.plan_task(
            "大活",
            tasks=[{"title": "修复 bug 并跑测试", "tier": "tat", "execution": "dispatch", "estimated_task_tokens": 9000}],
        )
        ap = svc.approve_plan(plan["plan_id"], accept_recommendations=True, budget_tokens=1000)
        self.assertTrue(ap["budget"]["over_budget"])
        self.assertTrue(any("超过参考值" in w for w in ap["warnings"]))
        self.assertEqual(ap["status"], "pending")
        with self.assertRaises(ValueError):
            svc.execute_plan(ap["plan_id"])
        ap = svc.approve_plan(ap["plan_id"])
        run = svc.execute_plan(ap["plan_id"])  # must NOT be blocked by the estimate
        self.assertEqual(run["state"], "running")
        self.assertEqual(len(run["orders"]), 1)

    def test_status_includes_host_limitations(self) -> None:
        svc = StabschefService(workspace=self.ws, host="minimax-code")
        st = svc.status()
        self.assertTrue(st["limitations"])
        self.assertTrue(any("run_code" in x for x in st["limitations"]))
        self.assertTrue(any("STABSCHEF_WORKSPACE" in x for x in st["limitations"]))
        self.assertIn("本宿主已知限制", st["markdown"])

    def test_native_orders_carry_host_limitations(self) -> None:
        svc = StabschefService(workspace=self.ws, host="minimax-code")
        plan = svc.plan_task("回复 OK 测试", tasks=[{"id": "T1", "title": "回复 OK", "tier": "vernunft", "execution": "dispatch"}])
        ap = svc.approve_plan(plan["plan_id"], accept_recommendations=True, model_slots={"economy": "minimax/DeepSeek-Flash", "flagship": "minimax/DeepSeek-Flash"})
        self.assertEqual(ap["status"], "pending")
        with self.assertRaises(ValueError):
            svc.execute_plan(ap["plan_id"])
        ap = svc.approve_plan(ap["plan_id"])
        run = svc.execute_plan(ap["plan_id"])
        notes = run["orders"][0]["notes"]
        self.assertTrue(any(x.startswith("宿主限制：") for x in notes))
        self.assertTrue(any("run_code" in x for x in notes))

    def test_dependency_order_failure_blocks_dependents_and_records_report(self) -> None:
        svc = StabschefService(workspace=self.ws, host="opencode")
        plan = svc.plan_task(
            "三个任务",
            tasks=[
                {"id": "T1", "title": "修复 bug 并跑测试", "tier": "tat", "execution": "dispatch", "estimated_task_tokens": 4000},
                {"id": "T2", "title": "重构并测试清理逻辑", "tier": "tat", "execution": "dispatch", "depends_on": ["T1"], "estimated_task_tokens": 4000},
                {"id": "T3", "title": "定位代码并复核", "tier": "anschauung", "execution": "dispatch", "estimated_task_tokens": 4000},
            ],
        )
        ap = svc.approve_plan(plan["plan_id"], accept_recommendations=True)
        run = svc.execute_plan(ap["plan_id"])
        self.assertEqual([o["task_id"] for o in run["ready_orders"]], ["T1", "T3"])
        # T2 depends on T1: cannot record success first
        with self.assertRaises(ValueError):
            svc.record_task_result(ap["plan_id"], "T2", "succeeded")
        # T3 succeeds independently
        run = svc.record_task_result(ap["plan_id"], "T3", "succeeded", summary="定位完成", session_id="ses_t3")
        self.assertEqual(run["state"], "running")
        self.assertEqual(run["ready_orders"], [])  # T1 already issued
        # T1 fails -> T2 auto-blocked -> run becomes partial (not all succeeded)
        run = svc.record_task_result(ap["plan_id"], "T1", "failed", error="模型超时")
        statuses = {t["id"]: t["status"] for t in run["tasks"]}
        self.assertEqual(statuses, {"T1": "failed", "T2": "blocked", "T3": "succeeded"})
        self.assertEqual(run["state"], "partial")
        self.assertEqual(svc.load_plan(ap["plan_id"])["status"], "partial")
        self.assertEqual(run["ready_orders"], [])
        html = Path(run["report_path"]).read_text(encoding="utf-8")
        self.assertIn("Stabschef 执行台账", html)
        self.assertIn("blocked", html)
        with self.assertRaises(ValueError):
            svc.record_task_result(ap["plan_id"], "T3", "succeeded")
        with self.assertRaises(ValueError):
            svc.record_task_result(ap["plan_id"], "T9", "succeeded")
        with self.assertRaises(ValueError):
            svc.record_task_result(ap["plan_id"], "T1", "maybe")

    def test_custom_output_path_honored_and_sanitized(self) -> None:
        svc = StabschefService(workspace=self.ws, host="opencode")
        plan = svc.plan_task(
            "输出路径",
            tasks=[
                {"id": "T1", "title": "修复 bug 并跑测试", "tier": "tat", "execution": "dispatch", "output": "reports/custom.md"},
                {"id": "T2", "title": "写入总结", "tier": "tat", "execution": "dispatch", "output": "../../evil.md"},
            ],
        )
        self.assertEqual(safe_output_rel("../../evil.md", "T2"), "outputs/T2.md")
        ap = svc.approve_plan(plan["plan_id"], accept_recommendations=True)
        run = svc.execute_plan(ap["plan_id"])
        orders = {o["task_id"]: o for o in run["orders"]}
        self.assertEqual(orders["T1"]["output"], "reports/custom.md")
        self.assertTrue(orders["T1"]["output_abs"].endswith("reports\\custom.md") or orders["T1"]["output_abs"].endswith("reports/custom.md"))
        self.assertEqual(orders["T2"]["output"], "outputs/T2.md")
        self.assertIn("reports/custom.md", orders["T1"]["params"]["prompt"].replace("\\", "/"))


class TestNativeOrders(unittest.TestCase):
    def _task(self) -> dict:
        return {"id": "T1", "title": "do it", "detail": "x", "depends_on": []}

    def _kw(self, **over: object) -> dict:
        kw = dict(
            tier_id="technik",
            resolved={"model": "flash", "effort": "high"},
            task=self._task(),
            prompt="hello prompt",
            run_id="run_1",
            output_rel="outputs/T1.md",
            output_abs="/tmp/run_1/outputs/T1.md",
            workspace="/tmp/ws",
            local={},
        )
        kw.update(over)
        return kw

    def test_opencode_order_matches_verified_subagent_input(self) -> None:
        order = opencode.build_order(**self._kw())
        self.assertEqual(order["host"], "opencode")
        self.assertEqual(order["tool"], "subagent")
        self.assertEqual(set(order["params"].keys()), {"agent", "description", "model", "prompt"})
        self.assertEqual(order["params"]["agent"], "technik")
        self.assertEqual(order["params"]["model"], "flash#high")
        self.assertEqual(order["params"]["prompt"], "hello prompt")
        self.assertIn("subagent", order["notes"][0])

    def test_codex_order_uses_spawn_agent_fields(self) -> None:
        order = codex.build_order(**self._kw(tier_id="tat", resolved={"model": "deepseek-flash", "effort": "max"}))
        self.assertEqual(order["tool"], "spawn_agent")
        self.assertEqual(order["params"]["fork_turns"], "all")
        self.assertEqual(order["params"]["model"], "deepseek-flash")
        self.assertEqual(order["params"]["reasoning_effort"], "max")
        self.assertEqual(order["params"]["message"], "hello prompt")
        self.assertTrue(any("fork_turns" in n for n in order["notes"]))

    def test_claude_code_and_dsh_orders_are_explicit_about_limits(self) -> None:
        cc = claude_code.build_order(**self._kw(tier_id="anschauung", resolved={"model": "haiku", "effort": "max"}))
        self.assertEqual(cc["tool"], "Agent")
        self.assertEqual(cc["params"]["subagent_type"], "anschauung")
        self.assertEqual(cc["params"]["model"], "haiku")
        self.assertTrue(any("未实机验证" in n for n in cc["notes"]))
        d = dsh.build_order(**self._kw(tier_id="tat", resolved={"model": "deepseek-flash", "effort": "max"}))
        self.assertEqual(d["tool"], "subagent")
        self.assertEqual(d["params"]["provider"], "deepseek-official")
        self.assertEqual(d["params"]["model"], "deepseek-flash")
        self.assertEqual(d["params"]["reasoning_effort"], "max")
        self.assertIn("prompt", d["params"])
        self.assertTrue(any("模型选择" in n for n in d["notes"]))

    def test_minimax_code_order_uses_task_fields(self) -> None:
        from stabschef.adapters.base import build_task_prompt

        task = {"id": "T1", "title": "do it", "detail": "x", "depends_on": []}
        real_prompt = build_task_prompt(task=task, run_id="run_1", workspace="/ws", output_abs="/tmp/out/T1.md")
        order = minimax_code.build_order(
            **self._kw(tier_id="tat", task=task, prompt=real_prompt, resolved={"model": "minimax/DeepSeek-Flash", "effort": "max"})
        )
        self.assertEqual(order["host"], "minimax-code")
        self.assertEqual(order["tool"], "task")
        self.assertEqual(order["params"]["agent_name"], "worker")
        self.assertEqual(order["params"]["model"], "minimax/DeepSeek-Flash")
        self.assertEqual(order["params"]["effort"], "max")
        self.assertFalse(order["params"]["run_in_background"])
        self.assertIn("把最终结果写进这个文件", order["params"]["prompt"])
        explore = minimax_code.build_order(
            **self._kw(tier_id="anschauung", task=task, prompt=real_prompt, resolved={"model": "minimax/DeepSeek-Flash", "effort": "low"})
        )
        self.assertEqual(explore["params"]["agent_name"], "explore")
        # read-only roles must not be told to write the output file (MiniMax Code returns ROLE_MISMATCH)
        self.assertNotIn("把最终结果写进这个文件", explore["params"]["prompt"])
        self.assertIn("不要创建、修改或写入任何文件", explore["params"]["prompt"])
        self.assertIn("## 任务说明", explore["params"]["prompt"])


class TestMcpProtocol(BaseTmp):
    def test_initialize_list_and_full_native_loop(self) -> None:
        srv = McpServer(workspace=str(self.ws), host="opencode")
        init = srv.handle_message(
            {
                "jsonrpc": "2.0",
                "id": 1,
                "method": "initialize",
                "params": {"protocolVersion": "2025-06-18", "clientInfo": {"name": "opencode", "version": "x"}},
            }
        )
        self.assertEqual(init["result"]["serverInfo"]["name"], "stabschef-mcp")
        self.assertIsNone(srv.handle_message({"jsonrpc": "2.0", "method": "notifications/initialized"}))
        listed = srv.handle_message({"jsonrpc": "2.0", "id": 2, "method": "tools/list"})
        names = [t["name"] for t in listed["result"]["tools"]]
        self.assertEqual(
            names,
            ["stabschef_status", "plan_task", "revise_plan", "approve_plan", "execute_plan", "record_task_result"],
        )
        self.assertEqual(len(TOOLS), 6)
        called = srv.handle_message(
            {"jsonrpc": "2.0", "id": 3, "method": "tools/call", "params": {"name": "stabschef_status", "arguments": {}}}
        )
        self.assertFalse(called["result"]["isError"])
        self.assertIn("Stabschef", called["result"]["content"][0]["text"])
        planned = srv.handle_message(
            {
                "jsonrpc": "2.0",
                "id": 4,
                "method": "tools/call",
                "params": {
                    "name": "plan_task",
                    "arguments": {"goal": "改代码", "tasks": [{"title": "修复 bug 并跑测试", "execution": "dispatch"}]},
                },
            }
        )
        self.assertFalse(planned["result"]["isError"])
        text = planned["result"]["content"][0]["text"]
        self.assertIn("五档模型选型", text)
        self.assertIn("approve_plan", text)
        plan_id = planned["result"]["structuredContent"]["plan_id"]
        approved = srv.handle_message(
            {
                "jsonrpc": "2.0",
                "id": 5,
                "method": "tools/call",
                "params": {"name": "approve_plan", "arguments": {"plan_id": plan_id, "accept_recommendations": True}},
            }
        )
        self.assertFalse(approved["result"]["isError"])
        approved_id = approved["result"]["structuredContent"]["plan_id"]
        executed = srv.handle_message(
            {"jsonrpc": "2.0", "id": 6, "method": "tools/call", "params": {"name": "execute_plan", "arguments": {"plan_id": approved_id}}}
        )
        self.assertFalse(executed["result"]["isError"])
        ex_text = executed["result"]["content"][0]["text"]
        self.assertIn("subagent", ex_text)
        self.assertIn("record_task_result", ex_text)
        output = executed["result"]["structuredContent"]["ready_orders"][0]["output_abs"]
        Path(output).write_text("OK", encoding="utf-8")
        recorded = srv.handle_message(
            {
                "jsonrpc": "2.0",
                "id": 7,
                "method": "tools/call",
                "params": {
                    "name": "record_task_result",
                    "arguments": {"plan_id": approved_id, "task_id": "T1", "status": "succeeded", "summary": "OK", "output": "outputs/T1.md"},
                },
            }
        )
        self.assertFalse(recorded["result"]["isError"])
        self.assertEqual(recorded["result"]["structuredContent"]["state"], "succeeded")
        unknown = srv.handle_message({"jsonrpc": "2.0", "id": 8, "method": "nope"})
        self.assertEqual(unknown["error"]["code"], -32601)
        err_call = srv.handle_message(
            {"jsonrpc": "2.0", "id": 9, "method": "tools/call", "params": {"name": "plan_task", "arguments": {"goal": ""}}}
        )
        self.assertTrue(err_call["result"]["isError"])


if __name__ == "__main__":
    unittest.main()
