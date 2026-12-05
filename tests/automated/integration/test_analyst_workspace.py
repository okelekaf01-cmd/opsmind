from __future__ import annotations

import asyncio
import json
import sqlite3
from pathlib import Path

import pytest
from cryptography.fernet import Fernet

from src.agent_harness.model_planner import ModelPlanResponse
from src.runtime.query_runtime import QueryRuntime
from src.runtime.session_authorizer import DatabaseSessionAuthorizer
from src.runtime.workspace_executor import WorkspaceQueryExecutor
from src.services.analyst_contracts import WorkspaceConflict, WorkspaceError, WorkspaceNotFound
from src.services.analyst_store import ACTIVE, AnalystStore
from src.services.analyst_workspace import AnalystWorkspace


DRAFT = {"name":"渠道收入","objective":"按渠道比较已支付收入", "sql":
    "SELECT channel, SUM(amount) AS revenue FROM orders WHERE amount >= :minimum GROUP BY channel ORDER BY channel",
    "parameters":[{"name":"minimum","label":"最小金额","kind":"number"}],"summary":"按渠道汇总订单金额"}


class Ordinary:
    def execute(self,request,context,emit):
        return {"status":"success","response":"ordinary"}


@pytest.fixture(params=["sqlite","duckdb"])
def analyst(request,tmp_path,temp_chat_db,monkeypatch):
    monkeypatch.setenv("DB_ENCRYPTION_KEY",Fernet.generate_key().decode())
    owner = temp_chat_db.create_user(email="workspace@local.test",password_hash="unused",display_name="Analyst")["id"]
    path = tmp_path / ("source.db" if request.param=="sqlite" else "source.duckdb")
    if request.param=="duckdb":
        import duckdb
        db=duckdb.connect(str(path))
    else:
        db=sqlite3.connect(path)
    db.execute("CREATE TABLE orders(id INTEGER, channel TEXT, amount DECIMAL(12,2))")
    db.execute("INSERT INTO orders VALUES (1,'web',10),(2,'web',20),(3,'ads',5)")
    if request.param=="sqlite":
        db.commit()
    db.close()
    calls=[]
    def model_factory(request):
        def model(prompt):
            calls.append(prompt)
            return ModelPlanResponse(content=json.dumps({"definition":DRAFT}),input_tokens=20,output_tokens=15)
        return model
    service=AnalystWorkspace(temp_chat_db,AnalystStore(tmp_path/"workspace.db"),tmp_path/"assets",model_factory=model_factory)
    project=service.projects.create_project(user_id=owner,name="Synthetic")["project_id"]
    service.projects.bind_database(project,user_id=owner,config={"dialect":request.param,"file":str(path)},table_count=1)
    runtime=QueryRuntime(authorize=DatabaseSessionAuthorizer(temp_chat_db),executor=WorkspaceQueryExecutor(Ordinary(),service),timeout_seconds=45)
    return service,runtime,project,owner,path,calls


async def complete(fixture,kind,body=None,target=None,revision=None,key=None):
    from uuid import uuid4
    service,runtime,project,owner,*_=fixture
    op=await service.start(runtime,project,owner,kind,body or {},key or uuid4().hex,target,revision)
    for _ in range(1000):
        current=service.operation(project,owner,op["id"])
        if current["status"] not in ACTIVE:
            # Durable publication happens before the Runtime terminal.
            await asyncio.sleep(.01)
            return current
        await asyncio.sleep(.01)
    raise AssertionError("operation did not complete")


def query(analyst,**changes):
    service,_,project,owner,*_=analyst
    return service.save_query(project,owner,{**DRAFT,**changes})


def test_query_proposal_edit_result_chart_and_reopen(analyst):
    service,runtime,project,owner,_,calls=analyst
    async def journey():
        proposal=await complete(analyst,"proposal",{"objective":"比较渠道收入"})
        assert proposal["status"]=="succeeded",proposal
        saved=service.apply_proposal(project,owner,proposal["output"]["proposal_id"],None)
        edited=service.save_query(project,owner,{**DRAFT,"name":"人工审阅的收入"},saved["id"],1,True)
        result=await complete(analyst,"query",{"parameters":{"minimum":0}},edited["id"],2)
        assert result["status"]=="succeeded",result
        snapshot=service.result(project,owner,result["output"]["result_id"],rows=True)
        assert snapshot["completeness"]=="complete"
        assert [float(row["revenue"]) for row in snapshot["rows"]]==[5,30]
        candidates=service.recommendations(project,owner,snapshot["id"])
        chart=service.save_chart(project,owner,{"name":"渠道","result_id":snapshot["id"],"spec":candidates[1]["spec"]})
        rendered=await complete(analyst,"chart",target=chart["id"],revision=1)
        assert rendered["status"]=="succeeded",rendered
        assert b"plotly" in service.rendered_artifact(project,owner,rendered["id"]).read_bytes().lower()
        changed=service.save_chart(project,owner,{"name":"改成折线","result_id":snapshot["id"],
            "spec":{**candidates[1]["spec"],"kind":"line"}},chart["id"],1)
        rerender=await complete(analyst,"chart",target=chart["id"],revision=changed["revision"])
        assert rerender["status"]=="succeeded",rerender
        assert len(calls)==1  # chart edits and recommendations do not call the model
        service.database.delete_session(result["session_id"],user_id=owner)
        reopened=AnalystWorkspace(service.database,AnalystStore(service.store.path),service.artifacts)
        assert reopened.asset("chart",project,owner,chart["id"])["revision"]==2
        assert reopened.result(project,owner,snapshot["id"],rows=True)["rows"]==snapshot["rows"]
    asyncio.run(journey())


