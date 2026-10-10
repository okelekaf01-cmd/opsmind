"""Data Project API: project-owned, read-only analysis sources."""
from __future__ import annotations

import logging
from typing import Any, Dict

from fastapi import APIRouter, Depends, HTTPException, Response

from src.api.dependencies import get_current_user
from src.api.deps import get_opsmind_core
from src.api.schemas import (
    DataProjectBindDataspaceRequest,
    DataProjectCreateRequest,
    DataProjectDatabaseConnectionRequest,
    DataProjectInfo,
    DataProjectListResponse,
    DataProjectSourceInfo,
    DataProjectUpdateRequest,
    CreateSessionRequest,
    DBSchemaResponse,
    SessionInfo,
    SessionListResponse,
    SessionProjectResponse,
    SessionProjectUpdateRequest,
)
from src.main_workflow import OpsMindCore
from src.services.data_project import DataProjectError, DataProjectNotFound, DataProjectService
from src.services.db_engine import SchemaInspector, sanitize_db_config, scoped_connector

logger = logging.getLogger(__name__)
router = APIRouter(tags=["data-projects"])


def _service(core: OpsMindCore) -> DataProjectService:
    return DataProjectService(core.context_manager.db)


def _project_info(project: Dict[str, Any]) -> DataProjectInfo:
    return DataProjectInfo(**{key: project[key] for key in DataProjectInfo.model_fields if key in project})


def _raise_project_error(exc: DataProjectError) -> None:
    if isinstance(exc, DataProjectNotFound):
        raise HTTPException(status_code=404, detail="数据项目不存在") from exc
    raise HTTPException(status_code=400, detail=str(exc)) from exc


def _source_info(service: DataProjectService, project_id: str, user_id: str) -> DataProjectSourceInfo:
    source = service.resolve_effective_source(project_id, user_id)
    config = source["db_config"]
    safe = sanitize_db_config(config)
    return DataProjectSourceInfo(
        connected=True,
        source_kind=source["source_kind"],
        dataspace_id=source["dataspace_id"],
        display_name=config.get("display_name"),
        dialect=config.get("dialect"),
        database=config.get("database"),
        host=config.get("host"),
        port=config.get("port"),
        user=config.get("user"),
        password_set=bool(safe.get("password_set")),
        table_count=service.get_owned_project(project_id, user_id).get("table_count"),
    )


@router.post("/data-projects", response_model=DataProjectInfo, status_code=201)
def create_project(body: DataProjectCreateRequest, core: OpsMindCore = Depends(get_opsmind_core), current_user=Depends(get_current_user)):
    try:
        return _project_info(_service(core).create_project(user_id=current_user["id"], name=body.name, description=body.description))
    except DataProjectError as exc:
        _raise_project_error(exc)


@router.get("/data-projects", response_model=DataProjectListResponse)
def list_projects(core: OpsMindCore = Depends(get_opsmind_core), current_user=Depends(get_current_user)):
    return DataProjectListResponse(projects=[_project_info(p) for p in _service(core).list_projects(current_user["id"])])


@router.get("/data-projects/{project_id}", response_model=DataProjectInfo)
def get_project(project_id: str, core: OpsMindCore = Depends(get_opsmind_core), current_user=Depends(get_current_user)):
    try:
        return _project_info(_service(core).get_owned_project(project_id, current_user["id"]))
    except DataProjectError as exc:
        _raise_project_error(exc)


@router.patch("/data-projects/{project_id}", response_model=DataProjectInfo)
def update_project(project_id: str, body: DataProjectUpdateRequest, core: OpsMindCore = Depends(get_opsmind_core), current_user=Depends(get_current_user)):
    try:
        return _project_info(_service(core).update_project(project_id, user_id=current_user["id"], name=body.name, description=body.description))
    except DataProjectError as exc:
        _raise_project_error(exc)


@router.delete("/data-projects/{project_id}", status_code=204)
def archive_project(project_id: str, core: OpsMindCore = Depends(get_opsmind_core), current_user=Depends(get_current_user)):
    try:
        _service(core).archive_project(project_id, user_id=current_user["id"])
        return Response(status_code=204)
    except DataProjectError as exc:
        if isinstance(exc, DataProjectNotFound):
            _raise_project_error(exc)
        raise HTTPException(status_code=409, detail=str(exc)) from exc


@router.put("/data-projects/{project_id}/database-connection", response_model=DataProjectSourceInfo)
def bind_database(project_id: str, body: DataProjectDatabaseConnectionRequest, core: OpsMindCore = Depends(get_opsmind_core), current_user=Depends(get_current_user)):
    config = body.config.model_dump(exclude_none=True)
    try:
        with scoped_connector(config) as connector:
            checked = connector.test_connection()
            if not checked.get("success"):
                raise HTTPException(status_code=400, detail=f"连接失败: {checked.get('error') or '未知错误'}")
            table_count = len(connector.list_tables())
        service = _service(core)
        service.bind_database(project_id, user_id=current_user["id"], config=config, table_count=table_count)
        return _source_info(service, project_id, current_user["id"])
    except HTTPException:
        raise
    except DataProjectError as exc:
        _raise_project_error(exc)
    except Exception as exc:  # noqa: BLE001
        logger.warning("[data-project] database bind failed: %s", exc)
        raise HTTPException(status_code=400, detail="数据库连接验证失败") from exc


