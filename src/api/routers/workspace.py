"""Authenticated adapters for project-owned query, result and chart assets."""
from contextlib import contextmanager
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import Response
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from src.api.dependencies import get_current_user
from src.api.deps import get_opsmind_core, get_query_runtime
from src.runtime.query_runtime import CancelQuery, Principal, QueryAuthorizationError, QueryConflictError
from src.services.analyst_contracts import ChartDraft, DashboardDraft, QueryDraft, WorkspaceConflict, WorkspaceError, WorkspaceNotFound
from src.services.analyst_workspace import get_analyst_workspace
from src.services.data_project import DataProjectError, DataProjectNotFound
from src.services.collaboration_contracts import DraftInput

router = APIRouter(prefix="/data-projects/{project_id}/workspace", tags=["analyst-workspace"])


def workspace(core=Depends(get_opsmind_core)):
    return get_analyst_workspace(core)


@contextmanager
def errors():
    try:
        yield
    except (WorkspaceNotFound,DataProjectNotFound,QueryAuthorizationError) as exc:
        raise HTTPException(404,"工作对象不存在") from exc
    except (WorkspaceConflict,QueryConflictError) as exc:
        raise HTTPException(409,str(exc)) from exc
    except ValidationError as exc:
        raise HTTPException(422,"内容不符合查询或图表合同") from exc
    except (WorkspaceError,DataProjectError) as exc:
        raise HTTPException(400,str(exc)) from exc


class Input(BaseModel):
    model_config = ConfigDict(extra="forbid")


class SaveQuery(Input):
    definition: QueryDraft
    expected_revision: int | None = Field(default=None, ge=1)
    confirm_semantics: bool = False


class StartQuery(Input):
    revision: int = Field(ge=1)
    parameters: dict[str, Any] = Field(default_factory=dict)
    request_key: str = Field(min_length=1,max_length=80)


class Proposal(Input):
    objective: str = Field(min_length=1,max_length=4000)
    query_id: str | None = Field(default=None,max_length=64)
    base_revision: int | None = Field(default=None,ge=1)
    request_key: str = Field(min_length=1,max_length=80)


class ApplyProposal(Input):
    expected_revision: int | None = Field(default=None,ge=1)


class SaveChart(Input):
    definition: ChartDraft
    expected_revision: int | None = Field(default=None,ge=1)


class RenderChart(Input):
    revision: int = Field(ge=1)
    request_key: str = Field(min_length=1,max_length=80)


class SaveDashboard(Input):
    definition: DashboardDraft
    expected_revision: int | None = Field(default=None,ge=1)


class ChartReference(Input):
    chart_id: str = Field(pattern=r"^[a-f0-9]{32}$")
    chart_revision: int = Field(ge=1)


class LayoutRequest(Input):
    charts: list[ChartReference] = Field(min_length=1,max_length=8)


@router.get("")
def overview(project_id: str, service=Depends(workspace), user=Depends(get_current_user)):
    with errors():
        return service.overview(project_id,user["id"])


@router.post("/queries",status_code=201)
def create_query(project_id: str, body: SaveQuery, service=Depends(workspace), user=Depends(get_current_user)):
    with errors():
        return service.save_query(project_id,user["id"],{**body.definition.model_dump(),"author":"analyst"},confirm=body.confirm_semantics)


@router.get("/queries/{ident}")
def get_query(project_id: str, ident: str, revision: int | None = Query(default=None,ge=1),
              service=Depends(workspace), user=Depends(get_current_user)):
    with errors():
        return service.asset("query",project_id,user["id"],ident,revision)


@router.put("/queries/{ident}")
def update_query(project_id: str, ident: str, body: SaveQuery, service=Depends(workspace), user=Depends(get_current_user)):
    with errors():
        return service.save_query(project_id,user["id"],{**body.definition.model_dump(),"author":"analyst"},ident,body.expected_revision,body.confirm_semantics)


