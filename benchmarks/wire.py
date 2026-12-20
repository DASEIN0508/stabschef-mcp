import sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1] / "tests"))
from test_stabschef_stdio import StabschefStdio
import json
for count in (2,10,50):
    t=StabschefStdio()
    try:
        t.setUp()
        tasks=[dict(id=f'T{j}',title='读取输入',tier='anschauung',execution='dispatch',depends_on=[f'T{j-1}'] if j>1 else []) for j in range(1,count+1)]
        pid=t.approve(t.plan(tasks))
        sizes=[]
        def sample(name, **args):
            t.seq += 1
            t._send({"jsonrpc":"2.0","id":t.seq,"method":"tools/call","params":{"name":name,"arguments":args}})
            raw=t.lines.get(timeout=10)
            sizes.append(len(raw.encode("utf-8")))
            m=json.loads(raw)
            assert m["id"]==t.seq and not m["result"]["isError"]
            return m["result"]["structuredContent"]
        r=sample('execute_plan',plan_id=pid)
        print(count,'ready',len(r['ready_orders']),'orders',len(r.get('orders',[])),'initial',sizes[0])
        for j in range(1,count+1):
            t.ready(r,[f'T{j}'])
            r=sample('record_task_result',plan_id=pid,task_id=f'T{j}',status='succeeded',summary='OK')
        t.ready(r,[])
        print('responses',len(sizes),'total bytes',sum(sizes),'state',r['state'])
    finally:
        t.doCleanups()