@router.post("/data-projects/{project_id}/bind-dataspace", response_model=DataProjectSourceInfo)
def bind_dataspace(project_id: str, body: DataProjectBindDataspaceRequest, core: OpsMindCore = Depends(get_opsmind_core), current_user=Depends(get_current_user)):
    service = _service(core)
    try:
        service.get_owned_project(project_id, current_user["id"])
        space = service.validate_dataspace(body.dataspace_id, current_user["id"])
        with scoped_connector({"dialect": space.db_dialect or "duckdb", "file": space.db_path}) as connector:
            table_count = len(connector.list_tables())
        service.bind_dataspace(project_id, user_id=current_user["id"], dataspace_id=body.dataspace_id, table_count=table_count)
        return _source_info(service, project_id, current_user["id"])
    except DataProjectError as exc:
        _raise_project_error(exc)
    except Exception as exc:  # noqa: BLE001
        logger.warning("[data-project] dataspace bind failed: %s", exc)
        raise HTTPException(status_code=400, detail="DataSpace 数据库验证失败") from exc


@router.get("/data-projects/{project_id}/connection", response_model=DataProjectSourceInfo)
def get_connection(project_id: str, core: OpsMindCore = Depends(get_opsmind_core), current_user=Depends(get_current_user)):
    service = _service(core)
    try:
        return _source_info(service, project_id, current_user["id"])
    except DataProjectError as exc:
        _raise_project_error(exc)


@router.delete("/data-projects/{project_id}/source", response_model=DataProjectInfo)
def clear_source(project_id: str, core: OpsMindCore = Depends(get_opsmind_core), current_user=Depends(get_current_user)):
    try:
        return _project_info(_service(core).clear_source(project_id, user_id=current_user["id"]))
    except DataProjectError as exc:
        _raise_project_error(exc)


@router.get("/data-projects/{project_id}/db-schema", response_model=DBSchemaResponse)
def get_schema(project_id: str, core: OpsMindCore = Depends(get_opsmind_core), current_user=Depends(get_current_user)):
    service = _service(core)
    try:
        source = service.resolve_effective_source(project_id, current_user["id"])
        with scoped_connector(source["db_config"]) as connector:
            context = SchemaInspector(connector).build_context()
        return DBSchemaResponse(**context)
    except DataProjectError as exc:
        _raise_project_error(exc)
    except Exception as exc:  # noqa: BLE001
        logger.warning("[data-project] schema failed: %s", exc)
        raise HTTPException(status_code=500, detail="拉取 schema 失败") from exc


@router.post("/data-projects/{project_id}/sessions", response_model=SessionInfo, status_code=201)
def create_project_session(project_id: str, body: CreateSessionRequest | None = None, core: OpsMindCore = Depends(get_opsmind_core), current_user=Depends(get_current_user)):
    try:
        session = _service(core).create_session(
            project_id,
            user_id=current_user["id"],
            title=body.name if body else None,
        )
        return SessionInfo(id=session["session_id"], name=session["title"], created_at=session["created_at"], has_file=bool(session.get("file_path")), project_id=project_id)
    except DataProjectError as exc:
        _raise_project_error(exc)


@router.get("/data-projects/{project_id}/sessions", response_model=SessionListResponse)
def list_project_sessions(project_id: str, core: OpsMindCore = Depends(get_opsmind_core), current_user=Depends(get_current_user)):
    try:
        sessions = _service(core).list_project_sessions(project_id, user_id=current_user["id"])
        return SessionListResponse(sessions=[SessionInfo(id=s["session_id"], name=s["title"], created_at=s["created_at"], has_file=bool(s.get("file_path")), project_id=s.get("project_id")) for s in sessions])
    except DataProjectError as exc:
        _raise_project_error(exc)


@router.put("/sessions/{session_id}/project", response_model=SessionProjectResponse)
def bind_session_project(session_id: str, body: SessionProjectUpdateRequest, core: OpsMindCore = Depends(get_opsmind_core), current_user=Depends(get_current_user)):
    service = _service(core)
    try:
        if body.project_id is None:
            session = core.context_manager.db.get_session(session_id, user_id=current_user["id"])
            if session is None:
                raise DataProjectNotFound("会话不存在")
            core.context_manager.db.update_session(session_id, user_id=current_user["id"], project_id=None)
            return SessionProjectResponse(session_id=session_id, project=None)
        service.bind_session(session_id, body.project_id, current_user["id"])
        return SessionProjectResponse(session_id=session_id, project=_project_info(service.get_owned_project(body.project_id, current_user["id"])))
    except DataProjectError as exc:
        _raise_project_error(exc)


@router.get("/sessions/{session_id}/project", response_model=SessionProjectResponse)
def get_session_project(session_id: str, core: OpsMindCore = Depends(get_opsmind_core), current_user=Depends(get_current_user)):
    service = _service(core)
    try:
        project = service.get_session_project(session_id, current_user["id"])
        return SessionProjectResponse(session_id=session_id, project=_project_info(project) if project else None)
    except DataProjectError as exc:
        _raise_project_error(exc)
