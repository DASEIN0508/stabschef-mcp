import json, tempfile, time, unittest, sys, shutil, subprocess
from pathlib import Path
from stabschef.workflow import Workflow
from stabschef.forecast import calculate, estimate, record_snapshot, sample, predict, codex_windows, claude_windows
from stabschef.relay import fidelity, parse_result, command_for, task_timeout
from stabschef.audit import next_level
from stabschef.util import write_json

class FlowTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.workspace=Path(self.tmp.name).resolve()
        self.w=Workflow(self.workspace,"workbuddy")
    def tearDown(self):self.tmp.cleanup()
    def heavy(self,target="codex",acceptance=True,reviewer="host"):
        start=self.w.start("请计算平均速度",["请提供距离及时间"])
        self.assertIn("经济模式",start["questions"][-1])
        recap=self.w.recap(start["flow_id"],"heavy",["计算平均速度"],answers="已确认",target=target)
        self.assertIn("任务验收",recap["question"])
        zh="计算平均速度并给出结果"
        note="把目标明确为可交付的计算结果，不增加新要求"
        steps=[{"title":"计算","detail":"计算平均速度","optimized_zh":zh,"optimization_note":"合并重复标题并明确交付","semantic_check":"pass"}]
        zh_pair={"id":"R1","text":zh,"optimized_zh":zh,"optimization_note":note,"semantic_check":"pass"}
        en_pair={**zh_pair,"text":"Compute and report the average speed.","back_translation":"计算平均速度并报告结果"}
        pairs=[zh_pair]
        if target in ("codex","claude-code"):
            pairs=[en_pair]
            steps[0].update(dispatch_instruction="Compute the average speed and report the result.",back_translation="计算平均速度并报告结果")
        plan=self.w.plan(recap["flow_id"],recap["recap_digest"],True,acceptance,steps,pairs,reviewer=reviewer,difficulty="small",review_pairs=[en_pair] if reviewer in ("codex","claude-code") else None)
        return plan
    def configure(self,target,mode="success"):
        node=shutil.which("node")
        if not node:self.skipTest("node unavailable")
        js=self.workspace/(target+".mjs")
        counter=self.workspace/(target+"-counter.txt")
        if target=="dsh":
            events=[{"type":"session","sessionId":"session-fixture-123"},{"type":"status","phase":"step_end","usage":{"inputTokens":100,"outputTokens":10}},{"type":"final","sessionId":"session-fixture-123","reason":{"kind":"completed" if mode=="success" else "failed"},"text":"平均速度为72 km/h"}]
        elif target=="codex":
            events=[{"type":"thread.started","thread_id":"thread-fixture"},{"type":"item.completed","item":{"type":"agent_message","text":"Average speed is 72 km/h."}},{"type":"turn.completed" if mode=="success" or mode=="slow" else "turn.failed","usage":{"input_tokens":100,"output_tokens":10}}]
        else:
            events=[{"type":"result","subtype":"success","session_id":"fixture","result":"任务已核对","usage":{"input_tokens":100}}]
        capture=self.workspace/(target+"-stdin.txt")
        script="import fs from 'node:fs';let p="+json.dumps(str(counter))+";fs.appendFileSync(p,'called\\n');let s='';for await(const x of process.stdin)s+=x;fs.writeFileSync("+json.dumps(str(capture))+",s);"
        if target=="codex":
            rpc="import readline from 'node:readline';if(process.argv.includes('app-server')){for await(const line of readline.createInterface({input:process.stdin})){let q=JSON.parse(line);if(q.id)console.log(JSON.stringify({jsonrpc:'2.0',id:q.id,result:q.id===1?{}:{rateLimits:{primary:{usedPercent:15,resetsAt:Math.floor(Date.now()/1000)+3600,windowDurationMins:300}}}}));}process.exit(0);}"
            script=rpc+script
        if mode=="slow":
            script+="console.log("+json.dumps(json.dumps(events[0]))+"); await new Promise(r=>setTimeout(r,7000));"
        else:script+="console.log("+json.dumps("\n".join(json.dumps(x,ensure_ascii=False) for x in events))+");"
        js.write_text(script,encoding="utf-8")
        p=self.workspace/".stabschef"/"providers.json";d=json.loads(p.read_text()) if p.exists() else {}
        d[target]={"command":[node,str(js)],"timeout_s":5 if mode=="slow" else 10}
        write_json(p,d);return counter
    def wait(self,fid):
        for _ in range(100):
            st=self.w.status(fid)
            if st["state"] not in ("running","reviewing"):return st
            time.sleep(.1)
        self.fail("worker did not finish")
    def test_dsh_is_host_a_not_heavy_b(self):
        w=Workflow(self.workspace,"dsh")
        start=w.start("统计文件",[])
        with self.assertRaisesRegex(ValueError,"DSH 是 A 端"):
            w.recap(start["flow_id"],"heavy",["统计"],target="dsh")
        rec=w.recap(start["flow_id"],"economy",["计算"])
        p=w.plan(rec["flow_id"],rec["recap_digest"],True,False,[{"title":"计算","tier":"vernunft"}])
        self.assertEqual(p["mode"],"economy")
        self.assertEqual(len(p["tier_distribution"]),5)
        from stabschef.full_mcp import FullServer
        _,status=FullServer(str(self.workspace),"dsh").call_tool("stabschef_status",{})
        self.assertIn("dsh",status["a_hosts"])
        self.assertEqual(status["heavy_targets"],["codex","claude-code"])
    def test_economy_and_local_work(self):
        (self.workspace/"a.txt").write_text("one\ntwo\n")
        start=self.w.start("统计文件",[])
        rec=self.w.recap(start["flow_id"],"economy",["统计文件行数"],files=["a.txt"])
        self.assertNotIn("验收",rec["question"])
        p=self.w.plan(rec["flow_id"],rec["recap_digest"],True,False,[{"title":"统计行数","tier":"anschauung","operation":"count_lines","path":"a.txt"}])
        self.assertEqual(p["steps"][0]["estimate"]["high"],0)
        self.assertEqual(p["steps"][0]["tier"],"anschauung")
        self.assertEqual([r["name"] for r in p["tier_distribution"]],["Vernunft","Anschauung","Tat","Technik","Dasein"])
        self.assertEqual([r["task_count"] for r in p["tier_distribution"]],[0,1,0,0,0])
        from stabschef.full_mcp import FullServer
        srv=FullServer(str(self.workspace),"workbuddy")
        report,_=srv.call_tool("stabschef_status",{"fid":p["id"]})
        for name in ("Vernunft","Anschauung","Tat","Technik","Dasein"):self.assertIn(name,report)
        self.assertIn("未使用",report)
        with self.assertRaises(ValueError):self.w.execute(p["id"],p["plan_digest"])
        a=self.w.approve(p["id"],p["plan_digest"],True,accept_recommendations=True)
        self.assertEqual(a["state"],"approved")
        result=self.w.execute(p["id"],p["plan_digest"])
        self.assertEqual(result["state"],"executed")
    def test_background_codex_duplicate_and_acceptance(self):
        counter=self.configure("codex")
        p=self.heavy()
        self.assertEqual(p["relay_language"],"en")
        self.assertEqual(p["relay_preview"]["requirements"][0]["optimized_zh"],"计算平均速度并给出结果")
        self.assertIn("实际派单英文",Path(p["prompt_review_path"]).read_text())
        self.w.approve(p["id"],p["plan_digest"],True)
        self.w.execute(p["id"],p["plan_digest"])
        self.w.execute(p["id"],p["plan_digest"])
        s=self.wait(p["id"]);self.assertEqual(s["state"],"executed",s)
        self.assertEqual(s["result"]["session"],"thread-fixture")
        self.assertEqual(counter.read_text().splitlines(),["called"])
        req=self.w.accept(p["id"])
        self.assertIn("review_request",req)
        report=self.w.accept(p["id"],[{"id":"R1","status":"incomplete","evidence":"缺少输入距离证据"}])
        self.assertEqual(report["state"],"accepted_report")
        self.assertEqual(report["review_report"][0]["status"],"incomplete")
        self.assertEqual(counter.read_text().splitlines(),["called"])
    def test_codex_english(self):
        counter=self.configure("codex")
        p=self.heavy("codex",False)
        self.assertEqual(p["relay_language"],"en");self.assertIn("R-TRANS",[r["id"] for r in p["steps"]])
        from stabschef.full_mcp import FullServer
        srv=FullServer(str(self.workspace),"workbuddy")
        report,structured=srv.call_tool("stabschef_status",{"fid":p["id"]})
        for phrase in ("原始中文","优化后的中文","优化说明","实际派单英文","英文回译成中文","计算平均速度并给出结果","计算平均速度并报告结果","Compute and report the average speed."):
            self.assertIn(phrase,report);self.assertIn(phrase,Path(p["prompt_review_path"]).read_text())
        self.assertIn(p["prompt_review_path"],report)
        self.assertEqual(structured["relay_preview"]["requirements"][0]["source_zh"],"计算平均速度")
        self.w.approve(p["id"],p["plan_digest"],True);self.w.execute(p["id"],p["plan_digest"])
        s=self.wait(p["id"]);self.assertEqual(s["state"],"executed",s)
        self.assertEqual(s["result"]["session"],"thread-fixture")
        raw=(self.workspace/"codex-stdin.txt").read_bytes()
        from hashlib import sha256
        receipt=s["dispatch_receipt"]
        self.assertEqual(receipt["state"],"cli_completed")
        self.assertIsNotNone(s["quota_sample"]["before"])
        self.assertIsNotNone(s["quota_sample"]["after"])
        self.assertEqual(raw,Path(receipt["input_path"]).read_bytes())
        self.assertEqual(sha256(raw).hexdigest(),receipt["sha256"])
        self.assertIn(b"Compute and report the average speed.",raw)
        self.assertNotIn("计算平均速度并给出结果".encode(),raw)
        self.assertNotIn("计算平均速度并报告结果".encode(),raw)
        self.assertNotIn("计算平均速度".encode(),raw)
        self.assertEqual(p["relay_preview"]["requirements"][0]["text"],"Compute and report the average speed.")
        with self.assertRaises(ValueError):self.w.accept(p["id"])
    def test_timeout_progress_no_redispatch_and_diagnostic_acceptance(self):
        counter=self.configure("codex","slow")
        p=self.heavy("codex",True)
        self.w.approve(p["id"],p["plan_digest"],True)
        self.w.execute(p["id"],p["plan_digest"])
        s=self.wait(p["id"])
        self.assertEqual(s["state"],"unknown",s)
        self.assertEqual(s["error_code"],"timeout")
        self.assertEqual(s["diagnostics"]["session"],"thread-fixture")
        self.assertEqual(s["diagnostics"]["events"],1)
        self.assertEqual(self.w.execute(p["id"],p["plan_digest"])["state"],"unknown")
        self.assertEqual(self.w.accept(p["id"])["review_report"]["status"],"insufficient_evidence")
        self.assertEqual(counter.read_text().splitlines(),["called"])
        self.assertEqual([task_timeout({},d) for d in ("small","medium","large")],[21600,21600,21600])
        self.assertEqual(task_timeout({"timeout_s":43200},"large"),43200)
        self.assertEqual(task_timeout({"timeout_s":300},"large"),300)
    def test_prompt_review_rejects_missing_optimization_or_back_translation(self):
        from stabschef.relay import translate_contract
        req=[{"id":"R1","text":"禁止修改后端，5秒"}]
        pair={"id":"R1","optimized_zh":"禁止修改后端，限时5秒","optimization_note":"补充清晰的限时表达","text":"Do not change the backend; time limit 5 seconds.","back_translation":"禁止修改后端，时间限制5秒","semantic_check":"pass"}
        self.assertTrue(translate_contract(req,[pair],True)[0]["check"]["ok"])
        for field in ("optimized_zh","optimization_note","back_translation"):
            invalid=dict(pair);invalid.pop(field)
            with self.assertRaises(ValueError):translate_contract(req,[invalid],True)
        bad=dict(pair);bad["optimized_zh"]="允许修改后端，5秒"
        with self.assertRaises(ValueError):translate_contract(req,[bad],True)
        bad=dict(pair);bad["text"]="Please do this `禁止修改后端，5秒`"
        with self.assertRaises(ValueError):translate_contract(req,[bad],True)
    def test_prompt_review_file_edit_blocks_approval(self):
        self.configure("codex");p=self.heavy("codex",False)
        Path(p["prompt_review_path"]).write_text("修改，不是已生成版本")
        with self.assertRaisesRegex(ValueError,"提示词核验稿已变化"):
            self.w.approve(p["id"],p["plan_digest"],True)
        self.assertEqual(self.w.status(p["id"])["state"],"planned")
    def test_external_acceptance_report_only(self):
        a=self.configure("codex"); b=self.configure("claude-code")
        p=self.heavy("codex",True,"claude-code")
        self.w.approve(p["id"],p["plan_digest"],True);self.w.execute(p["id"],p["plan_digest"])
        self.assertEqual(self.wait(p["id"])["state"],"executed")
        self.w.accept(p["id"],confirmed=True)
        s=self.wait(p["id"]);self.assertEqual(s["state"],"accepted_report",s)
        self.assertEqual(a.read_text().splitlines(),["called"]);self.assertEqual(b.read_text().splitlines(),["called"])
    def test_failed_terminal_never_success(self):
        c=self.configure("codex","failed");p=self.heavy(acceptance=False)
        self.w.approve(p["id"],p["plan_digest"],True);self.w.execute(p["id"],p["plan_digest"])
        self.assertEqual(self.wait(p["id"])["state"],"failed")
        self.w.execute(p["id"],p["plan_digest"]);self.assertEqual(c.read_text().splitlines(),["called"])
    def test_cli_path_drift_blocks_dispatch(self):
        from unittest.mock import patch
        counter=self.configure("codex");p=self.heavy("codex",False)
        self.w.approve(p["id"],p["plan_digest"],True)
        with patch("stabschef.workflow.resolve_command",return_value=["/some/new/codex.exe"]):
            with self.assertRaisesRegex(ValueError,"CLI 解析路径变化"):
                self.w.execute(p["id"],p["plan_digest"])
        self.assertFalse(counter.exists())
    def test_workbuddy_status_reports_actual_tool_reachability(self):
        from stabschef.full_mcp import FullServer
        srv=FullServer(str(self.workspace),"workbuddy")
        _,result=srv.call_tool("stabschef_status",{})
        self.assertEqual(result["connector_check"]["local_mcp"],"status_tool_called")
        self.assertIn("cli_diagnostics",result)
    def test_revision_and_unapproved(self):
        self.configure("codex");p=self.heavy()
        with self.assertRaises(ValueError):self.w.approve(p["id"],"wrong",True)
        self.w.approve(p["id"],p["plan_digest"],True)
        path=self.workspace/".stabschef"/"providers.json"
        cfg=json.loads(path.read_text());cfg["codex"]["timeout_s"]=20;write_json(path,cfg)
        with self.assertRaises(ValueError):self.w.execute(p["id"],p["plan_digest"])
    def test_protected_fidelity(self):
        self.assertTrue(fidelity("禁止修改后端，5秒","Do not change backend, 5 seconds","禁止修改后端，5秒",True)["ok"])
        self.assertFalse(fidelity("禁止修改后端，5秒","Try not to change backend, 6 seconds","尽量不修改后端，6秒",True)["ok"])
    def test_english_cannot_hide_untranslated_instructions(self):
        src="计算平均速度"
        for bad in ("Do this: `计算平均速度`","Perform the following: ```计算平均速度```","Compute 计算平均速度"):
            self.assertFalse(fidelity(src,bad,src,True)["ok"],bad)
        self.assertTrue(fidelity("输出固定文本 `已完成`","Output the exact text `已完成`","输出固定文本 `已完成`",True)["ok"])
        self.assertFalse(fidelity(src,"Compute average speed.","Compute average speed.",True)["ok"])
    def test_calculation(self):
        self.assertEqual(calculate("(144+96)/(2.4+1.6)"),60)
        with self.assertRaises(ValueError):calculate("__import__('os').system('x')")
        with self.assertRaises(ValueError):calculate("10**100")
        self.assertGreater(estimate("test","medium",100000)["high"],estimate("test","medium",100)["high"])
    def test_quota_calibration(self):
        future=int(time.time())+600
        for i in range(3):
            a=record_snapshot(self.workspace,"codex","local",{"codex:10080":{"used":i*8,"reset_at":future,"minutes":10080}},"manual")
            b=record_snapshot(self.workspace,"codex","local",{"codex:10080":{"used":i*8+i+1,"reset_at":future,"minutes":10080}},"manual")
            self.assertTrue(sample(self.workspace,a["id"],b["id"],"model","high","small",True,str(i))["included"])
        pred=predict(self.workspace,"codex","local","model","high","small")
        self.assertEqual(pred["status"],"calibrated")
        self.assertIsNotNone(pred["windows"][0]["predicted_delta_pp"])
        self.assertEqual(predict(self.workspace,"codex","other","model","high","small")["status"],"collecting_samples")
        with self.assertRaises(ValueError):record_snapshot(self.workspace,"codex","abc@example.com",{},"manual")
    def test_quota_parsing(self):
        w={"usedPercent":25,"resetsAt":int(time.time())+1000,"windowDurationMins":300}
        self.assertEqual(codex_windows({"rateLimits":{"primary":w}})["codex:300"]["used"],25)
        self.assertEqual(claude_windows({"rate_limits":{"seven_day":{"used_percentage":42.2,"resets_at":int(time.time())+1000}}})["claude:10080"]["used"],42.2)
    def test_independent_audit_reserved(self):
        self.assertEqual(next_level("Sichtung",[],risk="high"),"Revision")
        self.assertEqual(next_level("Sichtung",[{"status":"insufficient_evidence"}]),"Prüfung")
        self.assertIsNone(next_level("Revision",[]))
if __name__=="__main__":unittest.main()
