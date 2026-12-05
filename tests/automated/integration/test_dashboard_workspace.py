from __future__ import annotations

import asyncio
from uuid import uuid4

import pytest

from src.services.analyst_contracts import WorkspaceConflict, WorkspaceError, WorkspaceNotFound
from tests.automated.integration.test_analyst_workspace import analyst, complete, query, DRAFT


def compose(analyst):
    service,_,project,owner,*_=analyst
    saved=query(analyst)
    result=asyncio.run(complete(analyst,"query",{"parameters":{"minimum":0}},saved["id"],1))
    assert result["status"]=="succeeded",result
    charts=[service.save_chart(project,owner,{"name":name,"result_id":result["output"]["result_id"],"spec":{"kind":"table"}})
            for name in ("Overview","Detail")]
    body={"name":"渠道看板","columns":2,"parameters":[{"name":"threshold","label":"最低金额","kind":"number"}],
          "cards":[{"id":uuid4().hex,"chart_id":chart["id"],"chart_revision":1,"span":1,
                    "parameter_mapping":{"minimum":"threshold"}} for chart in charts]}
    dashboard=service.dashboards.save(project,owner,body)
    return saved,charts,body,dashboard


def test_batch_freezes_versions_deduplicates_queries_and_reopens(analyst,monkeypatch):
    from src.services.db_engine import DBConnector
    service,_,project,owner,_,model_calls=analyst
    saved,charts,body,dashboard=compose(analyst)
    # Changing either head must not change the references in this dashboard.
    service.save_query(project,owner,{**DRAFT,"sql":"SELECT channel AS renamed FROM orders","parameters":[]},saved["id"],1)
    service.save_chart(project,owner,{"name":"New chart head","result_id":charts[0]["definition"]["result_id"],"spec":{"kind":"table"}},charts[0]["id"],1)
    calls=[]
    original=DBConnector.execute_snapshot
    def counted(connector,*args,**kwargs):
        calls.append(args[0])
        return original(connector,*args,**kwargs)
    monkeypatch.setattr(DBConnector,"execute_snapshot",counted)
    result=asyncio.run(complete(analyst,"dashboard",{"parameters":{"threshold":15}},dashboard["id"],1))
    assert result["status"]=="succeeded",result
    assert len(calls)==1 and len(result["output"]["snapshots"])==1
    assert len(result["output"]["cards"])==2 and all(c["query_revision"]==1 for c in result["output"]["cards"])
    snapshot=service.result(project,owner,result["output"]["cards"][0]["result_id"],rows=True)
    assert snapshot["parameters"]=={"minimum":15} and snapshot["row_count"]==1
    assert model_calls==[]
    service.database.delete_session(result["session_id"],user_id=owner)
    assert service.dashboards.latest(project,owner,dashboard["id"])["id"]==result["id"]
    for card in result["output"]["cards"]:
        assert "table" in service.dashboards.rendered(project,owner,result["id"],card["id"]).read_text(encoding="utf-8")
    with pytest.raises(WorkspaceConflict):
        service.dashboards.save(project,owner,body,dashboard["id"],99)


def test_failed_second_card_never_replaces_complete_batch_or_publishes_partial_results(analyst,monkeypatch):
    service,_,project,owner,*_=analyst
    _,_,_,dashboard=compose(analyst)
    first=asyncio.run(complete(analyst,"dashboard",{"parameters":{"threshold":0}},dashboard["id"],1))
    assert first["status"]=="succeeded",first
    staged_ids=[]
    original=service.write_artifact
    html_count=0
    def failed_disk(ident,extension,data):
        nonlocal html_count
        if extension=="json":
            staged_ids.append(ident)
        if extension=="html":
            html_count+=1
            if html_count==2:
                raise OSError("private disk details")
        return original(ident,extension,data)
    monkeypatch.setattr(service,"write_artifact",failed_disk)
    failed=asyncio.run(complete(analyst,"dashboard",{"parameters":{"threshold":10}},dashboard["id"],1))
    assert failed["status"]=="failed" and "private" not in failed["error"]
    assert [c["status"] for c in failed["output"]["cards"]]==["unpublished","failed"]
    assert service.dashboards.latest(project,owner,dashboard["id"])["id"]==first["id"]
    for ident in staged_ids:
        with pytest.raises(WorkspaceNotFound):
            service.result(project,owner,ident)
    with pytest.raises(WorkspaceError):
        service.dashboards.rendered(project,owner,failed["id"],first["output"]["cards"][0]["id"])