@pytest.mark.parametrize("count,cap,complete_status",[(2,3,"complete"),(3,3,"complete"),(4,3,"capped")])
def test_snapshot_cap_boundaries(analyst,monkeypatch,count,cap,complete_status):
    service,_,project,owner,*_=analyst
    # Query output contains an explicit limit; sentinel must respect it.
    saved=query(analyst,sql=f"SELECT id, amount FROM orders UNION ALL SELECT 4, 40 LIMIT {count}",parameters=[])
    monkeypatch.setattr("src.services.analyst_workspace.RESULT_CAP",cap)
    result=asyncio.run(complete(analyst,"query",{"parameters":{}},saved["id"],1))
    assert result["status"]=="succeeded",result
    snapshot=service.result(project,owner,result["output"]["result_id"],rows=True)
    assert snapshot["completeness"]==complete_status
    if complete_status=="capped":
        with pytest.raises(WorkspaceError,match="截断"):
            service.recommendations(project,owner,snapshot["id"])


def test_parameter_binding_and_immutable_revisions(analyst):
    service,_,project,owner,*_=analyst
    saved=query(analyst)
    with pytest.raises(WorkspaceError,match="参数"):
        asyncio.run(complete(analyst,"query",{"parameters":{"minimum":"0 OR 1=1"}},saved["id"],1))
    edited=service.save_query(project,owner,{**DRAFT,"name":"新版"},saved["id"],1)
    with pytest.raises(WorkspaceConflict):
        service.save_query(project,owner,DRAFT,saved["id"],1)
    assert service.asset("query",project,owner,saved["id"],1)["definition"]["name"]==DRAFT["name"]
    assert edited["revision"]==2


def test_readonly_and_duplicate_columns_and_empty_result(analyst):
    service,_,project,owner,*_=analyst
    with pytest.raises(ValueError):
        query(analyst,sql="DELETE FROM orders",parameters=[])
    duplicate=query(analyst,sql="SELECT id AS x, amount AS x FROM orders",parameters=[])
    failed=asyncio.run(complete(analyst,"query",{},duplicate["id"],1))
    assert failed["status"]=="failed"
    empty=query(analyst,sql="SELECT channel, amount FROM orders WHERE 1=0",parameters=[])
    op=asyncio.run(complete(analyst,"query",{},empty["id"],1))
    result=service.result(project,owner,op["output"]["result_id"],rows=True)
    assert result["rows"]==[] and result["completeness"]=="complete"


def test_source_drift_and_cross_project_and_missing_file(analyst):
    service,_,project,owner,source,*_=analyst
    saved=query(analyst)
    op=asyncio.run(complete(analyst,"query",{"parameters":{"minimum":0}},saved["id"],1))
    assert op["status"]=="succeeded",op
    other=service.projects.create_project(user_id=owner,name="Other")["project_id"]
    with pytest.raises(WorkspaceNotFound):
        service.result(other,owner,op["output"]["result_id"])
    service.artifact_path(op["output"]["result_id"],"json").unlink()
    with pytest.raises(WorkspaceError,match="不可用"):
        service.result(project,owner,op["output"]["result_id"])


def test_idempotent_retry_and_model_not_configured(analyst):
    service,runtime,project,owner,*_=analyst
    saved=query(analyst)
    async def journey():
        first=await complete(analyst,"query",{"parameters":{"minimum":0}},saved["id"],1,"same-key")
        again=await service.start(runtime,project,owner,"query",{"parameters":{"minimum":0}},"same-key",saved["id"],1)
        assert again["id"]==first["id"]
        with pytest.raises(WorkspaceConflict):
            await service.start(runtime,project,owner,"query",{"parameters":{"minimum":1}},"same-key",saved["id"],1)
        service.model_factory=None
        failed=await complete(analyst,"proposal",{"objective":"test"})
        assert failed["status"]=="failed"
    asyncio.run(journey())


