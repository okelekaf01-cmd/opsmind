"""Session ownership adapter used by the Query Runtime boundary."""

from __future__ import annotations

from types import MappingProxyType
from typing import Any, Protocol

from .query_runtime import Principal, QueryAuthorizationError, SessionSnapshot


class SessionDatabase(Protocol):
    def get_session(
        self,
        session_id: str,
        user_id: str | None = None,
    ) -> dict[str, Any] | None: ...


class DatabaseSessionAuthorizer:
    def __init__(self, database: SessionDatabase) -> None:
        self._database = database

    def __call__(self, principal: Principal, session_id: str) -> SessionSnapshot:
        subject = str(principal.subject or "").strip()
        if not subject or not session_id:
            raise QueryAuthorizationError("会话不存在")

        session = self._database.get_session(session_id, user_id=subject)
        if session is None:
            raise QueryAuthorizationError("会话不存在")

        owner_id = str(session.get("user_id") or "")
        if owner_id != subject:
            raise QueryAuthorizationError("会话不存在")

        snapshot_data = dict(session)
        project_id = str(session.get("project_id") or "").strip()
        if project_id:
            from src.services.data_project import DataProjectError, DataProjectService

            try:
                source = DataProjectService(self._database).resolve_session_context(
                    session_id,
                    subject,
                )
            except DataProjectError as exc:
                raise QueryAuthorizationError("数据项目不可用") from exc
            if source:
                snapshot_data["project_id"] = source["project_id"]
                snapshot_data["db_config"] = source["db_config"]
                snapshot_data["session_mode"] = "db"
                if source.get("dataspace_id"):
                    snapshot_data["dataspace_id"] = source["dataspace_id"]

        return SessionSnapshot(
            session_id=session_id,
            owner_id=owner_id,
            data=MappingProxyType(snapshot_data),
        )
