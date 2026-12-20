from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import json

from test_core import BaseTmp
from stabschef.service import StabschefService
from stabschef.config import load_local, save_local


class Transitions(BaseTmp):
    def setUp(self):
        super().setUp()
        self.s = StabschefService(self.ws, "minimax-code")

    def approved(self, *rows):
        p = self.s.plan_task("example", tasks=list(rows))
        return self.s.approve_plan(p["plan_id"], accept_recommendations=True)["plan_id"]

    def test_main_only(self):
        pid = self.approved()
        self.assertEqual(self.s.execute_plan(pid)["ready_orders"][0]["tool"], "main")
        result = self.s.record_task_result(pid, "T1", "succeeded", summary="done")
        self.assertEqual(result["state"], "succeeded")

    def test_no_dropped_runs(self):
        pid = self.approved()
        self.s.execute_plan(pid)
        other = self.s.plan_task("example")
        self.assertNotEqual(pid, other["plan_id"])
        self.assertEqual(self.s.load_plan(pid)["status"], "running")
        with self.assertRaises(ValueError):
            self.s.revise_plan(pid)
        with self.assertRaises(ValueError):
            self.s.revise_plan(self.s.revise_plan(other["plan_id"])["plan_id"] + "/")

    def test_concurrent_start(self):
        pid = self.approved()
        def start(_):
            try:
                return self.s.execute_plan(pid)["state"]
            except ValueError:
                return "denied"
        with ThreadPoolExecutor(2) as pool:
            self.assertCountEqual(pool.map(start, range(2)), ["running", "denied"])
        self.assertEqual(len(list((self.ws/".stabschef/runs").iterdir())), 1)

    def test_readonly_and_mixed_failure(self):
        pid = self.approved({"title":"a","execution":"dispatch","tier":"anschauung"},
                            {"title":"b","depends_on":["T1"]},
                            {"title":"c","depends_on":["T2"],"execution":"dispatch"})
        run = self.s.execute_plan(pid)
        row = run["ready_orders"][0]
        self.assertFalse(row["output"])
        saved = Path(run["ledger_path"]).parent / row["prompt_file"]
        self.assertEqual(saved.read_text(encoding="utf-8"), row["params"]["prompt"])
        self.assertNotIn("把最终结果写进这个文件", row["params"]["prompt"])
        with self.assertRaises(ValueError):
            self.s.record_task_result(pid, "T2", "failed")
        done = self.s.record_task_result(pid, "T1", "failed")
        self.assertEqual(done["counts"], {"blocked":2, "failed":1})

    def test_missing_output(self):
        pid = self.approved({"title":"a","execution":"dispatch","tier":"tat"})
        task = self.s.execute_plan(pid)["ready_orders"][0]
        with self.assertRaises(ValueError):
            self.s.record_task_result(pid, "T1", "succeeded")
        Path(task["output_abs"]).write_text("ok", encoding="utf-8")
        with self.assertRaises(ValueError):
            self.s.record_task_result(pid, "T1", "succeeded", output="wrong.md")
        self.assertEqual(self.s.record_task_result(pid, "T1", "succeeded")["state"], "succeeded")

    def test_adapter_change(self):
        pid = self.approved({"title":"a","execution":"dispatch","tier":"anschauung"})
        cfg = load_local(self.ws)
        cfg["adapters"] = {"minimax-code":{"agent_map":{"anschauung":"worker"}}}
        save_local(self.ws, cfg)
        with self.assertRaises(ValueError):
            self.s.execute_plan(pid)

    def test_changed_rows(self):
        pid = self.approved()
        p = self.s._plan_path(pid)
        obj = json.loads(p.read_text(encoding="utf-8"))
        obj["tasks"][0]["title"] = "changed"
        p.write_text(json.dumps(obj), encoding="utf-8")
        with self.assertRaises(ValueError):
            self.s.execute_plan(pid)

    def test_bad_ids(self):
        for tid in ("../../../t", "NUL", "a/b", "abc.txt", "a:"):
            with self.assertRaises(ValueError):
                self.s.plan_task("x", tasks=[{"id":tid,"title":"x"}])