def test_late_proposal_and_schema_drift_are_not_silently_applied(analyst):
    service,_,project,owner,source,*_=analyst
    saved=query(analyst)
    async def journey():
        proposed=await complete(analyst,"proposal",{"objective":"修改渠道收入","query_id":saved["id"],"base_revision":1})
        assert proposed["status"]=="succeeded",proposed
        service.save_query(project,owner,{**DRAFT,"name":"用户新版本"},saved["id"],1)
        with pytest.raises(WorkspaceConflict):
            service.apply_proposal(project,owner,proposed["output"]["proposal_id"],1)
        assert service.asset("query",project,owner,saved["id"])["definition"]["name"]=="用户新版本"
    asyncio.run(journey())
    if source.suffix==".duckdb":
        import duckdb
        db=duckdb.connect(str(source))
    else:
        db=sqlite3.connect(source)
    db.execute("ALTER TABLE orders ADD COLUMN added INTEGER")
    if source.suffix!=".duckdb":
        db.commit()
    db.close()
    failed=asyncio.run(complete(analyst,"query",{"parameters":{"minimum":0}},saved["id"],1))
    assert failed["status"]=="failed" and "结构" in failed["error"]


def test_publication_failure_keeps_previous_result(analyst,monkeypatch):
    service,_,project,owner,*_=analyst
    saved=query(analyst)
    old=asyncio.run(complete(analyst,"query",{"parameters":{"minimum":0}},saved["id"],1))
    original=service.store.finish
    def unavailable(project_id,ident,runtime_id,status,output=None,error=None):
        if status=="succeeded":
            raise OSError("test publication failure")
        return original(project_id,ident,runtime_id,status,output,error)
    monkeypatch.setattr(service.store,"finish",unavailable)
    failed=asyncio.run(complete(analyst,"query",{"parameters":{"minimum":1}},saved["id"],1))
    assert failed["status"]=="failed" and not failed["output"]
    assert service.result(project,owner,old["output"]["result_id"])["row_count"]==2


def test_cancel_during_result_write_never_publishes_late_success(analyst,monkeypatch):
    import threading
    from src.runtime.query_runtime import CancelQuery,Principal
    service,runtime,project,owner,*_=analyst
    saved=query(analyst)
    entered,release=threading.Event(),threading.Event()
    original=service.write_artifact
    def paused(*args):
        entered.set()
        assert release.wait(3)
        return original(*args)
    monkeypatch.setattr(service,"write_artifact",paused)
    async def journey():
        op=await service.start(runtime,project,owner,"query",{"parameters":{"minimum":0}},"cancel-me",saved["id"],1)
        try:
            assert await asyncio.to_thread(entered.wait,3)
            current=service.operation(project,owner,op["id"])
            assert await runtime.cancel(CancelQuery(Principal(owner),current["session_id"],current["runtime_id"]))
        finally:
            release.set()
        for _ in range(300):
            current=service.operation(project,owner,op["id"])
            if current["status"] not in ACTIVE:
                break
            await asyncio.sleep(.01)
        assert current["status"]=="cancelled" and not current["output"]
    asyncio.run(journey())


def test_restart_interrupts_unknown_work_and_blocks_duplicate_active_query(analyst):
    service,_,project,owner,*_=analyst
    saved=query(analyst)
    record,_=service.store.reserve(project,owner,"query",saved["id"],1,{"parameters":{"minimum":0}},"first")
    with pytest.raises(WorkspaceConflict,match="已有运行"):
        service.store.reserve(project,owner,"query",saved["id"],1,{"parameters":{"minimum":0}},"second")
    reopened=AnalystStore(service.store.path)
    assert reopened.operation(project,record["id"])["status"]=="interrupted"


def test_chart_edits_never_execute_sql_and_invalid_grain_is_rejected(analyst,monkeypatch):
    service,_,project,owner,*_=analyst
    saved=query(analyst)
    op=asyncio.run(complete(analyst,"query",{"parameters":{"minimum":0}},saved["id"],1))
    ident=op["output"]["result_id"]
    def unexpected(*args,**kwargs):
        raise AssertionError("chart rendering must not read the data source")
    monkeypatch.setattr("src.services.db_engine.DBConnector.execute_snapshot",unexpected)
    candidates=service.recommendations(project,owner,ident)
    chart=service.save_chart(project,owner,{"name":"Saved result","result_id":ident,"spec":candidates[1]["spec"]})
    rendered=asyncio.run(complete(analyst,"chart",target=chart["id"],revision=1))
    assert rendered["status"]=="succeeded",rendered
    with pytest.raises(WorkspaceError,match="不兼容"):
        service.save_chart(project,owner,{"name":"Bad field","result_id":ident,"spec":{"kind":"bar","x":"missing","y":"revenue"}})


