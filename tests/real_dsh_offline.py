"""Real DSH as A-host integration against a loopback mock model, no real login/use."""
import http.server,json,os,shutil,subprocess,sys,tempfile,threading
from pathlib import Path
import yaml
DSH=Path(sys.argv[1]).resolve();NODE=shutil.which("node")
assert DSH.is_file() and NODE
ROOT=Path.cwd()
calls=[];tool_name="mcp__stabschef_full__stabschef_status"
class Handler(http.server.BaseHTTPRequestHandler):
    def log_message(self,*a):pass
    def do_POST(self):
        if self.path!="/anthropic/v1/messages":self.send_error(404);return
        d=json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        calls.append(d)
        available=any(t.get("name")==tool_name for t in (d.get("tools") or []))
        if len(calls)==1 and available:
            block={"type":"tool_use","id":"toolu_stabschef_fixture","name":tool_name,"input":{}}
            delta={"type":"input_json_delta","partial_json":"{}"};reason="tool_use"
        else:
            block={"type":"text","text":""};delta={"type":"text_delta","text":"DSH A 端离线验证完成"};reason="end_turn"
        events=[{"type":"message_start","message":{"id":"fixture","type":"message","role":"assistant","content":[],"model":d["model"],"stop_reason":None,"stop_sequence":None,"usage":{"input_tokens":100,"output_tokens":0}}},
                {"type":"content_block_start","index":0,"content_block":block},
                {"type":"content_block_delta","index":0,"delta":delta},
                {"type":"content_block_stop","index":0},
                {"type":"message_delta","delta":{"stop_reason":reason,"stop_sequence":None},"usage":{"output_tokens":12}},
                {"type":"message_stop"}]
        self.send_response(200);self.send_header("Content-Type","text/event-stream");self.end_headers()
        for e in events:self.wfile.write(("event: "+e["type"]+"\ndata: "+json.dumps(e,ensure_ascii=False)+"\n\n").encode())
        self.wfile.flush()
with tempfile.TemporaryDirectory(prefix="stabschef-dsh-a-") as tmp:
    root=Path(tmp);w=root/"workspace";w.mkdir()
    server=http.server.ThreadingHTTPServer(("127.0.0.1",0),Handler)
    threading.Thread(target=server.serve_forever,daemon=True).start()
    env={k:os.environ[k] for k in ("PATH","LANG","LC_ALL","SystemRoot","WINDIR","PATHEXT") if k in os.environ}
    env.update(HOME=str(root),USERPROFILE=str(root),XDG_CONFIG_HOME=str(root),XDG_DATA_HOME=str(root),DSH_HOME=str(root/".dsh"),
    TEMP=str(root),TMP=str(root),TMPDIR=str(root),LOCALAPPDATA=str(root),APPDATA=str(root),
    DEEPSEEK_API_KEY="synthetic-local-only",DEEPSEEK_BASE_URL=f"http://127.0.0.1:{server.server_port}/anthropic",NO_PROXY="127.0.0.1,localhost",
    PATH=str(Path(NODE).parent)+os.pathsep+env.get("PATH",""))
    patch=root/"host-a.yml"
    row={"serverName":"stabschef_full","transport":"stdio","command":sys.executable,"args":["-m","stabschef.full_mcp","--workspace",str(w),"--host","dsh"],
        "cwd":str(w),"env":{"PYTHONPATH":str(ROOT)},"startupTimeoutMs":30000,"failOnStartupError":True}
    patch.write_text(yaml.safe_dump([{"insert":[{"id":"mcp-stabschef-full","name":"@deepseek-ai/dsh-mcp-client","config":row}]}],allow_unicode=True,sort_keys=False))
    try:
        p=subprocess.run([NODE,str(DSH),"--profile","headless","--patch",str(ROOT/"stabschef/data/text-only.yml"),"--patch",str(patch),"--json","--permission-mode","read-only","--approval-policy","never","-"],
                         input="只调用 stabschef_full 的 stabschef_status 检查连接，不启动任何 B 端任务。",text=True,encoding="utf-8",capture_output=True,env=env,cwd=w,timeout=60)
        events=[json.loads(line) for line in p.stdout.splitlines() if line.strip()]
        assert p.returncode==0,(p.returncode,p.stderr[-3000:],events[-3:])
        assert len(calls)>=1,calls
        tools=[t["name"] for t in calls[0].get("tools",[]) if "name" in t]
        assert tool_name in tools,tools
        assert events[-1]["type"]=="final" and events[-1]["reason"]["kind"]=="completed",events[-3:]
        result_events=[e for e in events if e.get("type")=="tool_result"]
        assert len(calls)>=2 and result_events,(events[-5:],len(calls))
        # Actual result evidence in second model request, not the mock final text.
        payload=json.dumps(calls[1].get("messages"),ensure_ascii=False)
        assert "heavy_targets" in payload and "claude-code" in payload and "status_tool_called" in payload,payload[-3000:]
        print(json.dumps({"DSH_real_A_host":True,"model_mock":True,"discovered_tools":len(tools),"status_tool_called":True,"requests_to_loopback_only":len(calls),"heavy_targets":["codex","claude-code"]},ensure_ascii=False))
    finally:server.shutdown()
