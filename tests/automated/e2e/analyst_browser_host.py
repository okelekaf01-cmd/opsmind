"""Disposable local browser host. Run manually; default fast never starts it."""
import json
import os
from pathlib import Path
import socket
import sqlite3
import sys
from uuid import uuid4


root = Path(__file__).resolve().parents[3]
directory = root / ".test-artifacts" / "analyst-browser" / ("run-" + uuid4().hex[:8])
directory.mkdir(parents=True)
os.chdir(directory)
sys.path.insert(0, str(root))
os.environ.update({"APP_ENV":"test","OPSMIND_TESTING":"1","OPSMIND_AGENT_MODE":"disabled",
    "PYTHON_DOTENV_DISABLED":"1","ADMIN_EMAIL":"analyst-browser@local.test","ADMIN_PASSWORD":"Synthetic-Only-12345",
    "SECRET_KEY":"synthetic-browser-secret-01234567890123456789","DEEPSEEK_API_KEY":"","EMBEDDING_API_KEY":"",
    "OPENAI_API_KEY":"","SANDBOX_ENABLED":"false","SANDBOX_MODE":"off","ANONYMIZED_TELEMETRY":"FALSE",
    "CHROMA_PERSIST_PATH":str(directory/"chroma"),"OPSMIND_GROUNDING_METRICS_DB":str(directory/"grounding.db")})
for name in ("HTTP_PROXY","HTTPS_PROXY","ALL_PROXY","http_proxy","https_proxy","all_proxy"):
    os.environ.pop(name,None)
real_connect = socket.socket.connect
def local_connect(instance,address):
    if isinstance(address,tuple) and address[0] not in ("127.0.0.1","::1","localhost"):
        raise RuntimeError("external network blocked in synthetic browser acceptance")
    return real_connect(instance,address)
socket.socket.connect = local_connect

import httpx
real_send = httpx.Client.send
def local_send(client,request,*args,**kwargs):
    if request.url.host not in ("127.0.0.1","::1","localhost"):
        raise RuntimeError("external HTTP blocked in synthetic browser acceptance")
    return real_send(client,request,*args,**kwargs)
httpx.Client.send = local_send

from cryptography.fernet import Fernet
os.environ["DB_ENCRYPTION_KEY"] = Fernet.generate_key().decode()
from src.services.system_docs_kb import SystemDocsKB
SystemDocsKB.ensure_indexed = lambda *_args, **_kwargs: None
from src.api.main import app
from src.main_workflow import get_core
from src.services.analyst_workspace import get_analyst_workspace
from src.agent_harness.model_planner import ModelPlanResponse
core = get_core()
core.set_charts_path(str(directory/"charts"))
service = get_analyst_workspace(core)
source = directory/"source.db"
with sqlite3.connect(source) as db:
    db.execute("CREATE TABLE orders(channel TEXT, amount INTEGER)")
    db.execute("INSERT INTO orders VALUES('官网',120),('官网',80),('社交',90),('社交',30),('渠道',60)")
user = core.context_manager.db.get_user_by_email("analyst-browser@local.test")
project = service.projects.create_project(user_id=user["id"],name="协作工作台验收")
service.projects.bind_database(project["project_id"],user_id=user["id"],config={"dialect":"sqlite","file":str(source)},table_count=1)
draft = {"name":"渠道收入","objective":"按渠道比较收入","summary":"订单金额按渠道汇总；不含退款分析","parameters":[],
    "assumptions":[],"sql":"SELECT channel, SUM(amount) AS revenue FROM orders GROUP BY channel ORDER BY channel"}
def model_factory(request):
    def respond(prompt):
        if request.collaboration is None:
            value={"definition":draft}
        else:
            context=json.loads(prompt.prompt.split('\n',1)[1])
            question=context["question"]
            focus=context.get("focus") or {}
            definition=focus.get("definition",{})
            if "看板" in question:
                charts=context["assets"]["charts"][:2]
                value={"message":"已准备组合与公共参数映射，请审阅保存。","actions":[{"kind":"dashboard","ref":"board","definition":{
                    "name":"渠道协作看板","columns":2,"parameters":[{"name":"minimum","label":"最低金额","kind":"number"}],
                    "cards":[{"id":uuid4().hex,"chart_id":c["id"],"chart_revision":c["revision"],"parameter_mapping":{"minimum":"minimum"},"span":1} for c in charts]}}]}
            elif any(word in question for word in ("图","颜色","标题")) and context["results"]:
                spec={"x":"channel","y":"revenue","color":"#3b82f6","decimals":2,**definition.get("spec",{}),"kind":"line" if "折线" in question else "bar"}
                value={"message":"复用当前结果绘图，不重新查库。","actions":[{"kind":"chart","ref":"chart","definition":{
                    "name":"渠道趋势" if "折线" in question else "渠道对比","result_id":definition.get("result_id") or context["results"][0]["id"],"spec":spec}}]}
            else:
                current=service.draft(definition).model_dump() if "sql" in definition else {**draft,
                    "parameters":[{"name":"minimum","label":"最低金额","kind":"number"}],
                    "sql":"SELECT channel, SUM(amount) AS revenue FROM orders WHERE amount >= :minimum GROUP BY channel ORDER BY channel"}
                value={"message":"按渠道汇总订单金额，业务口径待你审阅。","actions":[{"kind":"query","ref":"query","definition":current,"parameters":focus.get("parameters",{"minimum":0}),"run":True}]}
        return ModelPlanResponse(content=json.dumps(value),input_tokens=20,output_tokens=20)
    return respond
service.model_factory=model_factory
(directory.parent/"metadata.json").write_text(json.dumps({"project_id":project["project_id"]}),encoding="utf-8")
(directory.parent/f"metadata-{os.environ.get('OPSMIND_BROWSER_PORT','8000')}.json").write_text(json.dumps({"project_id":project["project_id"]}),encoding="utf-8")
if __name__ == "__main__":
    import uvicorn
    uvicorn.run(app,host="127.0.0.1",port=int(os.environ.get("OPSMIND_BROWSER_PORT","8000")),log_level="warning")
