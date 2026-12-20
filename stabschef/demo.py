"""Reproducible, offline walkthrough using a temporary workspace and a mock host."""
from __future__ import annotations

import csv
import json
import os
import shutil
import tempfile
from pathlib import Path
from unittest.mock import patch

from .mcp_server import McpServer

SOL = "GPT-6.2 Sol"
ASTRA = "GPT-6.3 Astra"


def example_tasks():
    return [
        dict(id="T0",title="核对源文件",execution="local",operation="count_lines",path="orders.csv",
             acceptance="表头加两笔订单，共三行"),
        dict(id="T1",title="定位末行丢失原因",execution="dispatch",tier="anschauung",
             input_tokens=1600,output_tokens=400,overhead_tokens=400,depends_on=["T0"],
             acceptance="指出丢失的订单编号"),
        dict(id="T2",title="修复 CSV 导出",execution="dispatch",tier="technik",
             input_tokens=4400,output_tokens=1400,overhead_tokens=600,depends_on=["T1"],
             acceptance="保留无换行符的最后一笔订单"),
        dict(id="T3",title="回归检查",execution="dispatch",tier="tat",slot="flagship",
             input_tokens=2600,output_tokens=600,overhead_tokens=400,depends_on=["T2"],
             acceptance="有无末尾换行均导出两笔"),
        dict(id="T4",title="汇总交付",execution="main",input_tokens=600,output_tokens=200,
             depends_on=["T3"],acceptance="核对结果与用量缺口")]


def walkthrough(destination):
    root = Path(destination).resolve()
    root.mkdir(exist_ok=False,parents=True)
    with tempfile.TemporaryDirectory() as folder:
        ws = Path(folder)
        data = "id,item\n101,tea\n102,coffee"
        (ws/"orders.csv").write_text(data,encoding="utf-8")
        catalog = ws/"catalog.json"
        catalog.write_text(json.dumps([{"id":SOL,"variants":["low","medium","high"]},
                                       {"id":ASTRA,"variants":["low","high","max"]}]),encoding="utf-8")
        env = dict(CODEX_HOME=str(ws), STABSCHEF_CATALOG_FILE=str(catalog),
                   STABSCHEF_APPROVAL="host",HOME=str(ws),USERPROFILE=str(ws))
        with patch.dict(os.environ,env):
            server = McpServer(workspace=str(ws),host="codex")
            def call(name, **args):
                return server.call_tool(name,args)[1]
            def capture(plan,name):
                shutil.copyfile(plan["preview_path"],root/name)

            task = dict(goal="修复 CSV 导出漏掉最后一笔订单 · 离线模拟",tasks=example_tasks(),
                        context_paths=["orders.csv"],options=dict(main_model=ASTRA, planning_tokens=400))
            (root/"plan-input.json").write_text(json.dumps(task,ensure_ascii=False,indent=2),encoding="utf-8")
            p = call("plan_task",**task)
            capture(p,"01-before.html")
            revised = call("revise_plan",plan_id=p["plan_id"],changes={"T3":{"slot":"economy"}})
            capture(revised,"02-revised.html")
            a = call("approve_plan",plan_id=revised["plan_id"],accept_recommendations=True)
            if a["status"] != "approved":
                raise ValueError("演示配置不一致")
            capture(a,"03-approved.html")
            pid = a["plan_id"]
            run = call("execute_plan",plan_id=pid)
            trace = []
            for tid, model, total in (("T1",SOL,2150),("T2",ASTRA,6100),("T3",SOL,None),("T4",ASTRA,750)):
                order, = run["ready_orders"]
                if order["task_id"] != tid:
                    raise ValueError("派单顺序异常")
                trace.append({"step":tid,"tool":order["tool"],"model":order["model"],"simulated_tokens":total})
                records = list(csv.DictReader(data.splitlines()))
                summary = {"T1":"复现样例中缺失订单 102", "T2":"模拟修复后读出 101 和 102",
                           "T3":"两种结尾均通过，宿主用量未采集", "T4":"核对完成，两笔订单均已导出"}[tid]
                if not all(list(csv.DictReader((data+ending).splitlines())) == records for ending in ("","\n")):
                    raise ValueError("CSV 样例异常")
                if order["output"]:
                    Path(order["output_abs"]).write_text("离线模拟 · "+summary,encoding="utf-8")
                args = {"tokens":{"total":total}} if total is not None else {}
                run = call("record_task_result",plan_id=pid,task_id=tid,status="succeeded",
                           summary=summary,actual_model=model,**args)
            shutil.copyfile(run["report_path"],root/"04-report.html")
            shutil.copytree(Path(run["report_path"]).parent/"outputs",root/"outputs")
            result = dict(simulated=True,initial=p["budget"],revised=revised["budget"],
                          trace=trace,accounting=run["accounting"],state=run["state"])
            (root/"demo.json").write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding="utf-8")
            return result
