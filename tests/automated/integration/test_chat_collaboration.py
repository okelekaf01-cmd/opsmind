import asyncio
import json
import threading
from uuid import uuid4

import pytest

from src.agent_harness.model_planner import ModelPlanResponse
from src.runtime.query_runtime import CancelQuery, Principal, QueryOutcome, QueryRequest, QueryRuntime
from src.runtime.session_authorizer import DatabaseSessionAuthorizer
from src.runtime.collaboration_executor import CollaborationQueryExecutor
from src.runtime.workspace_executor import WorkspaceQueryExecutor
from src.services.analyst_contracts import WorkspaceConflict, WorkspaceNotFound
from tests.automated.integration.test_analyst_workspace import analyst, DRAFT, Ordinary


@pytest.fixture
def collab(analyst):
    work,_,project,user,*_=analyst
    session=work.projects.create_session(project,user_id=user,title="协作")["session_id"]
    runtime=QueryRuntime(authorize=DatabaseSessionAuthorizer(work.database),executor=CollaborationQueryExecutor(
        WorkspaceQueryExecutor(Ordinary(),work),work.collaboration),timeout_seconds=20)
    prompts=[]
    def model(plan):
        def call(request):
            prompts.append(request.prompt)
            value=plan(request) if callable(plan) else plan
            return ModelPlanResponse(content=value if isinstance(value,str) else json.dumps(value))
        work.model_factory=lambda _:call
    return work,runtime,project,user,session,model,prompts


def query_plan(**changes):
    return {"message":"先按渠道汇总，口径待审阅。","actions":[{"kind":"query","ref":"q","definition":DRAFT,
        "parameters":{"minimum":0},"run":True,**changes}]}


def request(c, text="分析渠道", key=None, **context):
    work,_,project,user,session,*_=c
    revision=work.store.conversation(project,user,session)["revision"]
    return QueryRequest(session,text,Principal(user),collaboration={"request_key":key or uuid4().hex,"expected_revision":revision,**context})


async def execute(c, req=None):
    run=await c[1].start(req or request(c))
    result=await run.result()
    return result


def test_sql_only_shared_edit_review_and_idempotent_reopen(collab,monkeypatch):
    c=collab;work,runtime,project,user,session,model,prompts=c
    model(query_plan())
    monkeypatch.setattr(work,"render_snapshot",lambda *args:pytest.fail("SQL-only rendered a chart"))
    async def journey():
        req=request(c,key="first")
        result=await execute(c,req)
        assert result.outcome==QueryOutcome.SUCCEEDED,result.legacy_payload
        card=result.response_blocks[1]
        snapshot=work.result(project,user,card["result_id"],rows=True)
        assert [float(r["revenue"]) for r in snapshot["rows"]]==[5,30]
        state=work.collaboration.conversation(project,user,session)
        draft=state["drafts"][0]
        edited=work.collaboration.save_draft(project,user,session,{"kind":"query","definition":{**DRAFT,"sql":DRAFT["sql"].replace('SUM(amount)','COUNT(*)')},
            "parameters":{"minimum":0},"base":draft["base"],"expected_revision":1},draft["id"])
        with pytest.raises(WorkspaceConflict):
            work.collaboration.save_draft(project,user,session,{"kind":"query","definition":DRAFT,"parameters":{"minimum":0},"base":draft["base"],"expected_revision":1},draft["id"])
        model({"message":"已读取人工修改的 COUNT(*)。","actions":[]})
        continued=await execute(c,request(c,text="继续"))
        assert continued.outcome==QueryOutcome.SUCCEEDED
        assert 'COUNT(*)' in prompts[-1] and '"author":"analyst"' in prompts[-1]
        reviewed=await execute(c,request(c,text="确认口径并运行",review={"draft_id":draft["id"],"revision":2,"action":"run","confirm_semantics":True}))
        assert reviewed.outcome==QueryOutcome.SUCCEEDED,reviewed.legacy_payload
        assert work.asset("query",project,user,card["id"])["revision"]==2
        assert work.result(project,user,reviewed.response_blocks[1]["result_id"])["semantic_status"]=="confirmed"
        replay=await execute(c,req)
        assert replay.outcome==QueryOutcome.SUCCEEDED
        assert replay.response_blocks[1]["result_id"]==card["result_id"]
        assert work.result(project,user,card["result_id"],rows=True)==snapshot
        assert len(work.database.get_messages(session))==6
        assert len(work.store.conversation(project,user,session)["turns"])==3
    asyncio.run(journey())