def test_workspace_and_existing_query_connector_can_share_a_source(analyst):
    from src.services.db_engine import DBConnector
    service,_,project,owner,*_=analyst
    legacy=DBConnector(service.source(project,owner))
    try:
        assert legacy.execute_sql("SELECT COUNT(*) AS count FROM orders").success
        saved=query(analyst)
        result=asyncio.run(complete(analyst,"query",{"parameters":{"minimum":0}},saved["id"],1))
        assert result["status"]=="succeeded",result
    finally:
        legacy.dispose()


def test_native_enum_binding_treats_sql_text_as_a_value(analyst):
    service,_,project,owner,*_=analyst
    suspicious = "web' OR 1=1 --"
    saved=query(analyst,sql="SELECT id FROM orders WHERE channel=:channel",parameters=[
        {"name":"channel","label":"渠道","kind":"enum","choices":["web",suspicious]}])
    empty=asyncio.run(complete(analyst,"query",{"parameters":{"channel":suspicious}},saved["id"],1))
    assert empty["status"]=="succeeded",empty
    assert service.result(project,owner,empty["output"]["result_id"])["row_count"]==0
    real=asyncio.run(complete(analyst,"query",{"parameters":{"channel":"web"}},saved["id"],1))
    assert service.result(project,owner,real["output"]["result_id"])["row_count"]==2


def test_nested_limit_preserves_output_and_source_rebind_requires_review(analyst,tmp_path,monkeypatch):
    import shutil
    service,_,project,owner,source,*_=analyst
    saved=query(analyst,sql="SELECT id FROM (SELECT id FROM orders ORDER BY id LIMIT 1) AS selected",parameters=[])
    monkeypatch.setattr("src.services.analyst_workspace.RESULT_CAP",1)
    result=asyncio.run(complete(analyst,"query",{},saved["id"],1))
    snapshot=service.result(project,owner,result["output"]["result_id"],rows=True)
    assert snapshot["rows"]==[{"id":1}] and snapshot["completeness"]=="complete"
    replacement=tmp_path/("replacement"+source.suffix)
    shutil.copy2(source,replacement)
    service.projects.bind_database(project,user_id=owner,config={
        "dialect":"duckdb" if source.suffix==".duckdb" else "sqlite","file":str(replacement)},table_count=1)
    failed=asyncio.run(complete(analyst,"query",{},saved["id"],1))
    assert failed["status"]=="failed" and "换源" in failed["error"]
    assert service.result(project,owner,snapshot["id"])["row_count"]==1


def test_snapshot_and_table_preserve_large_integer_and_decimal_precision(analyst):
    service,_,project,owner,source,*_=analyst
    sql="SELECT 9007199254740993 AS exact_integer"
    if source.suffix==".duckdb":
        sql+=", CAST('123456789012345678.123456' AS DECIMAL(24,6)) AS exact_decimal"
    saved=query(analyst,sql=sql,parameters=[])
    result=asyncio.run(complete(analyst,"query",{},saved["id"],1))
    assert result["status"]=="succeeded",result
    snapshot=service.result(project,owner,result["output"]["result_id"],rows=True)
    assert snapshot["rows"][0]["exact_integer"]=="9007199254740993"
    if source.suffix==".duckdb":
        assert snapshot["rows"][0]["exact_decimal"]=="123456789012345678.123456"
    chart=service.save_chart(project,owner,{"name":"精确表格","result_id":snapshot["id"],"spec":{"kind":"table"}})
    rendered=asyncio.run(complete(analyst,"chart",target=chart["id"],revision=1))
    content=service.rendered_artifact(project,owner,rendered["id"]).read_text(encoding="utf-8")
    assert "9007199254740993" in content
    if source.suffix==".duckdb":
        assert "123456789012345678.123456" in content


def test_simultaneous_connections_reserve_one_active_query(analyst):
    import threading
    from concurrent.futures import ThreadPoolExecutor
    service,_,project,owner,*_=analyst
    saved=query(analyst)
    barrier=threading.Barrier(2)
    def reserve(index):
        barrier.wait(timeout=5)
        try:
            return service.store.reserve(project,owner,"query",saved["id"],1,{},f"parallel-{index}")[0]["status"]
        except WorkspaceConflict:
            return "conflict"
    with ThreadPoolExecutor(max_workers=2) as workers:
        assert sorted(workers.map(reserve,range(2)))==["conflict","queued"]
