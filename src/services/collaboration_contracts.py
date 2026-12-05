"""Bounded, opt-in conversation inputs; no client-supplied source identity."""
from typing import Any, Literal
from pydantic import BaseModel, ConfigDict, Field


class Reference(BaseModel):
    model_config = ConfigDict(extra="forbid")
    kind: Literal["query", "chart", "dashboard", "draft", "result"]
    id: str = Field(pattern=r"^[a-f0-9]{32}$")
    revision: int = Field(ge=1)


class Review(BaseModel):
    model_config = ConfigDict(extra="forbid")
    draft_id: str = Field(pattern=r"^[a-f0-9]{32}$")
    revision: int = Field(ge=1)
    action: Literal["apply", "reject", "run"]
    confirm_semantics: bool = False


class CollaborationInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    request_key: str = Field(min_length=1,max_length=80)
    expected_revision: int = Field(ge=0)
    focus: Reference | None = None
    review: Review | None = None


class DraftInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    kind: Literal["query", "chart", "dashboard"]
    definition: dict[str, Any]
    parameters: dict[str, Any] = Field(default_factory=dict,max_length=20)
    base: Reference | None = None
    expected_revision: int | None = Field(default=None,ge=1)


class Action(BaseModel):
    model_config = ConfigDict(extra="forbid")
    kind: Literal["query", "chart", "dashboard"]
    ref: str = Field(pattern=r"^[a-z][a-z0-9_]{0,30}$")
    definition: dict[str, Any]
    parameters: dict[str, Any] = Field(default_factory=dict,max_length=20)
    run: bool = False


class Plan(BaseModel):
    model_config = ConfigDict(extra="forbid")
    message: str = Field(default="",max_length=3000)
    clarification: str | None = Field(default=None,min_length=1,max_length=1000)
    actions: list[Action] = Field(default_factory=list,max_length=6)