def test_chart_reuses_result_dashboard_draft_review_and_old_heads(collab,monkeypatch):
    c=collab;work,_,project,user,session,model,_=c
    async def journey():
        model(query_plan())
        first=await execute(c)
        result_id=first.response_blocks[1]["result_id"]
        model({"message":"比较各渠道。","actions":[{"kind":"chart","ref":"chart","definition":{
            "name":"渠道图","result_id":result_id,"spec":{"kind":"bar","x":"channel","y":"revenue"}}}]})
        original=work.execute_query
        monkeypatch.setattr(work,"execute_query",lambda *a,**kw:pytest.fail("presentation re-queried source"))
        chart=await execute(c,request(c,text="画柱状图"))
        assert chart.outcome==QueryOutcome.SUCCEEDED,chart.legacy_payload
        card=chart.response_blocks[1]
        assert b"plotly" in work.rendered_artifact(project,user,card["operation_id"]).read_bytes().lower()
        model({"actions":[{"kind":"dashboard","ref":"d","definition":{"name":"渠道看板","columns":2,
            "parameters":[{"name":"min","label":"最小金额","kind":"number"}],"cards":[{"id":uuid4().hex,
                "chart_id":card["id"],"chart_revision":1,"parameter_mapping":{"minimum":"min"}}]}}]})
        dashboard=await execute(c,request(c,text="组合看板"))
        assert dashboard.outcome==QueryOutcome.SUCCEEDED,dashboard.legacy_payload
        assert work.overview(project,user)["dashboards"]==[]  # review required
        dc=dashboard.response_blocks[1]
        saved=await execute(c,request(c,text="保存看板",review={"draft_id":dc["draft_id"],"revision":1,"action":"apply"}))
        assert saved.outcome==QueryOutcome.SUCCEEDED,saved.legacy_payload
        assert len(work.overview(project,user)["dashboards"])==1
        monkeypatch.setattr(work,"execute_query",original)
    asyncio.run(journey())


def test_late_model_does_not_overwrite_manual_draft(collab):
    c=collab;work,_,project,user,session,model,_=c
    async def journey():
        model(query_plan(run=False))
        assert (await execute(c)).outcome==QueryOutcome.SUCCEEDED
        draft=work.store.conversation(project,user,session)["drafts"][0]
        entered,release=threading.Event(),threading.Event()
        def delayed(_):
            entered.set();release.wait(5)
            return query_plan()
        model(delayed)
        run=await c[1].start(request(c))
        while not entered.is_set():
            await asyncio.sleep(.01)
        edited=work.collaboration.save_draft(project,user,session,{"kind":"query","definition":{**DRAFT,"name":"人工标题"},"parameters":{"minimum":0},"base":draft["base"],"expected_revision":1},draft["id"])
        release.set()
        result=await run.result()
        assert result.outcome==QueryOutcome.FAILED
        assert work.store.draft(project,user,draft["id"])["definition"]["name"]=="人工标题"
        assert len(work.overview(project,user)["queries"])==1
    asyncio.run(journey())


def test_delivery_failure_recovers_without_query_replay(collab,monkeypatch):
    c=collab;work,_,project,user,session,model,_=c
    model(query_plan())
    original=work.database.deliver_collaboration
    monkeypatch.setattr(work.database,"deliver_collaboration",lambda *a: (_ for _ in ()).throw(OSError("disk")))
    async def journey():
        req=request(c)
        first=await execute(c,req)
        assert first.outcome==QueryOutcome.SUCCEEDED
        assert work.database.get_messages(session)==[]
        monkeypatch.setattr(work.database,"deliver_collaboration",original)
        monkeypatch.setattr(work,"execute_query",lambda *a,**kw:pytest.fail("replayed SQL"))
        state=work.collaboration.conversation(project,user,session)
        assert state["turns"][0]["delivery"]=="delivered"
        assert (await execute(c,req)).outcome==QueryOutcome.SUCCEEDED
        assert len(work.database.get_messages(session))==2
    asyncio.run(journey())


@pytest.mark.parametrize("plan,expected",[('broken JSON',QueryOutcome.FAILED),({'actions':[{'kind':'query','ref':'q','definition':{'sql':'DELETE FROM orders'}}]},QueryOutcome.FAILED),
    ({'clarification':'收入是否扣退款？','actions':[]},QueryOutcome.WAITING_INPUT),({'message':'只解释','actions':[]},QueryOutcome.SUCCEEDED)])
def test_invalid_or_clarifying_plan_has_no_assets(collab,plan,expected):
    collab[5](plan)
    result=asyncio.run(execute(collab))
    assert result.outcome==expected
    assert not collab[0].overview(collab[2],collab[3])["queries"]


def test_cancel_and_shared_sql_budget_never_publish(collab):
    c=collab;work,_,project,user,session,model,_=c
    entered,release=threading.Event(),threading.Event()
    def delayed(_):
        entered.set();release.wait(5)
        return query_plan()
    model(delayed)
    async def journey():
        run=await c[1].start(request(c))
        while not entered.is_set():
            await asyncio.sleep(.01)
        await c[1].cancel(CancelQuery(Principal(user),session))
        release.set()
        assert (await run.result()).outcome==QueryOutcome.CANCELLED
        await asyncio.sleep(.05)
        assert not work.overview(project,user)["queries"]
        actions=[{**query_plan()["actions"][0],"ref":f"q{i}"} for i in range(4)]
        model({"actions":actions})
        result=await execute(c)
        assert result.outcome==QueryOutcome.FAILED
        assert not work.overview(project,user)["queries"]
    asyncio.run(journey())


