"""Offline black-box tests for Stabschef v0.1.0, snapshot 081c496.

Run from a checkout (with PyYAML) or an environment with the wheel installed:
    python -m unittest discover -s tests -p test_stabschef_stdio.py -v
    python test_stabschef_stdio.py -v
Optionally set STABSCHEF_TEST_BIN to an installed stabschef-mcp executable.
The MCP server, files and protocol are real. Native task calls are simulated.
No host login, model, external Agent CLI, or network access is required.
"""
from __future__ import annotations

import json
import os
from pathlib import Path
import queue
import subprocess
import sys
import tempfile
import threading
import unittest

VERSION = "2025-06-18"
TOOLS = {"stabschef_status", "plan_task", "revise_plan", "approve_plan",
         "execute_plan", "record_task_result"}
FIXTURE = "alpha\nbeta\n"
CATALOG = [
    {"id": "demo/flash", "variants": ["low", "high"], "price_in": 1, "price_out": 2},
    {"id": "demo/pro", "variants": ["low", "high"], "price_in": 3, "price_out": 6},
]


def read_json(path: Path):
    return json.loads(path.read_text(encoding="utf-8-sig"))


def create_tasks():
    return [
        {"id": "T1", "title": "读取 input.txt 并数行", "tier": "anschauung",
         "execution": "dispatch", "acceptance": "仅回复非空行数，不写文件"},
        {"id": "T2", "title": "独立核对 input.txt 并写入行数", "tier": "tat",
         "execution": "dispatch", "depends_on": ["T1"], "output": "outputs/T2.md",
         "acceptance": "输出格式为 lines=N，末尾换行"},
    ]


