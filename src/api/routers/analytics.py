"""Project-owned analytics; HTTP is an adapter, never a SQL execution path."""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from src.api.dependencies import get_current_user
from src.api.deps import get_opsmind_core, get_query_runtime
from src.runtime.query_runtime import CancelQuery, Principal, QueryAuthorizationError, QueryConflictError
from src.services.analytics_store import AnalyticsError, AnalyticsNotFound
from src.services.analytics_workspace import get_analytics_workspace
from src.services.data_project import DataProjectError, DataProjectNotFound
from src.services.revenue_analysis import ComparisonWindow, RevenueDefinition

router = APIRouter(prefix='/data-projects/{project_id}/analytics', tags=['analytics'])


class DefinitionRequest(BaseModel):
    model_config = ConfigDict(extra='forbid')
    definition: RevenueDefinition
    expected_revision: int | None = Field(default=None, ge=1)


class ConfirmRequest(BaseModel):
    model_config = ConfigDict(extra='forbid')
    revision: int = Field(ge=1)


class InvestigationRequest(BaseModel):
    model_config = ConfigDict(extra='forbid')
    refresh_id: str = Field(min_length=1, max_length=64)


class PlaybookRequest(BaseModel):
    model_config = ConfigDict(extra='forbid')
    run_id: str = Field(min_length=1, max_length=64)
    name: str = Field(default='收入变化调查', min_length=1, max_length=80)


def workspace(core=Depends(get_opsmind_core)):
    return get_analytics_workspace(core)


def fail(exc):
    if isinstance(exc, (AnalyticsNotFound, DataProjectNotFound, QueryAuthorizationError)):
        raise HTTPException(404, '数据项目或分析对象不存在') from exc
    if isinstance(exc, QueryConflictError):
        raise HTTPException(409, '该会话已有运行，请稍后重试') from exc
    if isinstance(exc, ValidationError):
        raise HTTPException(422, '参数不符合分析合同，请核对口径和期间') from exc
    raise HTTPException(400, str(exc)) from exc


ERRORS = (AnalyticsError, DataProjectError, QueryAuthorizationError, QueryConflictError, ValidationError)


@router.get('')
def overview(project_id: str, service=Depends(workspace), user=Depends(get_current_user)):
    try:
        return service.overview(project_id, user['id'])
    except ERRORS as exc:
        fail(exc)


@router.post('/dashboards', status_code=201)
def create(project_id: str, body: DefinitionRequest, service=Depends(workspace), user=Depends(get_current_user)):
    try:
        return service.save(project_id, user['id'], body.definition.model_dump())
    except ERRORS as exc:
        fail(exc)


@router.put('/dashboards/{dashboard_id}')
def update(project_id: str, dashboard_id: str, body: DefinitionRequest, service=Depends(workspace), user=Depends(get_current_user)):
    try:
        return service.save(project_id, user['id'], body.definition.model_dump(), dashboard_id, body.expected_revision)
    except ERRORS as exc:
        fail(exc)


@router.post('/dashboards/{dashboard_id}/confirm')
def confirm(project_id: str, dashboard_id: str, body: ConfirmRequest, service=Depends(workspace), user=Depends(get_current_user)):
    try:
        return service.confirm(project_id, user['id'], dashboard_id, body.revision)
    except ERRORS as exc:
        fail(exc)


@router.post('/dashboards/{dashboard_id}/refresh', status_code=202)
async def refresh(project_id: str, dashboard_id: str, body: ComparisonWindow, service=Depends(workspace),
                  runtime=Depends(get_query_runtime), user=Depends(get_current_user)):
    try:
        return await service.start(runtime, project_id, user['id'], dashboard_id, 'refresh', body.model_dump(mode='json'))
    except ERRORS as exc:
        fail(exc)


@router.post('/dashboards/{dashboard_id}/investigate', status_code=202)
async def investigation(project_id: str, dashboard_id: str, body: InvestigationRequest, service=Depends(workspace),
                        runtime=Depends(get_query_runtime), user=Depends(get_current_user)):
    try:
        return await service.start(runtime, project_id, user['id'], dashboard_id, 'investigate', parent_id=body.refresh_id)
    except ERRORS as exc:
        fail(exc)


@router.get('/runs/{run_id}')
def get_run(project_id: str, run_id: str, service=Depends(workspace), user=Depends(get_current_user)):
    try:
        return service.run(project_id, user['id'], run_id)
    except ERRORS as exc:
        fail(exc)


@router.post('/runs/{run_id}/cancel')
async def cancel(project_id: str, run_id: str, service=Depends(workspace), runtime=Depends(get_query_runtime), user=Depends(get_current_user)):
    try:
        run = service.run(project_id, user['id'], run_id)
        accepted = bool(run['session_id'] and run['runtime_id']) and await runtime.cancel(CancelQuery(
            principal=Principal(user['id']), session_id=run['session_id'], run_id=run['runtime_id']))
        return {'accepted': accepted}
    except ERRORS as exc:
        fail(exc)


@router.post('/playbooks', status_code=201)
def playbook(project_id: str, body: PlaybookRequest, service=Depends(workspace), user=Depends(get_current_user)):
    try:
        return service.save_playbook(project_id, user['id'], body.run_id, body.name)
    except ERRORS as exc:
        fail(exc)


@router.post('/playbooks/{playbook_id}/rerun', status_code=202)
async def rerun(project_id: str, playbook_id: str, body: ComparisonWindow, service=Depends(workspace),
                runtime=Depends(get_query_runtime), user=Depends(get_current_user)):
    try:
        return await service.rerun(runtime, project_id, user['id'], playbook_id, body.model_dump(mode='json'))
    except ERRORS as exc:
        fail(exc)