def test_v2_additive_migration_backup_restart_and_publication_failure(collab,monkeypatch):
    from src.services.analyst_store import AnalystStore
    c=collab;work,_,project,user,session,model,_=c
    model(query_plan())
    first=asyncio.run(execute(c))
    assert first.outcome==QueryOutcome.SUCCEEDED
    original_result=work.result(project,user,first.response_blocks[1]["result_id"],rows=True)
    with work.store.connect() as db:
        db.execute("PRAGMA user_version=2")
    migrated=AnalystStore(work.store.path)
    backups=list(work.store.path.parent.glob("workspace.v2-*.backup"))
    assert backups
    with migrated.connect() as db:
        assert db.execute("PRAGMA user_version").fetchone()[0]==3
    assert work.result(project,user,original_result["id"],rows=True)==original_result
    original=migrated.finish_turn
    work.store=work.collaboration.store=migrated
    def fail(*args,**kwargs):
        if len(args)>6 and args[6] is not None:
            raise OSError("disk full")
        return original(*args,**kwargs)
    monkeypatch.setattr(migrated,"finish_turn",fail)
    result=asyncio.run(execute(c))
    assert result.outcome==QueryOutcome.FAILED and not result.response_blocks
    assert len(work.overview(project,user)["queries"])==1
    req=request(c)
    migrated.reserve_turn(project,user,session,work.collaboration.body(req),req.collaboration["request_key"],"interrupted-run")
    restarted=AnalystStore(work.store.path)
    assert restarted.conversation(project,user,session)["turns"][0]["status"]=="interrupted"


def test_no_model_cross_session_focus_and_reject(collab):
    c=collab;work,_,project,user,session,model,_=c
    async def journey():
        work.model_factory=None
        assert (await execute(c)).outcome==QueryOutcome.FAILED
        model(query_plan(run=False))
        first=await execute(c)
        card=first.response_blocks[1]
        other=work.projects.create_session(project,user_id=user,title="Other")["session_id"]
        req=QueryRequest(other,"继续",Principal(user),collaboration={"request_key":"cross-session","expected_revision":0,
            "focus":{"kind":"draft","id":card["draft_id"],"revision":1}})
        with pytest.raises(WorkspaceNotFound):
            await c[1].start(req)
        rejected=await execute(c,request(c,text="拒绝",review={"draft_id":card["draft_id"],"revision":1,"action":"reject"}))
        assert rejected.outcome==QueryOutcome.SUCCEEDED
        assert work.store.draft(project,user,card["draft_id"])["status"]=="rejected"
        with pytest.raises(WorkspaceConflict):
            await c[1].start(request(c,review={"draft_id":card["draft_id"],"revision":1,"action":"apply"}))
    asyncio.run(journey())


def test_workspace_head_edit_and_timeout_keep_old_results(collab):
    c=collab;work,_,project,user,session,model,_=c
    async def journey():
        model(query_plan())
        first=await execute(c)
        card=first.response_blocks[1]
        entered,release=threading.Event(),threading.Event()
        def delayed(_):
            entered.set();release.wait(5)
            return query_plan()
        model(delayed)
        run=await c[1].start(request(c))
        while not entered.is_set():
            await asyncio.sleep(.01)
        work.save_query(project,user,{**DRAFT,"name":"专业工作台保存的新版本"},card["id"],1)
        release.set()
        result=await run.result()
        assert result.outcome==QueryOutcome.FAILED
        assert work.asset("query",project,user,card["id"])["revision"]==2
        assert work.result(project,user,card["result_id"])["query_revision"]==1
        # Timeouts are authoritative even when a non-cooperative model returns later.
        entered.clear();release.clear()
        c[1]._timeout_seconds=.03
        run=await c[1].start(request(c))
        result=await run.result()
        assert result.outcome==QueryOutcome.TIMED_OUT
        release.set()
        await asyncio.sleep(.15)
        assert len(work.overview(project,user)["queries"])==1
    asyncio.run(journey())


def test_chart_refuses_result_that_predates_manual_parameters(collab):
    c=collab;work,_,project,user,session,model,_=c
    async def journey():
        model(query_plan())
        first=await execute(c)
        card=first.response_blocks[1]
        draft=work.store.draft(project,user,card["draft_id"])
        edited=work.collaboration.save_draft(project,user,session,{"kind":"query","definition":draft["definition"],
            "parameters":{"minimum":20},"base":draft["base"],"expected_revision":1},draft["id"])
        model({"actions":[{"kind":"chart","ref":"c","definition":{"name":"Stale result","result_id":card["result_id"],"spec":{"kind":"bar","x":"channel","y":"revenue"}}}]})
        result=await execute(c,request(c,text="画图",focus={"kind":"draft","id":draft["id"],"revision":2}))
        assert result.outcome==QueryOutcome.FAILED
        assert not work.overview(project,user)["charts"]
        assert work.store.draft(project,user,draft["id"])["parameters"]=={"minimum":20}
    asyncio.run(journey())
