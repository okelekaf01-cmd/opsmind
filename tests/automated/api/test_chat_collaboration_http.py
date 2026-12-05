from types import SimpleNamespace

from fastapi import FastAPI
from fastapi.testclient import TestClient

from src.api.dependencies import get_current_user
from src.api.deps import get_opsmind_core, get_query_runtime
from src.api.routers import chat, sessions, workspace
from tests.automated.integration.test_chat_collaboration import collab, analyst, query_plan


def test_sse_cards_history_cas_and_reference_authorization(collab):
    work,runtime,project,user,session,model,_=collab
    model(query_plan())
    app=FastAPI()
    for router in (chat.router,sessions.router,workspace.router):
        app.include_router(router,prefix="/api")
    app.dependency_overrides[get_current_user]=lambda:{"id":user}
    app.dependency_overrides[get_query_runtime]=lambda:runtime
    app.dependency_overrides[workspace.workspace]=lambda:work
    app.dependency_overrides[get_opsmind_core]=lambda:SimpleNamespace(context_manager=SimpleNamespace(db=work.database,get_messages=work.database.get_messages))
    base=f"/api/data-projects/{project}/workspace/conversations/{session}"
    with TestClient(app) as client:
        assert client.get(base).json()["revision"]==0
        body={"session_id":session,"query":"比较渠道收入","collaboration":{"request_key":"http-first","expected_revision":0}}
        stream=client.post("/api/chat/stream",json=body)
        assert stream.status_code==200,stream.text
        assert "event: response_blocks" in stream.text and '"workspace_ref"' in stream.text
        assert "event: done" in stream.text and "event: error" not in stream.text
        state=client.get(base).json()
        assert state["revision"]==1 and len(state["drafts"])==1
        history=client.get(f"/api/sessions/{session}/messages").json()["messages"]
        assert history[-1]["response_blocks"][1]["type"]=="workspace_ref"
        assert "source.db" not in stream.text and "file_path" not in stream.text
        assert client.post("/api/chat/stream",json=body).status_code==200  # terminal replay
        wrong={**body,"query":"不同内容"}
        assert client.post("/api/chat/stream",json=wrong).status_code==409
        stale={**body,"collaboration":{"request_key":"stale","expected_revision":0}}
        assert client.post("/api/chat/stream",json=stale).status_code==409
        draft=state["drafts"][0]
        edit={"kind":"query","definition":draft["definition"],"parameters":draft["parameters"],"base":draft["base"],"expected_revision":1}
        assert client.put(base+f"/drafts/{draft['id']}",json=edit).status_code==200
        assert client.put(base+f"/drafts/{draft['id']}",json=edit).status_code==409
        other=work.projects.create_project(user_id=user,name="Other")["project_id"]
        assert client.get(base.replace(project,other)).status_code==404
        cross={**body,"collaboration":{"request_key":"cross","expected_revision":1,"focus":{"kind":"query","id":"a"*32,"revision":1}}}
        assert client.post("/api/chat/stream",json=cross).status_code==404
        app.dependency_overrides[get_current_user]=lambda:{"id":"another-user"}
        assert client.get(base).status_code==404
        assert client.post("/api/chat/stream",json=body).status_code==404
