from test_core import BaseTmp
from stabschef.service import StabschefService
from stabschef.mcp_server import McpServer


class Budget(BaseTmp):
    def setUp(self):
        super().setUp()
        self.s = StabschefService(self.ws, "codex")
        self.tasks = [
            dict(title="main | item", estimated_task_tokens=1200),
            dict(title="build", tier="tat", execution="dispatch", input_tokens=1000, output_tokens=300,
                 overhead_tokens=100, cached_tokens=150, reasoning_tokens=50, depends_on=["T1"]),
            dict(title="review", execution="dispatch", tier="technik", estimated_task_tokens=5000)]
        self.options = dict(main_model="pro", planning_tokens=300, model_budgets={"pro":50})

    def test_preflight(self):
        p = self.s.plan_task("example", self.tasks, options=self.options)
        b = p["budget"]
        self.assertEqual(b["by_model"], {"flash":1400,"pro":14315})
        self.assertEqual(b["estimated_total_tokens"], 15715)
        self.assertEqual(b["with_reserve"], 18858)
        self.assertEqual(b["exceeded_models"], ["pro"])
        self.assertEqual(p["tasks"][1]["estimate"]["input"], 1100)
        self.assertEqual([x["by_model"].get("pro",0) for x in b["strategies"]], [1500,14315,15715])
        self.assertIn("main ｜ item", p["card_markdown"])
        self.assertIn("15,715", p["card_markdown"])
        self.assertFalse(any((self.ws/".stabschef/runs").iterdir()))

    def test_single_edit(self):
        p = self.s.plan_task("example", self.tasks, options=self.options)
        revised = self.s.revise_plan(p["plan_id"], changes={"T2":{"slot":"flagship","effort":"high"}},
                                     options={"reserve_percent":0})
        self.assertEqual(revised["tasks"][0], p["tasks"][0])
        self.assertEqual(revised["tasks"][1]["model"], "pro")
        self.assertEqual(revised["budget"]["by_model"], {"pro":15715})
        self.assertEqual(revised["budget"]["with_reserve"],15715)
        with self.assertRaises(ValueError):
            self.s.approve_plan(p["plan_id"],accept_recommendations=True)

    def test_wire_strategy(self):
        mcp = McpServer(service=self.s)
        _, p = mcp.call_tool("plan_task", {"goal":"example","tasks":self.tasks,"options":self.options})
        _, new = mcp.call_tool("revise_plan", {"plan_id":p["plan_id"],"options":{"strategy":"economy"},
                                               "changes":{"T1":{"estimated_task_tokens":900}}})
        self.assertEqual(new["tasks"][2]["model"], "flash")
        self.assertEqual(new["budget"]["estimated_total_tokens"], 15415)
        self.assertEqual(new["tasks"][2]["tier"],"technik")

    def test_local_only(self):
        (self.ws/"a.txt").write_bytes(b"one\ntwo")
        tasks = [dict(title="lines", execution="local", path="a.txt", operation="count_lines")]
        p = self.s.plan_task("example", tasks)
        self.assertIsNone(p["budget"]["planning_tokens"])
        self.assertEqual(p["budget"]["estimated_total_tokens"], 0)
        ap = self.s.approve_plan(p["plan_id"])
        result = self.s.execute_plan(ap["plan_id"])
        self.assertEqual(result["tasks"][0]["summary"],"2 lines")
        self.assertEqual(result["state"],"succeeded")
        self.assertFalse(result["ready_orders"])

    def test_local_fail_blocks(self):
        p = self.s.plan_task("example", [dict(title="lines", execution="local", path="missing", operation="file_size"),
                                          dict(title="next", depends_on=["T1"])])
        ap = self.s.approve_plan(p["plan_id"])
        result = self.s.execute_plan(ap["plan_id"])
        self.assertEqual(result["counts"], {"failed":1,"blocked":1})

    def test_invalid(self):
        for kwargs in ({"budget_tokens":-1}, {"options":{"strategy":"best"}},
                       {"tasks":[dict(title="x",input_tokens=2)]},
                       {"tasks":[dict(title="x",input_tokens=5,output_tokens=2,cached_tokens=9)]},
                       {"tasks":[dict(title="x",execution="local",path="../x",operation="file_size")]},
                       {"tasks":[dict(title="x",execution="local",path="x",operation="shell")]},
                       {"tasks":[dict(title="x",estimated_task_tokens=True)]}):
            with self.assertRaises(ValueError):
                self.s.plan_task("example",**kwargs)