@router.post("/queries/{ident}/executions",status_code=202)
async def execute_query(project_id: str, ident: str, body: StartQuery, runtime=Depends(get_query_runtime),
                        service=Depends(workspace), user=Depends(get_current_user)):
    with errors():
        return await service.start(runtime,project_id,user["id"],"query",{"parameters":body.parameters},
                                   body.request_key,ident,body.revision)


@router.get("/queries/{ident}/executions")
def query_history(project_id: str, ident: str, service=Depends(workspace), user=Depends(get_current_user)):
    with errors():
        service.asset("query",project_id,user["id"],ident)
        return [op for op in service.overview(project_id,user["id"])["operations"] if op["kind"]=="query" and op["target_id"]==ident]


@router.get("/conversations/{session_id}")
def conversation(project_id: str, session_id: str, service=Depends(workspace), user=Depends(get_current_user)):
    with errors():
        return service.collaboration.conversation(project_id,user["id"],session_id)


@router.post("/conversations/{session_id}/drafts",status_code=201)
def create_draft(project_id: str, session_id: str, body: DraftInput, service=Depends(workspace), user=Depends(get_current_user)):
    with errors():
        return service.collaboration.save_draft(project_id,user["id"],session_id,body)


@router.get("/conversations/{session_id}/turns/{ident}")
def collaboration_turn(project_id: str, session_id: str, ident: str, service=Depends(workspace), user=Depends(get_current_user)):
    with errors():
        service.collaboration.authorize(project_id,user["id"],session_id)
        return service.store.turn(project_id,user["id"],session_id,ident)


@router.put("/conversations/{session_id}/drafts/{ident}")
def edit_draft(project_id: str, session_id: str, ident: str, body: DraftInput, service=Depends(workspace), user=Depends(get_current_user)):
    with errors():
        return service.collaboration.save_draft(project_id,user["id"],session_id,body,ident)


@router.post("/query-proposals",status_code=202)
async def propose(project_id: str, body: Proposal, runtime=Depends(get_query_runtime),
                  service=Depends(workspace), user=Depends(get_current_user)):
    with errors():
        return await service.start(runtime,project_id,user["id"],"proposal",body.model_dump(exclude={"request_key"}),body.request_key)


@router.post("/query-proposals/{ident}/apply")
def apply(project_id: str, ident: str, body: ApplyProposal, service=Depends(workspace), user=Depends(get_current_user)):
    with errors():
        return service.apply_proposal(project_id,user["id"],ident,body.expected_revision)


@router.get("/executions/{ident}")
def operation(project_id: str, ident: str, service=Depends(workspace), user=Depends(get_current_user)):
    with errors():
        return service.operation(project_id,user["id"],ident)


@router.post("/executions/{ident}/cancel")
async def cancel(project_id: str, ident: str, runtime=Depends(get_query_runtime),
                 service=Depends(workspace), user=Depends(get_current_user)):
    with errors():
        op = service.operation(project_id,user["id"],ident)
        accepted = bool(op["session_id"] and op["runtime_id"]) and await runtime.cancel(CancelQuery(
            principal=Principal(user["id"]),session_id=op["session_id"],run_id=op["runtime_id"]))
        return {"accepted":accepted}


@router.get("/results/{ident}")
def result(project_id: str, ident: str, service=Depends(workspace), user=Depends(get_current_user)):
    with errors():
        return service.result(project_id,user["id"],ident)


@router.get("/results/{ident}/rows")
def rows(project_id: str, ident: str, offset: int = Query(default=0,ge=0), limit: int = Query(default=50,ge=1,le=1000),
         service=Depends(workspace), user=Depends(get_current_user)):
    with errors():
        snapshot = service.result(project_id,user["id"],ident,rows=True)
        return {**snapshot,"rows":snapshot["rows"][offset:offset+limit],"offset":offset}


