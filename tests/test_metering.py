import os
from pathlib import Path
from unittest.mock import patch

from test_core import BaseTmp
from external import runner
from stabschef.config import load_local, save_local
from stabschef.mcp_server import McpServer
from stabschef.service import StabschefService


class Metering(BaseTmp):
    def setUp(self):
        super().setUp()
        self.s = StabschefService(self.ws, "codex")
        self.m = McpServer(service=self.s)

    def plan(self, count=1):
        return self.s.plan_task("example", tasks=[dict(title="task",estimated_task_tokens=1000)
                                                 for _ in range(count)], options={"main_model":"pro"})

    def start(self,count=1):
        pid = self.s.approve_plan(self.plan(count)["plan_id"])["plan_id"]
        self.s.execute_plan(pid)
        return pid

    def test_partial_read(self):
        pid = self.start(2)
        r = self.s.record_task_result(pid,"T1","succeeded",summary="ok",tokens={"input":12})
        self.assertIsNone(r["accounting"]["reported_task_tokens"])
        self.assertEqual(self.s.status(pid)["issued"],["T2"])
        done = self.s.record_task_result(pid,"T2","succeeded",summary="<b>done</b>",
                tokens={"input":10,"output":3,"cache_read":5,"reasoning":2},actual_model="other")
        self.assertEqual(done["accounting"]["reported_task_tokens"],13)
        self.assertEqual(done["accounting"]["missing_completed"],1)
        self.assertEqual(done["tasks"][1]["delta_tokens"],-987)
        html = Path(done["report_path"]).read_text(encoding="utf-8")
        self.assertIn("&lt;b&gt;done",html)
        self.assertIn("模型与计划不同",html)

    def test_reject_broken_usage(self):
        pid = self.start()
        for data in ({"input":-1},{"input":True},{"total":9,"input":10},
                     {"output":10,"reasoning":11},{"input":1,"cache_read":2},
                     {"input":11,"output":12,"total":44}):
            with self.assertRaises(ValueError):
                self.s.record_task_result(pid,"T1","succeeded",summary="ok",tokens=data)
        self.assertEqual(self.s.status(pid)["issued"],["T1"])

    def test_calibration_and_frozen_plan(self):
        p = self.plan()
        for total in (1000,1500,1700):
            self.s.record_task_result(self.start(),"T1","succeeded",summary="ok",
                                      tokens={"total":total},actual_model="pro")
        q = self.plan()
        self.assertEqual(q["budget"]["estimated_total_tokens"],1500)
        self.assertEqual(q["tasks"][0]["estimate"]["samples"],3)
        approved = self.s.approve_plan(p["plan_id"])
        self.assertEqual(approved["budget"]["estimated_total_tokens"],1000)
        self.s.execute_plan(approved["plan_id"])

    def test_model_unconfirmed_does_not_train(self):
        for _ in range(3):
            self.s.record_task_result(self.start(),"T1","succeeded",summary="ok",tokens={"total":2000})
        self.assertEqual(self.plan()["budget"]["estimated_total_tokens"],1000)

    def test_protocol(self):
        p = self.plan()
        with patch.dict(os.environ, {"STABSCHEF_APPROVAL":"terminal"}):
            with self.assertRaises(ValueError):
                self.m.call_tool("approve_plan", {"plan_id":p["plan_id"]})
        for d in ({"plan_id":p["plan_id"],"accept_recommendations":"false"},
                  {"plan_id":p["plan_id"],"unsupported":True}):
            with self.assertRaises(ValueError):
                self.m.call_tool("approve_plan",d)
        self.assertEqual(self.s.load_plan(p["plan_id"])["status"],"pending")
        out = self.m.handle_message({"jsonrpc":"2.0","id":9,"method":"initialize","params":{"protocolVersion":"unknown"}})
        self.assertEqual(out["result"]["protocolVersion"],"2025-06-18")

    def test_separate_modes(self):
        p = self.s.plan_task("example",tasks=[dict(title="T",execution="dispatch")])
        pid = self.s.approve_plan(p["plan_id"],accept_recommendations=True)["plan_id"]
        with self.assertRaises(ValueError):
            runner.run_plan(self.s,pid,dry_run=False)
        cfg = load_local(self.ws)
        cfg["execution_mode"] = "external_cli"
        save_local(self.ws,cfg)
        p = self.s.plan_task("example",tasks=[dict(title="T",execution="dispatch")])
        pid = self.s.approve_plan(p["plan_id"])["plan_id"]
        with self.assertRaises(ValueError):
            self.s.execute_plan(pid)
        self.assertEqual(runner.run_plan(self.s,pid,dry_run=True)["state"],"dry_run")

    def test_compact_recover(self):
        p = self.plan(2)
        pid = self.s.approve_plan(p["plan_id"])["plan_id"]
        _, r = self.m.call_tool("execute_plan", {"plan_id":pid})
        self.assertNotIn("orders",r)
        self.assertNotIn("tasks",r)
        restart = McpServer(workspace=str(self.ws),host="codex")
        _, st = restart.call_tool("stabschef_status", {"plan_id":pid})
        self.assertEqual(st["issued"],["T1","T2"])
        with self.assertRaises(ValueError):
            restart.call_tool("execute_plan",{"plan_id":pid})
