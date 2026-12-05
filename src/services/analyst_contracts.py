"""Typed project assets shared by the analyst UI, agent and evaluation adapters."""
from __future__ import annotations

import hashlib
import json
import math
import re
from datetime import date
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator
from sqlalchemy import text

from src.services.db_engine import SQLValidator


class WorkspaceError(ValueError):
    pass


class WorkspaceNotFound(WorkspaceError):
    pass


class WorkspaceConflict(WorkspaceError):
    pass


def encoded(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, allow_nan=False, separators=(",", ":"))


def fingerprint(value: Any) -> str:
    return hashlib.sha256(encoded(value).encode()).hexdigest()


class Parameter(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str = Field(pattern=r"^[a-zA-Z][a-zA-Z0-9_]{0,39}$")
    label: str = Field(min_length=1, max_length=80)
    kind: Literal["date", "number", "enum"]
    choices: list[str] = Field(default_factory=list, max_length=100)

    @model_validator(mode="after")
    def enum_values(self):
        if self.kind == "enum" and (not self.choices or len(set(self.choices)) != len(self.choices)):
            raise ValueError("枚举参数需要不重复的允许值")
        if any(len(v) > 200 for v in self.choices):
            raise ValueError("参数值过长")
        return self


class QueryDraft(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str = Field(min_length=1, max_length=80)
    objective: str = Field(default="", max_length=4000)
    sql: str = Field(min_length=1, max_length=30000)
    parameters: list[Parameter] = Field(default_factory=list, max_length=20)
    summary: str = Field(default="", max_length=3000)
    assumptions: list[str] = Field(default_factory=list, max_length=12)
    author: Literal["analyst", "ai"] = "analyst"

    @model_validator(mode="after")
    def read_query(self):
        validation = SQLValidator().validate(self.sql)
        if not validation.is_valid:
            raise ValueError("; ".join(validation.issues))
        names = [p.name for p in self.parameters]
        if len(set(names)) != len(names) or set(text(self.sql).compile().params) != set(names):
            raise ValueError("参数声明与 SQL 的 :name 绑定必须一致，且不能重复")
        if any(len(v) > 500 for v in self.assumptions):
            raise ValueError("口径假设过长")
        return self

    def bind(self, values: dict[str, Any]) -> dict[str, Any]:
        return bind_values(self.parameters, values)


def bind_values(parameters: list[Parameter], values: dict[str, Any]) -> dict[str, Any]:
    if set(values) != {p.name for p in parameters}:
        raise WorkspaceError("参数缺失或包含额外参数")
    bound = {}
    for param in parameters:
        value = values[param.name]
        if param.kind == "date":
            if not isinstance(value, str):
                raise WorkspaceError("日期参数必须是 YYYY-MM-DD")
            try:
                bound[param.name] = date.fromisoformat(value).isoformat()
            except ValueError as exc:
                raise WorkspaceError("日期参数必须是 YYYY-MM-DD") from exc
        elif param.kind == "number":
            if type(value) not in (float, int) or not math.isfinite(value):
                raise WorkspaceError("数值参数必须是有限数字")
            bound[param.name] = value
        else:
            if not isinstance(value, str) or value not in param.choices:
                raise WorkspaceError("枚举参数不在允许值内")
            bound[param.name] = value
    return bound


class ChartSpec(BaseModel):
    model_config = ConfigDict(extra="forbid")
    kind: Literal["table", "bar", "line"] = "table"
    x: str | None = Field(default=None, max_length=200)
    y: str | None = Field(default=None, max_length=200)
    color: str = Field(default="#3b82f6", pattern=r"^#[0-9a-fA-F]{6}$")
    decimals: int = Field(default=2, ge=0, le=8)


class ChartDraft(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str = Field(min_length=1, max_length=80)
    result_id: str = Field(pattern=r"^[a-f0-9]{32}$")
    spec: ChartSpec


class DashboardCard(BaseModel):
    model_config = ConfigDict(extra="forbid")
    id: str = Field(pattern=r"^[a-f0-9]{32}$")
    chart_id: str = Field(pattern=r"^[a-f0-9]{32}$")
    chart_revision: int = Field(ge=1)
    parameter_mapping: dict[str, str] = Field(default_factory=dict, max_length=20)
    span: Literal[1, 2] = 1


class DashboardDraft(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str = Field(min_length=1, max_length=80)
    description: str = Field(default="", max_length=1200)
    columns: Literal[1, 2] = 2
    parameters: list[Parameter] = Field(default_factory=list, max_length=20)
    cards: list[DashboardCard] = Field(min_length=1, max_length=8)

    @model_validator(mode="after")
    def unique_names(self):
        if len({p.name for p in self.parameters}) != len(self.parameters):
            raise ValueError("看板公共参数名不能重复")
        if len({c.id for c in self.cards}) != len(self.cards):
            raise ValueError("看板卡片标识不能重复")
        return self


def source_identity(config: dict) -> str:
    # Persist neither credentials nor physical paths; changes still invalidate revisions.
    return fingerprint({k: config.get(k) for k in ("dialect", "host", "port", "database", "file", "user")})


def safe_id(value: str) -> str:
    if not re.fullmatch(r"[a-f0-9]{32}", value):
        raise WorkspaceNotFound("工作对象不存在")
    return value