class StabschefStdio(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(prefix="stabschef-stdio-")
        self.addCleanup(temp.cleanup)
        base = Path(temp.name).resolve()
        self.workspace = base / "中文 workspace"
        self.state = self.workspace / ".stabschef"
        self.state.mkdir(parents=True)
        self.home = base / "home"
        self.home.mkdir()
        (self.workspace / "input.txt").write_text(FIXTURE, encoding="utf-8")
        catalog = self.state / "catalog.json"
        catalog.write_text(json.dumps(CATALOG), encoding="utf-8")
        (self.state / "mcp_servers.yaml").write_text(
            "- docs-search\n- stabschef\n", encoding="utf-8")
        # Keep the host scan separate from any developer configuration.
        env = os.environ.copy()
        env.update(HOME=str(self.home), USERPROFILE=str(self.home),
                   CODEX_HOME=str(self.home / ".codex"),
                   MINIMAX_DATA_DIR=str(self.home / ".minimax"),
                   XDG_CONFIG_HOME=str(self.home / ".config"),
                   STABSCHEF_CATALOG_FILE=str(catalog),
                   STABSCHEF_WORKSPACE=str(self.workspace),
                   STABSCHEF_HOST="minimax-code", PYTHONUTF8="1")
        binary = os.environ.get("STABSCHEF_TEST_BIN")
        argv = [binary] if binary else [sys.executable, "-m", "stabschef.mcp_server"]
        self.err = (base / "stderr.log").open("w+b")
        self.addCleanup(self.err.close)
        self.p = subprocess.Popen(argv, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                  stderr=self.err, text=True, encoding="utf-8", env=env)
        self.lines = queue.Queue()
        self.reader = threading.Thread(target=self._pump, daemon=True)
        self.reader.start()
        self.addCleanup(self._close)
        self.seq = 0
        init = self.rpc("initialize", {"protocolVersion": VERSION, "capabilities": {},
                                      "clientInfo": {"name": "local-test", "version": "1"}})
        self.assertEqual(init["protocolVersion"], VERSION)
        self.assertIn("tools", init["capabilities"])
        self.assertEqual(init["serverInfo"]["name"], "stabschef-mcp")
        self._send({"jsonrpc": "2.0", "method": "notifications/initialized"})
        listing = self.rpc("tools/list", {})["tools"]
        self.assertEqual(len(listing), 6)
        self.assertEqual({t["name"] for t in listing}, TOOLS)
        status = self.call("stabschef_status")
        self.assertEqual(Path(status["workspace"]).resolve(), self.workspace)
        self.assertEqual(status["host"], "minimax-code")
        self.assertEqual(status["pending_mcp"], ["docs-search"])
        self.assertTrue(status["limitations"])

    def _pump(self):
        try:
            for line in self.p.stdout:
                self.lines.put(line)
        finally:
            self.lines.put(None)

    def _close(self):
        try:
            self.p.stdin.close()
            try:
                self.p.wait(timeout=5)
            except subprocess.TimeoutExpired:
                self.p.kill()
                self.p.wait(timeout=5)
                self.fail("Server did not exit on EOF")
            self.reader.join(timeout=3)
            self.assertEqual(self.p.returncode, 0)
            self.assertIsNone(self.lines.get(timeout=3), "Unexpected stdout after final response")
        finally:
            self.p.stdout.close()

    def _send(self, obj):
        self.p.stdin.write(json.dumps(obj, ensure_ascii=False) + "\n")
        self.p.stdin.flush()

    def rpc(self, method, params):
        self.seq += 1
        self._send({"jsonrpc": "2.0", "id": self.seq, "method": method, "params": params})
        try:
            raw = self.lines.get(timeout=10)
        except queue.Empty:
            self.fail(f"Timeout waiting for {method}")
        self.assertIsNotNone(raw, f"Unexpected EOF during {method}")
        msg = json.loads(raw)
        self.assertEqual(msg["jsonrpc"], "2.0")
        self.assertEqual(msg["id"], self.seq, "Unsolicited response or mismatched request ID")
        self.assertNotIn("error", msg)
        return msg["result"]

    def call(self, name, *, reject=False, **args):
        result = self.rpc("tools/call", {"name": name, "arguments": args})
        self.assertIs(result.get("isError", False), reject, result.get("content"))
        self.assertTrue(result["content"][0]["text"].strip())
        if not reject:
            self.assertIsInstance(result["structuredContent"], dict)
            return result["structuredContent"]
        return result["content"][0]["text"]

    def plan(self, tasks=None):
        p = self.call("plan_task", goal="文件行数核对", context_paths=["input.txt"],
                      tasks=tasks if tasks is not None else create_tasks(), budget_tokens=1)
        self.assertEqual(p["status"], "pending")
        self.assertTrue(p["budget"]["over_budget"])  # advisory
        return p["plan_id"]

    def approve(self, pid):
        a = self.call("approve_plan", plan_id=pid, accept_recommendations=True)
        self.assertEqual(a["status"], "approved")
        return a["plan_id"]  # approval may change the plan id

    def disk_plan(self, pid):
        return read_json(self.state / "plans" / f"{pid}.json")

    def ready(self, run, ids):
        self.assertEqual([x["task_id"] for x in run["ready_orders"]], ids)

    def verify_files(self, final, pid, plan_status, run_state, expected):
        self.assertEqual((final["plan_status"], final["state"]), (plan_status, run_state))
        self.ready(final, [])
        plan = self.disk_plan(pid)
        self.assertEqual((plan["status"], plan["run_id"]), (plan_status, final["run_id"]))
        root = self.state / "runs" / final["run_id"]
        ledger = read_json(root / "ledger.json")
        self.assertEqual((ledger["plan_id"], ledger["state"]), (pid, run_state))
        self.assertTrue(ledger["finished_at"])
        self.assertEqual({t["id"]: t["status"] for t in ledger["tasks"]}, expected)
        self.assertTrue(all(t["tokens"] is None and t["cost"] is None for t in ledger["tasks"]))
        html = (root / "report.html").read_text(encoding="utf-8")
        for value in [pid, final["run_id"], "未采集", *expected.keys(), *expected.values()]:
            self.assertIn(value, html)
        self.assertEqual((self.workspace / "input.txt").read_text(encoding="utf-8"), FIXTURE)
        return ledger

    def test_two_tasks_with_revision_and_approval(self):
        old = self.plan()
        self.call("execute_plan", plan_id=old, reject=True)
        self.assertFalse(list((self.state / "runs").iterdir()))
        revised = self.call("revise_plan", plan_id=old, goal="复核非空行数")
        self.assertEqual(revised["status"], "pending")
        self.assertNotEqual(revised["plan_id"], old)
        self.assertEqual(self.disk_plan(old)["status"], "superseded")
        self.call("approve_plan", plan_id=old, accept_recommendations=True, reject=True)
        pid = self.approve(revised["plan_id"])
        run = self.call("execute_plan", plan_id=pid)
        self.ready(run, ["T1"])
        self.assertEqual(run["state"], "running")
        root = self.state / "runs" / run["run_id"]
        self.assertTrue((root / "prompts" / "T1.md").is_file())
        self.call("record_task_result", plan_id=pid, task_id="T2",
                  status="succeeded", reject=True)
        order = run["ready_orders"][0]
        self.assertEqual(order["tool"], "task")
        params = order["params"]
        self.assertEqual((params["agent_name"], params["model"], params["effort"]),
                         ("explore", "demo/flash", "high"))
        self.assertIs(params["run_in_background"], False)
        self.assertIn("input.txt", params["prompt"])
        self.assertNotIn("把最终结果写进这个文件", params["prompt"])
        # Deterministic host double. The child reads only the known fixture.
        content = (self.workspace / "input.txt").read_text(encoding="utf-8")
        count = sum(bool(line.strip()) for line in content.splitlines())
        self.assertEqual(count, 2)
        step = self.call("record_task_result", plan_id=pid, task_id="T1",
                         status="succeeded", summary=str(count))
        self.ready(step, ["T2"])
        self.assertFalse((root / "outputs" / "T1.md").exists())
        self.assertEqual(step["run_id"], run["run_id"])
        self.assertEqual(step["ready_orders"][0]["tool"], "task")
        order2 = step["ready_orders"][0]
        self.assertEqual(order2["params"]["agent_name"], "worker")
        dest = root / "outputs" / "T2.md"
        self.assertEqual(Path(order2["output_abs"]).resolve(), dest.resolve())
        self.assertIn(str(dest), order2["params"]["prompt"])
        self.assertIn('"summary": "2"', order2["params"]["prompt"])
        self.assertEqual(order2["params"]["prompt"],(root/"prompts/T2.md").read_text(encoding="utf-8"))
        # Simulate the worker and verify its artifact before reporting success.
        again = (self.workspace / "input.txt").read_text(encoding="utf-8")
        n = len([line for line in again.splitlines() if line.strip()])
        dest.parent.mkdir(exist_ok=True)
        dest.write_text(f"lines={n}\n", encoding="utf-8")
        self.assertEqual(dest.read_text(encoding="utf-8"), "lines=2\n")
        final = self.call("record_task_result", plan_id=pid, task_id="T2",
                          status="succeeded", summary="已读回核对", output="outputs/T2.md")
        log = self.verify_files(final, pid, "executed", "succeeded",
                                {"T1": "succeeded", "T2": "succeeded"})
        self.assertEqual(log["tasks"][0]["summary"], "2")
        self.assertEqual(log["tasks"][1]["output"], "outputs/T2.md")
        self.call("execute_plan", plan_id=pid, reject=True)
        self.assertEqual(len(list((self.state / "runs").iterdir())), 1)

    def test_failure_blocks_transitive_dependents(self):
        tasks = create_tasks() + [{"id": "T3", "title": "归档", "depends_on": ["T2"],
                                   "execution": "dispatch", "tier": "tat"}]
        pid = self.approve(self.plan(tasks))
        self.ready(self.call("execute_plan", plan_id=pid), ["T1"])
        final = self.call("record_task_result", plan_id=pid, task_id="T1",
                          status="failed", error="模拟读取失败")
        self.verify_files(final, pid, "partial", "partial",
                          {"T1": "failed", "T2": "blocked", "T3": "blocked"})
        self.assertFalse((self.state / "runs" / final["run_id"] / "outputs" / "T2.md").exists())

    def test_inventory_changed_after_approval(self):
        pid = self.approve(self.plan())
        with (self.state / "mcp_servers.yaml").open("a", encoding="utf-8") as fh:
            fh.write("- new-tool\n")
        self.call("execute_plan", plan_id=pid, reject=True)
        self.assertFalse(list((self.state / "runs").iterdir()))

    def test_revise_approved_plan_requires_new_approval(self):
        pid = self.approve(self.plan())
        updated = self.call("revise_plan", plan_id=pid, goal="新目标")
        self.assertEqual(self.disk_plan(pid)["status"], "superseded")
        self.call("execute_plan", plan_id=pid, reject=True)
        self.call("execute_plan", plan_id=updated["plan_id"], reject=True)
        self.assertFalse(list((self.state / "runs").iterdir()))


if __name__ == "__main__":
    unittest.main()