def test_parameter_mappings_and_cross_project_references_are_checked(analyst):
    service,_,project,owner,*_=analyst
    _,charts,body,dashboard=compose(analyst)
    bad={**body,"cards":[{**body["cards"][0],"parameter_mapping":{}}]}
    with pytest.raises(WorkspaceError,match="映射"):
        service.dashboards.save(project,owner,bad)
    with pytest.raises(WorkspaceError,match="类型"):
        service.dashboards.save(project,owner,{**body,"parameters":[{"name":"threshold","label":"错误日期","kind":"date"}]})
    other=service.projects.create_project(user_id=owner,name="Other")["project_id"]
    with pytest.raises(WorkspaceNotFound):
        service.dashboards.save(other,owner,body)
    with pytest.raises(WorkspaceNotFound):
        service.dashboards.latest(other,owner,dashboard["id"])
    layout=service.dashboards.recommend_layout(project,owner,[{"chart_id":c["id"],"chart_revision":1} for c in charts])
    assert layout["columns"]==2 and [c["span"] for c in layout["cards"]]==[2,2]


def test_empty_batch_displays_empty_chart_without_inventing_zero(analyst):
    service,_,project,owner,*_=analyst
    _,charts,body,dashboard=compose(analyst)
    chart=service.save_chart(project,owner,{"name":"Empty bar","result_id":charts[0]["definition"]["result_id"],
        "spec":{"kind":"bar","x":"channel","y":"revenue"}})
    body["cards"][1]["chart_id"]=chart["id"]
    saved=service.dashboards.save(project,owner,body,dashboard["id"],1)
    result=asyncio.run(complete(analyst,"dashboard",{"parameters":{"threshold":999}},saved["id"],2))
    assert result["status"]=="succeeded",result
    card=result["output"]["cards"][1]
    assert service.result(project,owner,card["result_id"])["row_count"]==0
    assert "当前查询无数据" in service.dashboards.rendered(project,owner,result["id"],card["id"]).read_text(encoding="utf-8")


@pytest.mark.parametrize("cancel",[False,True])
def test_cancel_or_timeout_cannot_publish_late_dashboard_results(analyst,monkeypatch,cancel):
    import threading
    from src.runtime.query_runtime import CancelQuery, Principal, QueryRuntime
    from src.runtime.session_authorizer import DatabaseSessionAuthorizer
    from src.runtime.workspace_executor import WorkspaceQueryExecutor
    from tests.automated.integration.test_analyst_workspace import Ordinary
    service,_,project,owner,*_=analyst
    _,_,_,dashboard=compose(analyst)
    runtime=QueryRuntime(authorize=DatabaseSessionAuthorizer(service.database),executor=WorkspaceQueryExecutor(Ordinary(),service),timeout_seconds=.8)
    entered,release,finished=threading.Event(),threading.Event(),threading.Event()
    original=service.write_artifact
    def paused(*args):
        entered.set()
        assert release.wait(5)
        try:
            return original(*args)
        finally:
            finished.set()
    monkeypatch.setattr(service,"write_artifact",paused)
    async def journey():
        op=await service.start(runtime,project,owner,"dashboard",{"parameters":{"threshold":0}},"paused",dashboard["id"],1)
        try:
            assert await asyncio.to_thread(entered.wait,3)
            if cancel:
                assert await runtime.cancel(CancelQuery(Principal(owner),op["session_id"],op["runtime_id"]))
                release.set()
            for _ in range(400):
                current=service.operation(project,owner,op["id"])
                if current["status"] not in ("queued","running","finalizing"):
                    break
                await asyncio.sleep(.01)
            assert current["status"]==("cancelled" if cancel else "timed_out"),current
        finally:
            release.set()
        assert await asyncio.to_thread(finished.wait,3)
        await asyncio.sleep(.1)
        assert service.dashboards.latest(project,owner,dashboard["id"]) is None
        unpublished=service.operation(project,owner,op["id"])["output"] or {}
        assert "snapshots" not in unpublished
        assert all("artifact_id" not in card and "result_id" not in card for card in unpublished.get("cards",[]))
    asyncio.run(journey())


def test_v1_additive_migration_preserves_query_and_chart_assets(analyst):
    from src.services.analyst_store import AnalystStore
    service,_,project,owner,*_=analyst
    saved,charts,_,_=compose(analyst)
    # Reconstruct a synthetic v1 database; no source/business tables are touched.
    with service.store.connect() as db:
        for table in ("dashboard_result_snapshots","dashboard_revisions","dashboards"):
            db.execute(f"DROP TABLE {table}")
        db.execute("PRAGMA user_version=1")
    migrated=AnalystStore(service.store.path)
    assert migrated.asset("query",project,saved["id"])["revision"]==1
    assert migrated.asset("chart",project,charts[0]["id"])["definition"]==charts[0]["definition"]
    assert migrated.overview(project)["dashboards"]==[]
    assert list(service.store.path.parent.glob("workspace.v1-*.backup"))
    with migrated.connect() as db:
        assert db.execute("PRAGMA user_version").fetchone()[0]==3
