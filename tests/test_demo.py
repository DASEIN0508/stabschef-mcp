from pathlib import Path

from test_core import BaseTmp
from stabschef.demo import walkthrough, SOL, ASTRA
from stabschef.service import StabschefService
from stabschef.config import load_local,save_local


class Presentation(BaseTmp):
    def test_demo(self):
        target = self.ws/"demo"
        result = walkthrough(target)
        self.assertEqual(result["initial"]["by_model"],{SOL:2400,ASTRA:11200,"本地程序":0})
        self.assertEqual(result["revised"]["by_model"],{SOL:6000,ASTRA:7600,"本地程序":0})
        self.assertEqual(result["accounting"]["reported_task_tokens"],9000)
        self.assertEqual(result["accounting"]["projected_tokens"],13000)
        self.assertEqual(result["state"],"succeeded")
        self.assertEqual(len(list(target.glob("*.html"))),4)
        with self.assertRaises(FileExistsError):
            walkthrough(target)

    def test_html_lifecycle(self):
        svc = StabschefService(self.ws,"codex")
        p = svc.plan_task("<h1>demo</h1>")
        path = Path(p["preview_path"])
        self.assertIn("&lt;h1&gt;",path.read_text(encoding="utf-8"))
        self.assertIn("待批准",path.read_text(encoding="utf-8"))
        svc.revise_plan(p["plan_id"])
        self.assertIn("已失效",path.read_text(encoding="utf-8"))

    def test_rates(self):
        svc = StabschefService(self.ws,"codex")
        local = load_local(self.ws)
        local["pricing"] = {"unit":"demo","per_million":{"flash":{"input":2,"cached":1,"output":4}}}
        save_local(self.ws,local)
        p = svc.plan_task("x",tasks=[dict(title="task",execution="dispatch",tier="tat",overhead_tokens=50,
                                          input_tokens=100,output_tokens=25,cached_tokens=50)])
        self.assertEqual(p["budget"]["cost_label"],"0.000350 demo")

    def test_mcp_scope(self):
        svc = StabschefService(self.ws,"codex")
        (self.ws/".stabschef/mcp_servers.yaml").write_text("- docs-search\n",encoding="utf-8")
        p = svc.plan_task("test",tasks=[{"title":"read","tier":"anschauung","execution":"dispatch"}])
        self.assertEqual(p["tasks"][0]["mcp"],["docs-search"])
        pid = svc.approve_plan(p["plan_id"],accept_recommendations=True)["plan_id"]
        self.assertIn("docs-search",svc.execute_plan(pid)["ready_orders"][0]["params"]["message"])

    def test_codex_fork_choice(self):
        svc = StabschefService(self.ws,"codex")
        config = load_local(self.ws)
        config["adapters"]={"codex":{"fork_turns":"none"}}
        save_local(self.ws,config)
        plan = svc.plan_task("example",tasks=[dict(title="review",execution="dispatch")])
        pid = svc.approve_plan(plan["plan_id"],accept_recommendations=True)["plan_id"]
        self.assertEqual(svc.execute_plan(pid)["ready_orders"][0]["params"]["fork_turns"],"none")

    def test_unknown_not_enabled(self):
        from stabschef.mcp_inventory import suggest_mcp_tier
        self.assertEqual(suggest_mcp_tier("mystery")["tier"],"unused")

    def test_task_edit_leaves_previous_copy_unchanged(self):
        svc = StabschefService(self.ws,"codex")
        p = svc.plan_task("example",tasks=[dict(title="item",input_tokens=4000,output_tokens=200)])
        rev = svc.revise_plan(p["plan_id"],changes={"T1":{"estimated_task_tokens":900}})
        self.assertEqual(rev["budget"]["estimated_total_tokens"],900)
        self.assertEqual(svc.load_plan(p["plan_id"])["task_inputs"][0]["input_tokens"],4000)