@router.get("/chart-recommendations")
def recommend(project_id: str, result_id: str, service=Depends(workspace), user=Depends(get_current_user)):
    with errors():
        return service.recommendations(project_id,user["id"],result_id)


@router.post("/charts",status_code=201)
def create_chart(project_id: str, body: SaveChart, service=Depends(workspace), user=Depends(get_current_user)):
    with errors():
        return service.save_chart(project_id,user["id"],body.definition.model_dump())


@router.get("/charts/{ident}")
def get_chart(project_id: str, ident: str, revision: int | None = Query(default=None,ge=1),
              service=Depends(workspace), user=Depends(get_current_user)):
    with errors():
        return service.asset("chart",project_id,user["id"],ident,revision)


@router.put("/charts/{ident}")
def update_chart(project_id: str, ident: str, body: SaveChart, service=Depends(workspace), user=Depends(get_current_user)):
    with errors():
        return service.save_chart(project_id,user["id"],body.definition.model_dump(),ident,body.expected_revision)


@router.post("/charts/{ident}/render",status_code=202)
async def render(project_id: str, ident: str, body: RenderChart, runtime=Depends(get_query_runtime),
                 service=Depends(workspace), user=Depends(get_current_user)):
    with errors():
        return await service.start(runtime,project_id,user["id"],"chart",{},body.request_key,ident,body.revision)


@router.get("/executions/{ident}/chart")
def chart_asset(project_id: str, ident: str, service=Depends(workspace), user=Depends(get_current_user)):
    with errors():
        path = service.rendered_artifact(project_id,user["id"],ident)
        return html_response(path)


def html_response(path):
    return Response(path.read_bytes(),media_type="text/html",headers={"Cache-Control":"no-store",
            "Content-Security-Policy":"default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; img-src data: blob:;",
            "X-Content-Type-Options":"nosniff"})


@router.post("/dashboards",status_code=201)
def create_dashboard(project_id: str, body: SaveDashboard, service=Depends(workspace), user=Depends(get_current_user)):
    with errors():
        return service.dashboards.save(project_id,user["id"],body.definition.model_dump())


@router.get("/dashboards/{ident}")
def get_dashboard(project_id: str, ident: str, revision: int | None = Query(default=None,ge=1),
                  service=Depends(workspace), user=Depends(get_current_user)):
    with errors():
        return service.asset("dashboard",project_id,user["id"],ident,revision)


@router.put("/dashboards/{ident}")
def update_dashboard(project_id: str, ident: str, body: SaveDashboard, service=Depends(workspace), user=Depends(get_current_user)):
    with errors():
        return service.dashboards.save(project_id,user["id"],body.definition.model_dump(),ident,body.expected_revision)


@router.post("/dashboard-layout")
def dashboard_layout(project_id: str, body: LayoutRequest, service=Depends(workspace), user=Depends(get_current_user)):
    with errors():
        return service.dashboards.recommend_layout(project_id,user["id"],[ref.model_dump() for ref in body.charts])


@router.post("/dashboards/{ident}/refresh",status_code=202)
async def refresh_dashboard(project_id: str, ident: str, body: StartQuery, runtime=Depends(get_query_runtime),
                            service=Depends(workspace), user=Depends(get_current_user)):
    with errors():
        return await service.start(runtime,project_id,user["id"],"dashboard",{"parameters":body.parameters},
                                   body.request_key,ident,body.revision)


@router.get("/dashboards/{ident}/batch")
def dashboard_batch(project_id: str, ident: str, service=Depends(workspace), user=Depends(get_current_user)):
    with errors():
        return service.dashboards.latest(project_id,user["id"],ident)


@router.get("/executions/{ident}/cards/{card_id}")
def dashboard_card(project_id: str, ident: str, card_id: str, service=Depends(workspace), user=Depends(get_current_user)):
    with errors():
        return html_response(service.dashboards.rendered(project_id,user["id"],ident,card_id))
