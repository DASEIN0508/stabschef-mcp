"""Local, transparent estimates. Percentage history is never fabricated."""
from __future__ import annotations
import ast, math, operator, json, statistics, subprocess, shutil, os, time, threading, queue
from pathlib import Path
from .storage import checked_path, locked
from .util import read_json, write_json

# Estimates are heuristics, not tokenizer measurements or provider billing.
def approx_tokens(text: str) -> int:
    han = sum(1 for c in text if '\u3400' <= c <= '\u9fff')
    return max(1, math.ceil(han*1.3 + (len(text)-han)/3.6))

def estimate(text, difficulty, file_bytes=0, explicit_input=None, explicit_output=None):
    if difficulty not in {"small","medium","large"}: raise ValueError("difficulty 应为 small/medium/large")
    if type(file_bytes) is not int or not 0 <= file_bytes <= 10**10: raise ValueError("file_bytes 无效")
    base = approx_tokens(text)
    turns={"small":(1,3),"medium":(3,8),"large":(8,20)}[difficulty]
    if explicit_input is not None or explicit_output is not None:
        if not all(type(v) is int and 0 <= v <= 10**9 for v in (explicit_input,explicit_output)):
            raise ValueError("输入输出 Token 估值须成对提供")
        lo=math.ceil((explicit_input+explicit_output)*.7); hi=math.ceil((explicit_input+explicit_output)*1.6)
        return {"low":max(1,lo),"high":max(1,hi),"basis":"宿主提供的工作量估计 × 宽区间；非计费实测"}
    # Capped relevant context, not entire repo: include configuration, tools, context re-reads.
    selected=min(file_bytes/3.5, 60000)
    lo=math.ceil((base+500+selected*.15)*turns[0]+300*turns[0])
    hi=math.ceil((base+2500+selected*.65)*turns[1]+1500*turns[1])
    return {"low":lo,"high":max(lo+1,hi),"basis":"输入文本、相关文件大小、难度及预计轮数的启发式估计"}

OPS={ast.Add:operator.add,ast.Sub:operator.sub,ast.Mult:operator.mul,ast.Div:operator.truediv,
     ast.FloorDiv:operator.floordiv,ast.Mod:operator.mod,ast.Pow:operator.pow}
def calculate(expression):
    if not isinstance(expression,str) or len(expression)>400: raise ValueError("算式最多 400 字符")
    tree=ast.parse(expression,mode="eval")
    if len(list(ast.walk(tree)))>100: raise ValueError("算式太复杂")
    def visit(n):
        if isinstance(n,ast.Constant) and type(n.value) in (int,float): v=n.value
        elif isinstance(n,ast.UnaryOp) and isinstance(n.op,(ast.UAdd,ast.USub)): v=visit(n.operand)*(1 if isinstance(n.op,ast.UAdd) else -1)
        elif isinstance(n,ast.BinOp) and type(n.op) in OPS:
            a,b=visit(n.left),visit(n.right)
            if isinstance(n.op,ast.Pow) and abs(b)>12: raise ValueError("指数绝对值最多 12")
            v=OPS[type(n.op)](a,b)
        else: raise ValueError("仅允许数字、括号和算术运算")
        if not math.isfinite(v) or abs(v)>10**30: raise ValueError("结果超出安全范围")
        return v
    return visit(tree.body)

def quota_path(workspace):
    return checked_path(workspace,workspace/".stabschef"/"quota_stats.json")

def valid_window(w):
    if not isinstance(w,dict): raise ValueError("无效额度窗口")
    used=w.get("used"); reset=w.get("reset_at"); mins=w.get("minutes")
    if type(used) not in (int,float) or not math.isfinite(used) or not 0<=used<=100 or type(reset) is not int or type(mins) is not int or mins<=0:
        raise ValueError("额度须含 0–100 已用比例、窗口分钟、重置时间")
    return {"used":used,"reset_at":reset,"minutes":mins}

def codex_windows(result):
    buckets=result.get("rateLimitsByLimitId") or {"codex":result.get("rateLimits") or {}}
    out={}
    for bucket, b in buckets.items():
        if not isinstance(b,dict): continue
        for key in ("primary","secondary"):
            w=b.get(key)
            if isinstance(w,dict):
                try:
                    v=valid_window({"used":w.get("usedPercent"),"reset_at":w.get("resetsAt"),"minutes":w.get("windowDurationMins")})
                    out[f"{bucket}:{v['minutes']}"]=v
                except ValueError: pass
    return out

def claude_windows(status_json):
    out={}
    rl=status_json.get("rate_limits") or {}
    for key, mins in (("five_hour",300),("seven_day",10080)):
        w=rl.get(key)
        if isinstance(w,dict):
            try: out[f"claude:{mins}"]=valid_window({"used":w.get("used_percentage"),"reset_at":w.get("resets_at"),"minutes":mins})
            except ValueError: pass
    return out

