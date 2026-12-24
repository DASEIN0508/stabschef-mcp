"""A real economy workflow, using local arithmetic and file stats only."""
import tempfile,json
from pathlib import Path
from stabschef.workflow import Workflow
from stabschef.forecast import calculate
with tempfile.TemporaryDirectory(prefix="stabschef-demo-") as root:
    ws=Path(root);(ws/"orders.csv").write_text("id,price\n1,20\n2,39\n",encoding="utf-8")
    w=Workflow(ws,"workbuddy")
    def show(x):print(json.dumps(x,ensure_ascii=False,indent=2))
    start=w.start("统计订单文件行数",["是否包含表头？"]);show(start)
    rec=w.recap(start["flow_id"],"economy",["统计 orders.csv 行数，包含表头"],answers="包含表头，经济模式",files=["orders.csv"]);show(rec)
    plan=w.plan(rec["flow_id"],rec["recap_digest"],True,False,[{"title":"统计文件行数","operation":"count_lines","path":"orders.csv"}]);show(plan)
    show(w.approve(plan["id"],plan["plan_digest"],True,accept_recommendations=True))
    result=w.execute(plan["id"],plan["plan_digest"]);show(result)
    assert result["state"]=="executed"
    print("安全计算：(144+96)/(2.4+1.6) =",calculate("(144+96)/(2.4+1.6)"))
    print("PASS：本地实算、模式选择、复述、规划、批准、执行。没有调用任何供应商。")
