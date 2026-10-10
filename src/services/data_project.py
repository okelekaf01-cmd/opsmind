"""Project-first data source ownership and resolution.

This is the sole place that turns persisted project metadata into a usable
database configuration. Router responses must use the public project shape and
never expose the value returned by :meth:`resolve_effective_source` directly.
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Dict, List, Optional

from src.services.dataspace import DataSpaceRegistry
from src.services.db_engine import invalidate_connector
from src.utils.database import ChatDatabase
from src.utils.encryption import decrypt, encrypt


class DataProjectError(ValueError):
    """Invalid project operation that can be mapped to a client error."""


class DataProjectNotFound(DataProjectError):
    """Deliberately shared by missing and unauthorized project lookups."""


class DataProjectService:
    def __init__(self, database: ChatDatabase, dataspace_registry: Optional[DataSpaceRegistry] = None) -> None:
        self.database = database
        self.dataspace_registry = dataspace_registry or DataSpaceRegistry()

    def get_owned_project(self, project_id: str, user_id: str) -> Dict[str, Any]:
        project = self.database.get_data_project(project_id, owner_user_id=user_id)
        if project is None:
            raise DataProjectNotFound("数据项目不存在")
        project["session_count"] = self.database.count_active_sessions_for_project(project_id, owner_user_id=user_id)
        return project

    def list_projects(self, user_id: str) -> List[Dict[str, Any]]:
        projects = self.database.list_data_projects(owner_user_id=user_id)
        for project in projects:
            project["session_count"] = self.database.count_active_sessions_for_project(project["project_id"], owner_user_id=user_id)
        return projects

    def create_project(self, *, user_id: str, name: str, description: str = "") -> Dict[str, Any]:
        if not name or not name.strip():
            raise DataProjectError("数据项目名称不能为空")
        try:
            return self.database.create_data_project(
                owner_user_id=user_id, name=name, description=description,
            )
        except ValueError as exc:
            raise DataProjectError(str(exc)) from exc

    def update_project(self, project_id: str, *, user_id: str, name: Optional[str] = None, description: Optional[str] = None) -> Dict[str, Any]:
        self.get_owned_project(project_id, user_id)
        updates = {}
        if name is not None:
            if not name.strip():
                raise DataProjectError("数据项目名称不能为空")
            updates["name"] = name.strip()
        if description is not None:
            updates["description"] = description
        if updates:
            try:
                self.database.update_data_project(project_id, owner_user_id=user_id, **updates)
            except ValueError as exc:
                raise DataProjectError(str(exc)) from exc
        return self.get_owned_project(project_id, user_id)

    def archive_project(self, project_id: str, *, user_id: str) -> None:
        self.get_owned_project(project_id, user_id)
        if self.database.count_active_sessions_for_project(project_id, owner_user_id=user_id):
            raise DataProjectError("数据项目仍有关联会话，无法归档")
        self.database.archive_data_project(project_id, owner_user_id=user_id)

    def bind_database(self, project_id: str, *, user_id: str, config: Dict[str, Any], table_count: int) -> Dict[str, Any]:
        previous = self.get_owned_project(project_id, user_id)
        if not config.get("dialect"):
            raise DataProjectError("数据库类型不能为空")
        encrypted = encrypt(json.dumps(config, ensure_ascii=False, separators=(",", ":")))
        self.database.update_data_project(
            project_id, owner_user_id=user_id, source_kind="database", dataspace_id=None,
            db_config_encrypted=encrypted, table_count=table_count,
        )
        self._invalidate_previous_source(previous, user_id)
        return self.get_owned_project(project_id, user_id)

    def bind_dataspace(self, project_id: str, *, user_id: str, dataspace_id: str, table_count: Optional[int] = None) -> Dict[str, Any]:
        previous = self.get_owned_project(project_id, user_id)
        space = self.validate_dataspace(dataspace_id, user_id)
        self.database.update_data_project(
            project_id, owner_user_id=user_id, source_kind="dataspace", dataspace_id=space.id,
            db_config_encrypted=None, table_count=table_count,
        )
        self._invalidate_previous_source(previous, user_id)
        return self.get_owned_project(project_id, user_id)

    def validate_dataspace(self, dataspace_id: str, user_id: str):
        """Resolve an owned DataSpace without persisting a project mutation."""
        space = self.dataspace_registry.get(dataspace_id)
        if space is None or (space.owner_user_id is not None and space.owner_user_id != user_id):
            raise DataProjectNotFound("DataSpace 不存在")
        if not space.db_path or not Path(space.db_path).is_file():
            raise DataProjectError("DataSpace 尚未构建可用数据库")
        return space

    def clear_source(self, project_id: str, *, user_id: str) -> Dict[str, Any]:
        previous = self.get_owned_project(project_id, user_id)
        self.database.update_data_project(
            project_id, owner_user_id=user_id, source_kind=None, dataspace_id=None,
            db_config_encrypted=None, table_count=None,
        )
        self._invalidate_previous_source(previous, user_id)
        return self.get_owned_project(project_id, user_id)

    def _invalidate_previous_source(self, project: Dict[str, Any], user_id: str) -> None:
        """Drop only a stale cache entry after the replacement was durable."""
        try:
            source_kind = project.get("source_kind")
            if source_kind == "database" and project.get("db_config_encrypted"):
                config = json.loads(decrypt(project["db_config_encrypted"]))
            elif source_kind == "dataspace" and project.get("dataspace_id"):
                space = self.validate_dataspace(project["dataspace_id"], user_id)
                config = {"dialect": space.db_dialect or "duckdb", "file": space.db_path}
            else:
                return
            if isinstance(config, dict) and config.get("dialect"):
                invalidate_connector(config)
        except Exception:
            # Cache invalidation is best effort: a failed cache cleanup must not undo a valid bind.
            return

    def resolve_effective_source(self, project_id: str, user_id: str) -> Dict[str, Any]:
        project = self.get_owned_project(project_id, user_id)
        source_kind = project.get("source_kind")
        if source_kind == "database":
            ciphertext = project.get("db_config_encrypted")
            if not ciphertext:
                raise DataProjectError("数据项目数据库配置缺失")
            try:
                config = json.loads(decrypt(ciphertext))
            except Exception as exc:  # credentials/key failures must not leak to API callers
                raise DataProjectError("数据项目数据库配置无法读取") from exc
            if not isinstance(config, dict) or not config.get("dialect"):
                raise DataProjectError("数据项目数据库配置无效")
            return {"project_id": project_id, "source_kind": "database", "dataspace_id": None, "db_config": config}
        if source_kind == "dataspace":
            dataspace_id = project.get("dataspace_id")
            space = self.dataspace_registry.get(str(dataspace_id or ""))
            if space is None or (space.owner_user_id is not None and space.owner_user_id != user_id):
                raise DataProjectNotFound("DataSpace 不存在")
            if not space.db_path or not Path(space.db_path).is_file():
                raise DataProjectError("DataSpace 尚未构建可用数据库")
            return {
                "project_id": project_id, "source_kind": "dataspace", "dataspace_id": space.id,
                "db_config": {"dialect": space.db_dialect or "duckdb", "file": space.db_path, "display_name": space.name},
            }
        raise DataProjectError("数据项目尚未绑定数据源")

    def bind_session(self, session_id: str, project_id: str, user_id: str) -> bool:
        self.get_owned_project(project_id, user_id)
        if self.database.get_session(session_id, user_id=user_id) is None:
            raise DataProjectNotFound("会话不存在")
        return self.database.update_session(session_id, user_id=user_id, project_id=project_id)

    def get_session_project(self, session_id: str, user_id: str) -> Optional[Dict[str, Any]]:
        session = self.database.get_session(session_id, user_id=user_id)
        if session is None:
            raise DataProjectNotFound("会话不存在")
        project_id = session.get("project_id")
        return self.get_owned_project(project_id, user_id) if project_id else None

    def resolve_session_context(self, session_id: str, user_id: str) -> Optional[Dict[str, Any]]:
        project = self.get_session_project(session_id, user_id)
        return self.resolve_effective_source(project["project_id"], user_id) if project else None

    def create_session(self, project_id: str, *, user_id: str, title: Optional[str] = None) -> Dict[str, Any]:
        self.get_owned_project(project_id, user_id)
        session_id = self.database.create_session(title, user_id=user_id, project_id=project_id)
        session = self.database.get_session(session_id, user_id=user_id)
        assert session is not None
        return session

    def list_project_sessions(self, project_id: str, *, user_id: str) -> List[Dict[str, Any]]:
        self.get_owned_project(project_id, user_id)
        return self.database.list_project_sessions(project_id, owner_user_id=user_id)

    def adopt_legacy_database_session(self, session_id: str, *, user_id: str, config: Dict[str, Any], table_count: int) -> Dict[str, Any]:
        session = self.database.get_session(session_id, user_id=user_id)
        if session is None:
            raise DataProjectNotFound("会话不存在")
        current = self.get_session_project(session_id, user_id)
        project = current or self._legacy_project(session_id, user_id)
        self.bind_database(project["project_id"], user_id=user_id, config=config, table_count=table_count)
        self.bind_session(session_id, project["project_id"], user_id)
        return self.get_owned_project(project["project_id"], user_id)

    def adopt_legacy_dataspace_session(self, session_id: str, *, user_id: str, dataspace_id: str, table_count: Optional[int] = None) -> Dict[str, Any]:
        session = self.database.get_session(session_id, user_id=user_id)
        if session is None:
            raise DataProjectNotFound("会话不存在")
        current = self.get_session_project(session_id, user_id)
        project = current or self._legacy_project(session_id, user_id)
        self.bind_dataspace(project["project_id"], user_id=user_id, dataspace_id=dataspace_id, table_count=table_count)
        self.bind_session(session_id, project["project_id"], user_id)
        return self.get_owned_project(project["project_id"], user_id)

    def _legacy_project(self, session_id: str, user_id: str) -> Dict[str, Any]:
        """Reuse the compatibility project when a legacy session reconnects."""
        name = f"会话数据源 {session_id}"
        existing = next((item for item in self.list_projects(user_id) if item.get("name") == name), None)
        return existing or self.create_project(user_id=user_id, name=name)