def read_codex(command="codex",timeout=8):
    """Only public app-server RPC; no authentication token access."""
    from .relay import provider_env
    argv=[command] if isinstance(command,str) else list(command)
    p=subprocess.Popen(argv+["app-server","--listen","stdio://"],stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,text=True,encoding="utf-8",errors="replace",shell=False,env=provider_env("codex"))
    q=queue.Queue()
    def reader():
        for line in p.stdout:
            try: q.put(json.loads(line))
            except ValueError: pass
    threading.Thread(target=reader,daemon=True).start()
    def send(obj):
        p.stdin.write(json.dumps(obj)+"\n");p.stdin.flush()
    def get(i):
        until=time.monotonic()+timeout
        while time.monotonic()<until:
            try: event=q.get(timeout=max(.01,until-time.monotonic()))
            except queue.Empty: break
            if event.get("id")==i:
                if "error" in event: raise RuntimeError("Codex 额度接口未返回数据")
                return event["result"]
        raise TimeoutError("Codex 额度接口超时；未启动模型任务")
    try:
        send({"jsonrpc":"2.0","id":1,"method":"initialize","params":{"clientInfo":{"name":"stabschef","version":"0.3.0"}}});get(1)
        send({"jsonrpc":"2.0","method":"initialized","params":{}})
        send({"jsonrpc":"2.0","id":2,"method":"account/rateLimits/read"})
        return codex_windows(get(2))
    finally:
        if p.poll() is None: p.terminate()
        try:p.wait(timeout=2)
        except subprocess.TimeoutExpired:p.kill();p.wait()

def record_snapshot(workspace, provider, label, windows, source):
    if provider not in ("codex","claude-code"): raise ValueError("仅 Codex 或 Claude Code 订阅额度")
    if not isinstance(label,str) or not label or len(label)>64 or "@" in label: raise ValueError("使用不含邮箱的本地账号标签")
    now=int(time.time())
    cleaned={str(k):valid_window(v) for k,v in windows.items()}
    cleaned={k:v for k,v in cleaned.items() if v["reset_at"]>now}
    if not cleaned: raise ValueError("没有当前有效额度窗口")
    with locked(workspace):
        p=quota_path(workspace); data=read_json(p,{"snapshots":[],"samples":[]})
        item={"id":os.urandom(8).hex(),"provider":provider,"label":label,"source":source,"at":now,"windows":cleaned}
        data["snapshots"]=(data["snapshots"]+[item])[-1000:]
        write_json(p,data)
    return item

def latest(workspace,provider,label):
    d=read_json(quota_path(workspace),{"snapshots":[]})
    for s in reversed(d.get("snapshots",[])):
        if s["provider"]==provider and s["label"]==label:
            windows={k:v for k,v in s["windows"].items() if v["reset_at"]>time.time()}
            return {**s,"windows":windows,"stale":time.time()-s["at"]>300} if windows else None
    return None

def sample(workspace,before,after,model,effort,difficulty,isolated,run_id):
    """Explicitly marked isolated samples only; no reset-crossing attribution."""
    if isolated is not True: return {"included":False,"reason":"账号同期有其他活动或无法确认；不用于校准"}
    if difficulty not in ("small","medium","large"):raise ValueError("任务难度错误")
    with locked(workspace):
        p=quota_path(workspace); d=read_json(p,{"snapshots":[],"samples":[]})
        ss={s["id"]:s for s in d["snapshots"]}
        a,b=ss.get(before),ss.get(after)
        if not a or not b or a["provider"]!=b["provider"] or a["label"]!=b["label"] or b["at"]<a["at"] or before==after: raise ValueError("额度快照不匹配")
        if any(s["run_id"]==run_id for s in d["samples"]):return {"included":False,"reason":"已记录该任务"}
        deltas={}
        for k,w in a["windows"].items():
            v=b["windows"].get(k)
            if v and v["reset_at"]==w["reset_at"] and b["at"]<v["reset_at"] and v["used"]>=w["used"]:
                delta=round(v["used"]-w["used"],4)
                deltas[k]={"delta":delta,"rounding":1 if a["provider"]=="codex" else .1}
        if not deltas:return {"included":False,"reason":"窗口缺失、重置或读数逆转"}
        d["samples"]=(d["samples"]+[{"run_id":run_id,"provider":a["provider"],"label":a["label"],"model":model,"effort":effort,"difficulty":difficulty,"deltas":deltas}])[-2000:]
        write_json(p,d);return {"included":True,"deltas":deltas}

def predict(workspace,provider,label,model,effort,difficulty):
    d=read_json(quota_path(workspace),{"samples":[]})
    current=latest(workspace,provider,label)
    good=[s for s in d["samples"] if (s["provider"],s["label"],s["model"],s["effort"],s["difficulty"])==(provider,label,model,effort,difficulty)]
    keys=set(k for s in good for k in s["deltas"])
    if current: keys.update(current["windows"])
    out=[]
    for k in sorted(keys):
        values=[s["deltas"][k]["delta"] for s in good if k in s["deltas"]]
        n=len(values); w=(current or {}).get("windows",{}).get(k); rem=round(100-w["used"],2) if w else None
        row={"window":k,"remaining_observed":rem,"as_of":(current or {}).get("at"),"stale":(current or {}).get("stale",True),"samples":n,"predicted_delta_pp":None}
        if n>=3:
            rounding=max(s["deltas"][k]["rounding"] for s in good if k in s["deltas"])
            # Empirical wide interval; not a confidence guarantee. Pad for rounding and variance.
            lo=max(0,min(values)-rounding); hi=min(100,max(values)*1.25+rounding)
            row["predicted_delta_pp"]=[round(lo,2),round(hi,2)]
            if rem is not None and not row["stale"]:row["projected_remaining"]=[round(max(0,rem-hi),2),round(max(0,rem-lo),2)]
        out.append(row)
    return {"status":"calibrated" if any(r["predicted_delta_pp"] is not None for r in out) else "collecting_samples","windows":out,"note":"百分点为同一账号、模型、难度的历史区间；样本不足不编造百分比。Token 与订阅额度无固定换算。"}
