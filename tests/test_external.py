from __future__ import annotations

import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from external import claude_code, codex, dsh, opencode, runner
from external.base import CommandSpec
from stabschef.service import StabschefService

CATALOG = [
    {"id": "flash", "name": "Flash", "variants": ["low", "high", "max"], "price_in": 0.15, "price_out": 0.6},
    {"id": "pro", "name": "Pro", "variants": ["high", "max"], "price_in": 0.66, "price_out": 1.98},
]


class TestExternalAdapters(unittest.TestCase):
    def _kw(self, **over):
        kw = dict(
            tier_id="technik",
            resolved={"model": "flash", "effort": "max"},
            task={"id": "T1", "title": "do it", "detail": "x", "depends_on": []},
            workspace="C:/ws",
            prompt_file="p.md",
            output_file="o.md",
            run_id="run_1",
            prompt="hello",
            local={},
        )
        kw.update(over)
        return kw

    def test_codex_command(self):
        spec = codex.build_command(**self._kw())
        self.assertIsInstance(spec, CommandSpec)
        self.assertEqual(spec.argv[:3], ["codex", "exec", "--json"])
        self.assertIn("model_reasoning_effort=max", spec.argv)
        self.assertEqual(spec.stdin, "hello")
        self.assertEqual(spec.argv[-1], "-")
        self.assertEqual(codex.parse_session_id('{"type":"thread.started","thread_id":"thr_123"}\n'), "thr_123")

    def test_claude_command(self):
        spec = claude_code.build_command(**self._kw(tier_id="vernunft", resolved={"model": "haiku", "effort": "max"}))
        self.assertEqual(spec.argv[spec.argv.index("--tools") + 1], "")
        self.assertIn("--strict-mcp-config", spec.argv)
        self.assertEqual(claude_code.parse_session_id('{"session_id":"abc-123"}'), "abc-123")

    def test_dsh_command_and_overlay(self):
        with tempfile.TemporaryDirectory(prefix="ext-dsh-") as td:
            spec = dsh.build_command(**self._kw(tier_id="tat", run_dir=td, prompt_file=str(Path(td) / "prompts" / "T1.md")))
            self.assertEqual(spec.argv[:3], ["dsh", "--profile", "headless"])
            self.assertIn("--patch", spec.argv)
            patch = Path(spec.argv[spec.argv.index("--patch") + 1]).read_text(encoding="utf-8")
            self.assertIn("id: credentials", patch)
            self.assertIn("disabled: false", patch)
            self.assertIn('model: "flash"', patch)
            self.assertIn('reasoningEffort: "max"', patch)
            self.assertEqual(spec.argv[-1], "-")
            self.assertEqual(dsh.parse_session_id('{"type":"session","sessionId":"session-x"}'), "session-x")

    def test_opencode_command(self):
        spec = opencode.build_command(**self._kw(tier_id="tat", resolved={"model": "opencode-go/deepseek-v4.1-flash", "effort": "max"}))
        self.assertEqual(spec.argv[:2], ["opencode", "run"])
        self.assertIn("opencode-go/deepseek-v4.1-flash#max", spec.argv)
        self.assertEqual(opencode.parse_session_id('{"sessionID":"ses_abc"}'), "ses_abc")


class TestExternalRunnerDryRun(unittest.TestCase):
    def test_dry_run_creates_ledger(self):
        with tempfile.TemporaryDirectory(prefix="ext-run-") as td:
            root = Path(td)
            ws = root / "ws"
            ws.mkdir()
            (ws / ".stabschef").mkdir()
            cat = root / "catalog.json"
            cat.write_text(json.dumps(CATALOG), encoding="utf-8")
            (ws / ".stabschef" / "mcp_servers.yaml").write_text("- name: openmotion\n", encoding="utf-8")
            env = {"STABSCHEF_CATALOG_FILE": str(cat), "STABSCHEF_HOST": ""}
            with mock.patch.dict(os.environ, env, clear=False):
                svc = StabschefService(workspace=ws, host="codex")
                plan = svc.plan_task("改代码", tasks=[{"title": "修复 bug 并跑测试", "tier": "tat", "execution": "dispatch"}])
                ap = svc.approve_plan(plan["plan_id"], accept_recommendations=True)
                run = runner.run_plan(svc, ap["plan_id"], dry_run=True)
                self.assertEqual(run["mode"], "external_cli")
                self.assertEqual(run["state"], "dry_run")
                self.assertEqual(run["tasks"][0]["status"], "dry_run")
                self.assertTrue(Path(run["report_path"]).exists())
                self.assertTrue(Path(run["ledger_path"]).exists())
                self.assertEqual(svc.load_plan(ap["plan_id"])["status"], "approved")


if __name__ == "__main__":
    unittest.main()
