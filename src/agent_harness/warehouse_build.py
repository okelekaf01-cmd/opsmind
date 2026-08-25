"""Local-only Warehouse Build Graph with an explicit approval write boundary.

This module intentionally does not import Runtime or ToolGateway.  The local
composition root wires it to Investigation without weakening this boundary.  It is the
domain implementation behind the future ``warehouse.plan`` and
``warehouse.write`` capabilities: callers can propose plans, but only this
graph opens the managed DuckDB files required to stage or publish a build.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import threading
import uuid
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field, replace
from datetime import datetime, timezone
from enum import Enum
from pathlib import Path
from types import MappingProxyType
from typing import Any, Protocol, runtime_checkable


_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,127}$")
_SQL_NAME_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]{0,127}$")
_WRITE_CAPABILITY = "warehouse.write"
_PLAN_CAPABILITY = "warehouse.plan"
_PUBLISHED_MANIFEST_NAME = "warehouse.manifest.json"
_PUBLISHED_MANIFEST_VERSION = 1
_LOCAL_DUCKDB_SOURCE_KINDS = frozenset({"duckdb", "local_duckdb"})
_FORBIDDEN_SQL = frozenset(
    {
        "ATTACH",
        "COPY",
        "DETACH",
        "EXPORT",
        "IMPORT",
        "INSTALL",
        "LOAD",
        "PRAGMA",
        "VACUUM",
        "CALL",
        "READ_CSV",
        "READ_CSV_AUTO",
        "READ_JSON",
        "READ_PARQUET",
        "PARQUET_SCAN",
        "GLOB",
        "HTTPFS",
        "HTTP_GET",
        "S3",
    }
)
_ALLOWED_SQL_HEADS = frozenset({"CREATE", "ALTER", "DROP", "INSERT", "UPDATE", "DELETE"})


class WarehouseBuildError(RuntimeError):
    """Base class for Warehouse Build Graph failures."""


class WarehouseSecurityError(WarehouseBuildError):
    """A request crossed a managed-workspace or SQL safety boundary."""


class ApprovalRequiredError(WarehouseBuildError):
    """A write was requested without a live matching approval."""


class BuildStateError(WarehouseBuildError):
    """An operation is invalid for the supplied build state."""


class IdempotencyConflictError(WarehouseBuildError):
    """An idempotency key was reused for a different operation."""


class PlanValidationError(WarehouseBuildError):
    """A BuildPlan is malformed or cannot be represented safely."""


class ApprovalDecision(str, Enum):
    APPROVE = "approve"
    EDIT = "edit"
    REJECT = "reject"


class BuildRunPhase(str, Enum):
    DRAFT = "draft"
    APPROVED = "approved"
    STAGED = "staged"
    TESTED = "tested"
    PUBLISHED = "published"
    FAILED = "failed"
    ROLLED_BACK = "rolled_back"


class BuildOutcome(str, Enum):
    READY = "ready"
    STAGED = "staged"
    TEST_PASSED = "test_passed"
    TEST_FAILED = "test_failed"
    PUBLISHED = "published"
    STAGE_FAILED = "stage_failed"
    ROLLED_BACK = "rolled_back"


class BuildTestKind(str, Enum):
    ROW_COUNT = "row_count"
    NOT_NULL = "not_null"
    UNIQUE = "unique"
    RECONCILIATION = "reconciliation"
    CUSTOM = "custom"


class TestSeverity(str, Enum):
    ERROR = "error"
    WARN = "warn"


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _require_id(value: str, label: str) -> None:
    if not isinstance(value, str) or not _ID_RE.fullmatch(value):
        raise PlanValidationError(f"{label} must be a safe identifier")


def _require_name(value: str, label: str) -> None:
    if not isinstance(value, str) or not _SQL_NAME_RE.fullmatch(value):
        raise PlanValidationError(f"{label} must be a simple SQL identifier")


def _canonical_json(value: Any) -> str:
    """Serialize JSON-compatible data without whitespace or map-order drift."""
    try:
        return json.dumps(
            _json_value(value),
            sort_keys=True,
            separators=(",", ":"),
            ensure_ascii=True,
            allow_nan=False,
        )
    except (TypeError, ValueError) as error:
        raise PlanValidationError("plan fields must be JSON serializable") from error


def _sha256(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def _safe_child(root: Path, *parts: str) -> Path:
    """Resolve a managed child and reject traversal before any file operation."""
    root = root.resolve()
    candidate = root.joinpath(*parts).resolve()
    try:
        candidate.relative_to(root)
    except ValueError as error:
        raise WarehouseSecurityError("warehouse path escapes the project workspace") from error
    return candidate


def _freeze_json_value(value: Any) -> Any:
    """Copy JSON metadata into immutable containers before it enters a plan."""
    if value is None or isinstance(value, (bool, int, float, str)):
        # _canonical_json rejects non-finite floats and keeps validation central.
        _canonical_json(value)
        return value
    if isinstance(value, Mapping):
        if not all(isinstance(key, str) for key in value):
            raise PlanValidationError("plan metadata mapping keys must be strings")
        return MappingProxyType({key: _freeze_json_value(item) for key, item in value.items()})
    if isinstance(value, Sequence) and not isinstance(value, (str, bytes, bytearray)):
        return tuple(_freeze_json_value(item) for item in value)
    raise PlanValidationError("plan metadata must be JSON-compatible")


def _json_value(value: Any) -> Any:
    """Convert frozen metadata to ordinary JSON values without retaining aliases."""
    if value is None or isinstance(value, (bool, int, float, str)):
        return value
    if isinstance(value, Mapping):
        if not all(isinstance(key, str) for key in value):
            raise PlanValidationError("plan metadata mapping keys must be strings")
        return {key: _json_value(item) for key, item in value.items()}
    if isinstance(value, Sequence) and not isinstance(value, (str, bytes, bytearray)):
        return [_json_value(item) for item in value]
    raise PlanValidationError("plan metadata must be JSON-compatible")


def _source_namespace(source_id: str) -> str:
    """Use a deterministic SQL-safe alias rather than caller-controlled SQL text."""
    _require_id(source_id, "source_id")
    stem = re.sub(r"[^A-Za-z0-9_]", "_", source_id)[:96]
    return f"src_{stem}_{_sha256(source_id)[:12]}"


def _paths_overlap(left: Path, right: Path) -> bool:
    """Return whether either resolved path contains the other."""
    left = left.resolve()
    right = right.resolve()
    try:
        left.relative_to(right)
        return True
    except ValueError:
        pass
    try:
        right.relative_to(left)
        return True
    except ValueError:
        return False


def _managed_roots(project: "BuildProject") -> tuple[Path, ...]:
    return (
        project.workspace,
        _safe_child(project.workspace, "staging"),
        _safe_child(project.workspace, "published"),
        _safe_child(project.workspace, "backup"),
    )


def _strip_sql_literals_and_comments(sql: str) -> str:
    """Keep only executable SQL tokens for a conservative keyword gate."""
    out: list[str] = []
    index = 0
    quote: str | None = None
    while index < len(sql):
        char = sql[index]
        next_char = sql[index + 1] if index + 1 < len(sql) else ""
        if quote is not None:
            if char == quote:
                if next_char == quote:
                    index += 2
                    continue
                quote = None
            index += 1
            continue
        if char in {"'", '"'}:
            quote = char
            index += 1
            continue
        if char == "-" and next_char == "-":
            newline = sql.find("\n", index + 2)
            index = len(sql) if newline < 0 else newline + 1
            out.append(" ")
            continue
        if char == "/" and next_char == "*":
            end = sql.find("*/", index + 2)
            if end < 0:
                raise WarehouseSecurityError("unterminated SQL comment")
            index = end + 2
            out.append(" ")
            continue
        out.append(char)
        index += 1
    if quote is not None:
        raise WarehouseSecurityError("unterminated SQL literal")
    return "".join(out)


def _validate_restricted_sql(sql: str, *, read_only: bool = False) -> None:
    if not isinstance(sql, str) or not sql.strip():
        raise WarehouseSecurityError("SQL must be non-empty text")
    executable = _strip_sql_literals_and_comments(sql)
    statements = [item.strip() for item in executable.split(";") if item.strip()]
    if len(statements) != 1:
        raise WarehouseSecurityError("exactly one SQL statement is allowed per build step")
    tokens = re.findall(r"[A-Za-z_][A-Za-z0-9_]*", statements[0].upper())
    if not tokens:
        raise WarehouseSecurityError("SQL contains no executable keyword")
    forbidden = _FORBIDDEN_SQL.intersection(tokens)
    if forbidden:
        raise WarehouseSecurityError(f"SQL contains forbidden operation: {sorted(forbidden)[0]}")
    if read_only:
        if tokens[0] not in {"SELECT", "WITH", "EXPLAIN"}:
            raise WarehouseSecurityError("test query must be read-only")
        return
    if tokens[0] not in _ALLOWED_SQL_HEADS:
        raise WarehouseSecurityError("build SQL must begin with restricted DDL or DML")
    if tokens[0] in {"ALTER", "DROP"}:
        if len(tokens) < 2 or tokens[1] not in {"TABLE", "VIEW"}:
            raise WarehouseSecurityError("build DDL may only target tables or views")
    if tokens[0] == "CREATE":
        offset = 1
        if tokens[offset:offset + 2] == ["OR", "REPLACE"]:
            offset += 2
        if len(tokens) <= offset or tokens[offset] not in {"TABLE", "VIEW"}:
            raise WarehouseSecurityError("build DDL may only create tables or views")
    if tokens[0] == "INSERT" and (len(tokens) < 2 or tokens[1] != "INTO"):
        raise WarehouseSecurityError("INSERT build SQL must include INTO")


@dataclass(frozen=True, slots=True)
class BuildProject:
    project_id: str
    workspace: Path
    display_name: str = ""

    def __post_init__(self) -> None:
        _require_id(self.project_id, "project_id")
        raw_workspace = Path(self.workspace)
        if not raw_workspace.is_absolute():
            raise PlanValidationError("project workspace must be absolute")
        workspace = raw_workspace.resolve()
        object.__setattr__(self, "workspace", workspace)


@dataclass(frozen=True, slots=True)
class SourceProfile:
    source_id: str
    source_kind: str
    location: str
    fingerprint: str
    schema: Mapping[str, Any] = field(default_factory=dict)
    read_only: bool = True
    sql_namespace: str = ""

    def __post_init__(self) -> None:
        _require_id(self.source_id, "source_id")
        if not all(isinstance(value, str) and value for value in (self.source_kind, self.location, self.fingerprint)):
            raise PlanValidationError("source profile requires kind, location, and fingerprint")
        if self.read_only is not True:
            raise PlanValidationError("external sources are always read-only")
        if not isinstance(self.schema, Mapping):
            raise PlanValidationError("source schema must be a mapping")
        namespace = self.sql_namespace or _source_namespace(self.source_id)
        _require_name(namespace, "source SQL namespace")
        if namespace != _source_namespace(self.source_id):
            raise PlanValidationError("source SQL namespace must match its deterministic source identifier")
        object.__setattr__(self, "schema", _freeze_json_value(self.schema))
        object.__setattr__(self, "sql_namespace", namespace)


@dataclass(frozen=True, slots=True)
class ModelSpec:
    model_id: str
    target_name: str
    sql: str
    depends_on: tuple[str, ...] = ()
    layer: str = "core"
    grain: str = ""

    def __post_init__(self) -> None:
        _require_id(self.model_id, "model_id")
        _require_name(self.target_name, "target_name")
        if not isinstance(self.layer, str) or not self.layer:
            raise PlanValidationError("model layer must be non-empty")
        if not isinstance(self.depends_on, Sequence) or isinstance(self.depends_on, str):
            raise PlanValidationError("model dependencies must be a sequence")
        if any(not isinstance(item, str) for item in self.depends_on):
            raise PlanValidationError("model dependencies must be strings")
        object.__setattr__(self, "depends_on", tuple(self.depends_on))
        _validate_restricted_sql(self.sql)

    @property
    def sql_digest(self) -> str:
        return _sha256(self.sql)


@dataclass(frozen=True, slots=True)
class BuildStep:
    step_id: str
    model_id: str
    ordinal: int
    sql_digest: str

    def __post_init__(self) -> None:
        _require_id(self.step_id, "step_id")
        _require_id(self.model_id, "model_id")
        if type(self.ordinal) is not int or self.ordinal < 1:
            raise PlanValidationError("step ordinal must be positive")
        if not re.fullmatch(r"[0-9a-f]{64}", self.sql_digest):
            raise PlanValidationError("step SQL digest must be SHA-256")


@dataclass(frozen=True, slots=True)
class BuildTest:
    test_id: str
    kind: BuildTestKind
    target_name: str
    column_names: tuple[str, ...] = ()
    config: Mapping[str, Any] = field(default_factory=dict)
    severity: TestSeverity = TestSeverity.ERROR

    def __post_init__(self) -> None:
        _require_id(self.test_id, "test_id")
        _require_name(self.target_name, "test target_name")
        if not isinstance(self.kind, BuildTestKind) or not isinstance(self.severity, TestSeverity):
            raise PlanValidationError("test kind and severity must be typed enums")
        if not isinstance(self.column_names, Sequence) or isinstance(self.column_names, str):
            raise PlanValidationError("test column_names must be a sequence")
        for column in self.column_names:
            _require_name(column, "test column name")
        if self.kind in {BuildTestKind.NOT_NULL, BuildTestKind.UNIQUE} and not self.column_names:
            raise PlanValidationError(f"{self.kind.value} test requires at least one column")
        if not isinstance(self.config, Mapping):
            raise PlanValidationError("test config must be a mapping")
        object.__setattr__(self, "column_names", tuple(self.column_names))
        object.__setattr__(self, "config", _freeze_json_value(self.config))


@dataclass(frozen=True, slots=True)
class BuildPlan:
    plan_id: str
    project_id: str
    revision: int
    objective: str
    source_profiles: tuple[SourceProfile, ...]
    models: tuple[ModelSpec, ...]
    steps: tuple[BuildStep, ...]
    tests: tuple[BuildTest, ...]
    rollback_description: str
    digest: str = ""

    def __post_init__(self) -> None:
        _require_id(self.plan_id, "plan_id")
        _require_id(self.project_id, "project_id")
        if type(self.revision) is not int or self.revision < 1:
            raise PlanValidationError("plan revision must be a positive integer")
        if not isinstance(self.objective, str) or not self.objective.strip():
            raise PlanValidationError("plan objective must be non-empty")
        if not self.models or not self.steps or not self.tests:
            raise PlanValidationError("plan requires models, steps, and at least one test")
        if not isinstance(self.rollback_description, str) or not self.rollback_description.strip():
            raise PlanValidationError("plan requires a rollback description")
        for field_name, values, value_type in (
            ("source_profiles", self.source_profiles, SourceProfile),
            ("models", self.models, ModelSpec),
            ("steps", self.steps, BuildStep),
            ("tests", self.tests, BuildTest),
        ):
            if not isinstance(values, Sequence) or isinstance(values, str) or not all(
                isinstance(item, value_type) for item in values
            ):
                raise PlanValidationError(f"plan {field_name} must contain typed values")
            object.__setattr__(self, field_name, tuple(values))
        source_ids = tuple(source.source_id for source in self.source_profiles)
        test_ids = tuple(test.test_id for test in self.tests)
        if len(source_ids) != len(set(source_ids)):
            raise PlanValidationError("source profile identifiers must be unique")
        if len(test_ids) != len(set(test_ids)):
            raise PlanValidationError("test identifiers must be unique")
        model_ids = tuple(model.model_id for model in self.models)
        step_model_ids = tuple(step.model_id for step in self.steps)
        if len(model_ids) != len(set(model_ids)) or len(step_model_ids) != len(set(step_model_ids)):
            raise PlanValidationError("model and step identifiers must be unique")
        if set(model_ids) != set(step_model_ids):
            raise PlanValidationError("each model must have exactly one build step")
        if tuple(step.ordinal for step in self.steps) != tuple(range(1, len(self.steps) + 1)):
            raise PlanValidationError("build steps must have contiguous ordinals")
        model_by_id = {model.model_id: model for model in self.models}
        for step in self.steps:
            if step.sql_digest != model_by_id[step.model_id].sql_digest:
                raise PlanValidationError("step digest does not match its model SQL")
        _validate_model_dag(self.models, self.steps)
        expected = self.compute_digest()
        if self.digest and self.digest != expected:
            raise PlanValidationError("BuildPlan digest does not match canonical content")
        object.__setattr__(self, "digest", expected)

    def canonical_payload(self) -> Mapping[str, Any]:
        return {
            "plan_id": self.plan_id,
            "project_id": self.project_id,
            "revision": self.revision,
            "objective": self.objective,
            "source_profiles": [
                {
                    "source_id": item.source_id,
                    "source_kind": item.source_kind,
                    "location": item.location,
                    "fingerprint": item.fingerprint,
                    "schema": _json_value(item.schema),
                    "read_only": item.read_only,
                    "sql_namespace": item.sql_namespace,
                }
                for item in sorted(self.source_profiles, key=lambda value: value.source_id)
            ],
            "models": [
                {
                    "model_id": item.model_id,
                    "target_name": item.target_name,
                    "sql": item.sql,
                    "depends_on": list(item.depends_on),
                    "layer": item.layer,
                    "grain": item.grain,
                }
                for item in self.models
            ],
            "steps": [
                {
                    "step_id": item.step_id,
                    "model_id": item.model_id,
                    "ordinal": item.ordinal,
                    "sql_digest": item.sql_digest,
                }
                for item in self.steps
            ],
            "tests": [
                {
                    "test_id": item.test_id,
                    "kind": item.kind.value,
                    "target_name": item.target_name,
                    "column_names": list(item.column_names),
                    "config": _json_value(item.config),
                    "severity": item.severity.value,
                }
                for item in sorted(self.tests, key=lambda value: value.test_id)
            ],
            "rollback_description": self.rollback_description,
        }

    def canonical_json(self) -> str:
        return _canonical_json(self.canonical_payload())

    def compute_digest(self) -> str:
        return _sha256(self.canonical_json())


def _validate_model_dag(models: Sequence[ModelSpec], steps: Sequence[BuildStep]) -> None:
    order = {step.model_id: step.ordinal for step in steps}
    known = set(order)
    for model in models:
        if len(model.depends_on) != len(set(model.depends_on)):
            raise PlanValidationError(f"model {model.model_id} has duplicate dependencies")
        for dependency in model.depends_on:
            if dependency not in known:
                raise PlanValidationError(f"model {model.model_id} depends on unknown model {dependency}")
            if order[dependency] >= order[model.model_id]:
                raise PlanValidationError("build steps must be topologically ordered")


@dataclass(frozen=True, slots=True)
class ApprovalRecord:
    approval_id: str
    project_id: str
    plan_id: str
    plan_revision: int
    plan_digest: str
    decision: ApprovalDecision
    actor_id: str
    reason: str = ""
    recorded_at: str = field(default_factory=_utc_now)

    def __post_init__(self) -> None:
        for value, label in ((self.approval_id, "approval_id"), (self.project_id, "project_id"), (self.plan_id, "plan_id"), (self.actor_id, "actor_id")):
            _require_id(value, label)
        if type(self.plan_revision) is not int or self.plan_revision < 1:
            raise PlanValidationError("approval plan revision must be positive")
        if not re.fullmatch(r"[0-9a-f]{64}", self.plan_digest):
            raise PlanValidationError("approval plan digest must be SHA-256")
        if not isinstance(self.decision, ApprovalDecision):
            raise PlanValidationError("approval decision must be typed")

    def matches(self, plan: BuildPlan) -> bool:
        return (
            self.decision is ApprovalDecision.APPROVE
            and self.project_id == plan.project_id
            and self.plan_id == plan.plan_id
            and self.plan_revision == plan.revision
            and self.plan_digest == plan.digest
        )


@dataclass(frozen=True, slots=True)
class TestResult:
    test_id: str
    passed: bool
    severity: TestSeverity
    summary: str
    details: Mapping[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        _require_id(self.test_id, "test_id")
        if not isinstance(self.passed, bool) or not isinstance(self.severity, TestSeverity):
            raise PlanValidationError("test result fields are invalid")
        if not isinstance(self.summary, str) or not self.summary.strip():
            raise PlanValidationError("test result summary must be non-empty")
        if not isinstance(self.details, Mapping):
            raise PlanValidationError("test result details must be a mapping")
        object.__setattr__(self, "details", _freeze_json_value(self.details))


@dataclass(frozen=True, slots=True)
class WarehouseArtifact:
    """A connection descriptor for Investigation Graph, never a live connection."""

    project_id: str
    artifact_id: str
    warehouse_path: str
    dialect: str
    plan_id: str
    plan_revision: int
    plan_digest: str
    published_at: str

    def investigation_db_config(self) -> Mapping[str, str]:
        """Return the minimal read-only connector descriptor for Investigation."""
        return MappingProxyType(
            {
                "dialect": self.dialect,
                "file": self.warehouse_path,
            }
        )


@dataclass(frozen=True, slots=True)
class BuildRunState:
    run_id: str
    project_id: str
    plan_id: str
    plan_revision: int
    plan_digest: str
    phase: BuildRunPhase
    outcome: BuildOutcome
    approval: ApprovalRecord
    staging_path: str | None = None
    test_results: tuple[TestResult, ...] = ()
    artifact: WarehouseArtifact | None = None
    diagnostics: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        for value, label in ((self.run_id, "run_id"), (self.project_id, "project_id"), (self.plan_id, "plan_id")):
            _require_id(value, label)
        if self.approval.project_id != self.project_id or self.approval.plan_id != self.plan_id:
            raise PlanValidationError("run approval identity does not match run")
        if not isinstance(self.test_results, Sequence) or isinstance(self.test_results, str) or not all(
            isinstance(result, TestResult) for result in self.test_results
        ):
            raise PlanValidationError("run test results must be typed values")
        if not isinstance(self.diagnostics, Sequence) or isinstance(self.diagnostics, str) or not all(
            isinstance(item, str) for item in self.diagnostics
        ):
            raise PlanValidationError("run diagnostics must be strings")
        object.__setattr__(self, "test_results", tuple(self.test_results))
        object.__setattr__(self, "diagnostics", tuple(self.diagnostics))


@dataclass(frozen=True, slots=True)
class OperationReceipt:
    receipt_id: str
    idempotency_key: str
    operation: str
    project_id: str
    plan_digest: str | None
    run_id: str | None
    outcome: BuildOutcome


class WarehouseTestContext:
    """Narrow read-only query façade for trusted injected custom test runners."""

    def __init__(self, connection: Any) -> None:
        self._connection = connection

    def query(self, sql: str) -> tuple[tuple[Any, ...], ...]:
        _validate_restricted_sql(sql, read_only=True)
        return tuple(tuple(row) for row in self._connection.execute(sql).fetchall())


@runtime_checkable
class SourceMaterializer(Protocol):
    """Trusted composition boundary that exposes a declared source to staging SQL."""

    def materialize(
        self,
        connection: Any,
        *,
        project: BuildProject,
        source: SourceProfile,
    ) -> None:
        ...


# SourceAdapter is retained as a descriptive alias for composition roots that
# use "adapter" terminology. Both names deliberately expose the same boundary.
SourceAdapter = SourceMaterializer


class LocalDuckDBSourceMaterializer:
    """Attach explicitly declared local DuckDB files as code-owned read-only sources."""

    def materialize(
        self,
        connection: Any,
        *,
        project: BuildProject,
        source: SourceProfile,
    ) -> None:
        if source.source_kind not in _LOCAL_DUCKDB_SOURCE_KINDS:
            raise WarehouseSecurityError(
                f"source {source.source_id} has unsupported source_kind for local DuckDB materialization"
            )
        raw_path = Path(source.location)
        if not raw_path.is_absolute():
            raise WarehouseSecurityError(f"source {source.source_id} location must be an absolute path")
        try:
            source_path = raw_path.resolve(strict=True)
        except FileNotFoundError as error:
            raise WarehouseSecurityError(f"source {source.source_id} DuckDB file does not exist") from error
        if source_path.suffix != ".duckdb" or not source_path.is_file():
            raise WarehouseSecurityError(f"source {source.source_id} must reference an existing .duckdb file")
        if any(_paths_overlap(source_path, managed) for managed in _managed_roots(project)):
            raise WarehouseSecurityError(
                f"source {source.source_id} must not overlap the managed warehouse workspace"
            )
        # The path and namespace come from validated code-owned metadata; model
        # SQL never issues ATTACH and cannot upgrade this attachment to writable.
        escaped_path = str(source_path).replace("'", "''")
        connection.execute(f"ATTACH '{escaped_path}' AS {source.sql_namespace} (READ_ONLY)")


CustomTestRunner = Callable[[WarehouseTestContext, BuildTest], TestResult]


class WarehouseBuildGraph:
    """Code-controlled local DuckDB build lifecycle.

    Callers may create plans through ``warehouse.plan``-equivalent methods.
    The graph itself owns all ``warehouse.write`` side effects and never returns
    a DuckDB connection to a model-facing caller.
    """

    def __init__(
        self,
        *,
        custom_tests: Mapping[str, CustomTestRunner] | None = None,
        source_materializer: SourceMaterializer | None = None,
    ) -> None:
        self._custom_tests = dict(custom_tests or {})
        self._source_materializer = source_materializer or LocalDuckDBSourceMaterializer()
        if not isinstance(self._source_materializer, SourceMaterializer):
            raise TypeError("source_materializer must implement SourceMaterializer")
        self._projects: dict[str, BuildProject] = {}
        self._approvals: dict[str, ApprovalRecord] = {}
        self._receipts: dict[str, OperationReceipt] = {}
        self._idempotent_results: dict[str, BuildRunState | WarehouseArtifact] = {}
        self._published: dict[str, WarehouseArtifact] = {}
        self._lock = threading.RLock()

    @staticmethod
    def plan_capability() -> str:
        return _PLAN_CAPABILITY

    @staticmethod
    def write_capability() -> str:
        return _WRITE_CAPABILITY

    def register_project(self, project: BuildProject) -> BuildProject:
        """Register the only workspace in which this graph may create DB files."""
        with self._lock:
            existing = self._projects.get(project.project_id)
            if existing is not None and existing != project:
                raise WarehouseSecurityError("project_id is already bound to another workspace")
            for directory in ("staging", "published", "backup"):
                _safe_child(project.workspace, directory).mkdir(parents=True, exist_ok=True)
            self._projects[project.project_id] = project
            return project

    def profile(self, project_id: str, sources: Sequence[SourceProfile]) -> tuple[SourceProfile, ...]:
        """Validate immutable source metadata without opening or writing external sources."""
        self._project(project_id)
        if not isinstance(sources, Sequence) or isinstance(sources, str) or not all(
            isinstance(source, SourceProfile) for source in sources
        ):
            raise PlanValidationError("sources must contain SourceProfile values")
        profiles = tuple(sources)
        ids = [source.source_id for source in profiles]
        if len(ids) != len(set(ids)):
            raise PlanValidationError("source profile identifiers must be unique")
        return profiles

    def architect(
        self,
        *,
        project_id: str,
        objective: str,
        sources: Sequence[SourceProfile],
        models: Sequence[ModelSpec],
        tests: Sequence[BuildTest],
        rollback_description: str,
        plan_id: str | None = None,
    ) -> BuildPlan:
        """Create a deterministic, side-effect-free BuildPlan proposal."""
        profiles = self.profile(project_id, sources)
        ordered_models = _topological_models(tuple(models))
        steps = tuple(
            BuildStep(
                step_id=f"step-{model.model_id}",
                model_id=model.model_id,
                ordinal=index,
                sql_digest=model.sql_digest,
            )
            for index, model in enumerate(ordered_models, start=1)
        )
        return BuildPlan(
            plan_id=plan_id or f"plan-{uuid.uuid4().hex}",
            project_id=project_id,
            revision=1,
            objective=objective,
            source_profiles=profiles,
            models=ordered_models,
            steps=steps,
            tests=tuple(tests),
            rollback_description=rollback_description,
        )

    def edit(
        self,
        plan: BuildPlan,
        *,
        actor_id: str,
        reason: str,
        objective: str | None = None,
        sources: Sequence[SourceProfile] | None = None,
        models: Sequence[ModelSpec] | None = None,
        tests: Sequence[BuildTest] | None = None,
        rollback_description: str | None = None,
    ) -> tuple[BuildPlan, ApprovalRecord]:
        """Record an edit decision and issue a new revision with no live approval."""
        self._project(plan.project_id)
        edit_record = self._record_decision(plan, ApprovalDecision.EDIT, actor_id, reason)
        revised_models = _topological_models(tuple(models) if models is not None else plan.models)
        revised_steps = tuple(
            BuildStep(f"step-{model.model_id}", model.model_id, index, model.sql_digest)
            for index, model in enumerate(revised_models, start=1)
        )
        revised = BuildPlan(
            plan_id=plan.plan_id,
            project_id=plan.project_id,
            revision=plan.revision + 1,
            objective=objective if objective is not None else plan.objective,
            source_profiles=self.profile(plan.project_id, sources) if sources is not None else plan.source_profiles,
            models=revised_models,
            steps=revised_steps,
            tests=tuple(tests) if tests is not None else plan.tests,
            rollback_description=rollback_description if rollback_description is not None else plan.rollback_description,
        )
        return revised, edit_record

    def approve(self, plan: BuildPlan, *, actor_id: str, reason: str = "") -> ApprovalRecord:
        return self._record_decision(plan, ApprovalDecision.APPROVE, actor_id, reason)

    def reject(self, plan: BuildPlan, *, actor_id: str, reason: str) -> ApprovalRecord:
        return self._record_decision(plan, ApprovalDecision.REJECT, actor_id, reason)

    def stage(self, plan: BuildPlan, approval: ApprovalRecord, *, idempotency_key: str) -> BuildRunState:
        """Build an approved plan in an isolated, managed staging DuckDB file."""
        with self._lock:
            cached = self._idempotent(idempotency_key, "stage", plan.project_id, plan.digest)
            if cached is not None:
                if not isinstance(cached, BuildRunState):
                    raise IdempotencyConflictError("idempotency key belongs to a different result kind")
                return cached
            self._require_live_approval(plan, approval)
            project = self._project(plan.project_id)
            run_id = f"build-{uuid.uuid4().hex}"
            stage_path = self._staging_path(project, run_id)
            try:
                self._execute_stage(project, plan, stage_path)
                run = BuildRunState(
                    run_id=run_id,
                    project_id=plan.project_id,
                    plan_id=plan.plan_id,
                    plan_revision=plan.revision,
                    plan_digest=plan.digest,
                    phase=BuildRunPhase.STAGED,
                    outcome=BuildOutcome.STAGED,
                    approval=approval,
                    staging_path=str(stage_path),
                )
            except Exception as error:  # Keep the failure inspectable without publishing any file.
                stage_path.unlink(missing_ok=True)
                run = BuildRunState(
                    run_id=run_id,
                    project_id=plan.project_id,
                    plan_id=plan.plan_id,
                    plan_revision=plan.revision,
                    plan_digest=plan.digest,
                    phase=BuildRunPhase.FAILED,
                    outcome=BuildOutcome.STAGE_FAILED,
                    approval=approval,
                    diagnostics=(f"{type(error).__name__}: {error}",),
                )
            self._remember(idempotency_key, "stage", plan.project_id, plan.digest, run)
            return run

    def test(self, run: BuildRunState, plan: BuildPlan, *, idempotency_key: str) -> BuildRunState:
        """Run plan data tests against staging. Error failures make publishing impossible."""
        with self._lock:
            cached = self._idempotent(idempotency_key, "test", run.project_id, run.plan_digest)
            if cached is not None:
                if not isinstance(cached, BuildRunState):
                    raise IdempotencyConflictError("idempotency key belongs to a different result kind")
                return cached
            self._validate_run_plan(run, plan, expected_phase=BuildRunPhase.STAGED)
            stage_path = self._managed_existing_path(self._project(run.project_id), run.staging_path, "staging")
            results = self._run_tests(stage_path, plan.tests)
            blocking = any(not result.passed and result.severity is TestSeverity.ERROR for result in results)
            next_run = replace(
                run,
                phase=BuildRunPhase.FAILED if blocking else BuildRunPhase.TESTED,
                outcome=BuildOutcome.TEST_FAILED if blocking else BuildOutcome.TEST_PASSED,
                test_results=results,
            )
            self._remember(idempotency_key, "test", run.project_id, run.plan_digest, next_run)
            return next_run

    def publish(self, run: BuildRunState, plan: BuildPlan, *, idempotency_key: str) -> BuildRunState:
        """Atomically replace the managed published warehouse after successful tests."""
        with self._lock:
            cached = self._idempotent(idempotency_key, "publish", run.project_id, run.plan_digest)
            if cached is not None:
                if not isinstance(cached, BuildRunState):
                    raise IdempotencyConflictError("idempotency key belongs to a different result kind")
                return cached
            self._validate_run_plan(run, plan, expected_phase=BuildRunPhase.TESTED)
            self._validate_test_results(run, plan)
            project = self._project(run.project_id)
            staged = self._managed_existing_path(project, run.staging_path, "staging")
            published = self._published_path(project)
            backup = self._backup_path(project, run.run_id)
            artifact = WarehouseArtifact(
                project_id=run.project_id,
                artifact_id=f"warehouse-{run.run_id}",
                warehouse_path=str(published),
                dialect="duckdb",
                plan_id=plan.plan_id,
                plan_revision=plan.revision,
                plan_digest=plan.digest,
                published_at=_utc_now(),
            )
            prior_manifest = self._read_manifest_bytes(project)
            had_published = published.exists()
            self._atomic_publish(staged, published, backup)
            try:
                self._write_published_manifest(project, artifact)
            except Exception as error:
                self._restore_failed_publish(
                    staged=staged,
                    published=published,
                    backup=backup,
                    had_published=had_published,
                    manifest_path=self._manifest_path(project),
                    prior_manifest=prior_manifest,
                )
                raise WarehouseBuildError("published warehouse manifest could not be committed") from error
            self._published[run.project_id] = artifact
            next_run = replace(run, phase=BuildRunPhase.PUBLISHED, outcome=BuildOutcome.PUBLISHED, artifact=artifact)
            self._remember(idempotency_key, "publish", run.project_id, run.plan_digest, next_run)
            return next_run

    def rollback(self, project_id: str, *, idempotency_key: str) -> WarehouseArtifact:
        """Restore the newest managed backup without touching an external source."""
        with self._lock:
            cached = self._idempotent(idempotency_key, "rollback", project_id, None)
            if cached is not None:
                if not isinstance(cached, WarehouseArtifact):
                    raise IdempotencyConflictError("idempotency key belongs to a different result kind")
                return cached
            project = self._project(project_id)
            backup_dir = _safe_child(project.workspace, "backup")
            candidates = sorted(backup_dir.glob("*.duckdb"), key=lambda item: item.stat().st_mtime_ns, reverse=True)
            if not candidates:
                raise BuildStateError("no managed warehouse backup is available")
            backup = self._managed_existing_path(project, str(candidates[0]), "backup")
            published = self._published_path(project)
            displaced = self._backup_path(project, f"rollback-{uuid.uuid4().hex}")
            prior_manifest = self._read_manifest_bytes(project)
            had_published = published.exists()
            try:
                if published.exists():
                    os.replace(published, displaced)
                os.replace(backup, published)
            except OSError as error:
                if displaced.exists() and not published.exists():
                    os.replace(displaced, published)
                raise WarehouseBuildError("rollback could not replace the published warehouse") from error
            artifact = WarehouseArtifact(
                project_id=project_id,
                artifact_id=f"warehouse-rollback-{uuid.uuid4().hex}",
                warehouse_path=str(published),
                dialect="duckdb",
                # Existing backups predate durable manifests; do not claim a
                # plan provenance we cannot verify from the restored file.
                plan_id="rollback",
                plan_revision=0,
                plan_digest="0" * 64,
                published_at=_utc_now(),
            )
            try:
                self._write_published_manifest(project, artifact)
            except Exception as error:
                self._restore_failed_rollback(
                    backup=backup,
                    published=published,
                    displaced=displaced,
                    had_published=had_published,
                    manifest_path=self._manifest_path(project),
                    prior_manifest=prior_manifest,
                )
                raise WarehouseBuildError("rollback manifest could not be committed") from error
            self._published[project_id] = artifact
            self._remember(idempotency_key, "rollback", project_id, None, artifact, BuildOutcome.ROLLED_BACK)
            return artifact

    def investigation_artifact(self, project_id: str) -> WarehouseArtifact:
        """Return published connection metadata, not a live DuckDB connection."""
        with self._lock:
            project = self._project(project_id)
            artifact = self._published.get(project_id)
            if artifact is None:
                artifact = self._load_published_manifest(project)
                self._published[project_id] = artifact
            return artifact

    def _record_decision(
        self,
        plan: BuildPlan,
        decision: ApprovalDecision,
        actor_id: str,
        reason: str,
    ) -> ApprovalRecord:
        self._project(plan.project_id)
        if decision is not ApprovalDecision.APPROVE and not reason.strip():
            raise PlanValidationError("edit and reject decisions require a reason")
        record = ApprovalRecord(
            approval_id=f"approval-{uuid.uuid4().hex}",
            project_id=plan.project_id,
            plan_id=plan.plan_id,
            plan_revision=plan.revision,
            plan_digest=plan.digest,
            decision=decision,
            actor_id=actor_id,
            reason=reason,
        )
        with self._lock:
            self._approvals[plan.plan_id] = record
        return record

    def _require_live_approval(self, plan: BuildPlan, approval: ApprovalRecord) -> None:
        current = self._approvals.get(plan.plan_id)
        if current != approval or not approval.matches(plan):
            raise ApprovalRequiredError("stage requires approval bound to this project, revision, and digest")

    def _project(self, project_id: str) -> BuildProject:
        _require_id(project_id, "project_id")
        try:
            return self._projects[project_id]
        except KeyError as error:
            raise WarehouseSecurityError("project has not registered a managed workspace") from error

    @staticmethod
    def _staging_path(project: BuildProject, run_id: str) -> Path:
        _require_id(run_id, "run_id")
        return _safe_child(project.workspace, "staging", f"{run_id}.duckdb")

    @staticmethod
    def _published_path(project: BuildProject) -> Path:
        return _safe_child(project.workspace, "published", "warehouse.duckdb")

    @staticmethod
    def _manifest_path(project: BuildProject) -> Path:
        return _safe_child(project.workspace, "published", _PUBLISHED_MANIFEST_NAME)

    @staticmethod
    def _backup_path(project: BuildProject, label: str) -> Path:
        _require_id(label, "backup label")
        return _safe_child(project.workspace, "backup", f"{label}.duckdb")

    @staticmethod
    def _managed_existing_path(project: BuildProject, value: str | None, directory: str) -> Path:
        if not value:
            raise BuildStateError("build state has no managed staging artifact")
        expected_parent = _safe_child(project.workspace, directory)
        path = Path(value).resolve()
        try:
            path.relative_to(expected_parent)
        except ValueError as error:
            raise WarehouseSecurityError("build artifact is outside its managed directory") from error
        if path.suffix != ".duckdb" or not path.is_file():
            raise BuildStateError("managed DuckDB artifact does not exist")
        return path

    def _execute_stage(self, project: BuildProject, plan: BuildPlan, stage_path: Path) -> None:
        import duckdb

        stage_path.parent.mkdir(parents=True, exist_ok=True)
        stage_path = _safe_child(project.workspace, "staging", stage_path.name)
        connection = duckdb.connect(str(stage_path))
        try:
            for source in sorted(plan.source_profiles, key=lambda item: item.source_id):
                self._source_materializer.materialize(connection, project=project, source=source)
            for step in plan.steps:
                model = next(item for item in plan.models if item.model_id == step.model_id)
                _validate_restricted_sql(model.sql)
                connection.execute(model.sql)
        finally:
            connection.close()

    def _run_tests(self, stage_path: Path, tests: Sequence[BuildTest]) -> tuple[TestResult, ...]:
        import duckdb

        connection = duckdb.connect(str(stage_path), read_only=True)
        try:
            context = WarehouseTestContext(connection)
            return tuple(self._run_one_test(context, item) for item in tests)
        finally:
            connection.close()

    def _run_one_test(self, context: WarehouseTestContext, test: BuildTest) -> TestResult:
        try:
            if test.kind is BuildTestKind.CUSTOM:
                runner = self._custom_tests.get(test.test_id)
                if runner is None:
                    raise BuildStateError(f"no custom test runner registered for {test.test_id}")
                result = runner(context, test)
                if result.test_id != test.test_id:
                    raise BuildStateError("custom test result must retain the declared test_id")
                return result
            if test.kind is BuildTestKind.ROW_COUNT:
                return self._row_count_test(context, test)
            if test.kind is BuildTestKind.NOT_NULL:
                return self._not_null_test(context, test)
            if test.kind is BuildTestKind.UNIQUE:
                return self._unique_test(context, test)
            if test.kind is BuildTestKind.RECONCILIATION:
                return self._reconciliation_test(context, test)
            raise BuildStateError(f"unsupported test kind: {test.kind.value}")
        except Exception as error:  # Test errors are test results, never a publish bypass.
            return TestResult(test.test_id, False, test.severity, f"test execution failed: {error}")

    @staticmethod
    def _row_count_test(context: WarehouseTestContext, test: BuildTest) -> TestResult:
        count = int(context.query(f"SELECT COUNT(*) FROM {test.target_name}")[0][0])
        minimum = test.config.get("min")
        maximum = test.config.get("max")
        valid = (minimum is None or count >= minimum) and (maximum is None or count <= maximum)
        return TestResult(test.test_id, valid, test.severity, f"row count is {count}", {"row_count": count})

    @staticmethod
    def _not_null_test(context: WarehouseTestContext, test: BuildTest) -> TestResult:
        condition = " OR ".join(f"{column} IS NULL" for column in test.column_names)
        count = int(context.query(f"SELECT COUNT(*) FROM {test.target_name} WHERE {condition}")[0][0])
        return TestResult(test.test_id, count == 0, test.severity, f"null violations: {count}", {"violations": count})

    @staticmethod
    def _unique_test(context: WarehouseTestContext, test: BuildTest) -> TestResult:
        columns = ", ".join(test.column_names)
        rows = context.query(
            f"SELECT COUNT(*) FROM (SELECT {columns} FROM {test.target_name} "
            f"GROUP BY {columns} HAVING COUNT(*) > 1) AS duplicate_keys"
        )
        count = int(rows[0][0])
        return TestResult(test.test_id, count == 0, test.severity, f"duplicate keys: {count}", {"violations": count})

    @staticmethod
    def _reconciliation_test(context: WarehouseTestContext, test: BuildTest) -> TestResult:
        left_sql = test.config.get("left_sql")
        right_sql = test.config.get("right_sql")
        if not isinstance(left_sql, str) or not isinstance(right_sql, str):
            raise PlanValidationError("reconciliation test requires left_sql and right_sql")
        left = context.query(left_sql)
        right = context.query(right_sql)
        passed = left == right
        return TestResult(test.test_id, passed, test.severity, "reconciliation matched" if passed else "reconciliation mismatch", {"left": left, "right": right})

    @staticmethod
    def _manifest_payload(artifact: WarehouseArtifact) -> Mapping[str, Any]:
        """Persist only stable connection metadata, never source paths or credentials."""
        return {
            "schema_version": _PUBLISHED_MANIFEST_VERSION,
            "project_id": artifact.project_id,
            "artifact_id": artifact.artifact_id,
            "warehouse_file": "warehouse.duckdb",
            "dialect": artifact.dialect,
            "plan_id": artifact.plan_id,
            "plan_revision": artifact.plan_revision,
            "plan_digest": artifact.plan_digest,
            "published_at": artifact.published_at,
        }

    def _write_published_manifest(self, project: BuildProject, artifact: WarehouseArtifact) -> None:
        payload = _canonical_json(self._manifest_payload(artifact)).encode("utf-8")
        self._write_atomic_bytes(self._manifest_path(project), payload)

    def _load_published_manifest(self, project: BuildProject) -> WarehouseArtifact:
        manifest_path = self._manifest_path(project)
        published = self._published_path(project)
        if not manifest_path.is_file() or not published.is_file():
            raise BuildStateError("project has no published warehouse manifest")
        try:
            payload = json.loads(manifest_path.read_text(encoding="utf-8"))
        except (OSError, UnicodeDecodeError, json.JSONDecodeError) as error:
            raise BuildStateError("published warehouse manifest is unreadable") from error
        expected_keys = {
            "schema_version",
            "project_id",
            "artifact_id",
            "warehouse_file",
            "dialect",
            "plan_id",
            "plan_revision",
            "plan_digest",
            "published_at",
        }
        if not isinstance(payload, Mapping) or set(payload) != expected_keys:
            raise BuildStateError("published warehouse manifest has an invalid shape")
        try:
            if payload["schema_version"] != _PUBLISHED_MANIFEST_VERSION:
                raise ValueError("unsupported manifest schema")
            if payload["project_id"] != project.project_id or payload["warehouse_file"] != "warehouse.duckdb":
                raise ValueError("manifest project or file does not match the registered workspace")
            if payload["dialect"] != "duckdb":
                raise ValueError("manifest dialect is not duckdb")
            for field_name in ("artifact_id", "plan_id"):
                _require_id(payload[field_name], field_name)
            revision = payload["plan_revision"]
            if type(revision) is not int or revision < 0:
                raise ValueError("manifest revision is invalid")
            digest = payload["plan_digest"]
            if not isinstance(digest, str) or not re.fullmatch(r"[0-9a-f]{64}", digest):
                raise ValueError("manifest digest is invalid")
            published_at = payload["published_at"]
            if not isinstance(published_at, str) or not published_at:
                raise ValueError("manifest timestamp is invalid")
        except (KeyError, TypeError, ValueError, PlanValidationError) as error:
            raise BuildStateError("published warehouse manifest is invalid") from error
        return WarehouseArtifact(
            project_id=project.project_id,
            artifact_id=str(payload["artifact_id"]),
            warehouse_path=str(self._managed_existing_path(project, str(published), "published")),
            dialect="duckdb",
            plan_id=str(payload["plan_id"]),
            plan_revision=int(payload["plan_revision"]),
            plan_digest=str(payload["plan_digest"]),
            published_at=str(payload["published_at"]),
        )

    def _read_manifest_bytes(self, project: BuildProject) -> bytes | None:
        manifest_path = self._manifest_path(project)
        if not manifest_path.exists():
            return None
        if not manifest_path.is_file():
            raise WarehouseSecurityError("published warehouse manifest is not a regular file")
        return manifest_path.read_bytes()

    @staticmethod
    def _write_atomic_bytes(target: Path, payload: bytes) -> None:
        target.parent.mkdir(parents=True, exist_ok=True)
        temporary = target.with_name(f".{target.name}.{uuid.uuid4().hex}.tmp")
        try:
            with open(temporary, "xb") as handle:
                handle.write(payload)
                handle.flush()
                os.fsync(handle.fileno())
            os.replace(temporary, target)
        finally:
            temporary.unlink(missing_ok=True)

    def _restore_manifest(self, manifest_path: Path, prior_manifest: bytes | None) -> None:
        if prior_manifest is None:
            manifest_path.unlink(missing_ok=True)
        else:
            self._write_atomic_bytes(manifest_path, prior_manifest)

    def _restore_failed_publish(
        self,
        *,
        staged: Path,
        published: Path,
        backup: Path,
        had_published: bool,
        manifest_path: Path,
        prior_manifest: bytes | None,
    ) -> None:
        try:
            if published.exists():
                os.replace(published, staged)
            if had_published:
                if not backup.exists():
                    raise WarehouseBuildError("previous published warehouse backup is missing")
                os.replace(backup, published)
            self._restore_manifest(manifest_path, prior_manifest)
        except OSError as error:
            raise WarehouseBuildError("publish recovery after manifest failure failed") from error

    def _restore_failed_rollback(
        self,
        *,
        backup: Path,
        published: Path,
        displaced: Path,
        had_published: bool,
        manifest_path: Path,
        prior_manifest: bytes | None,
    ) -> None:
        try:
            if published.exists():
                os.replace(published, backup)
            if had_published:
                if not displaced.exists():
                    raise WarehouseBuildError("previous published warehouse backup is missing")
                os.replace(displaced, published)
            self._restore_manifest(manifest_path, prior_manifest)
        except OSError as error:
            raise WarehouseBuildError("rollback recovery after manifest failure failed") from error

    @staticmethod
    def _atomic_publish(staged: Path, published: Path, backup: Path) -> None:
        backup.parent.mkdir(parents=True, exist_ok=True)
        moved_previous = False
        try:
            if published.exists():
                os.replace(published, backup)
                moved_previous = True
            os.replace(staged, published)
        except OSError as error:
            if moved_previous and backup.exists() and not published.exists():
                os.replace(backup, published)
            raise WarehouseBuildError("atomic warehouse publish failed") from error

    @staticmethod
    def _validate_test_results(run: BuildRunState, plan: BuildPlan) -> None:
        expected = {test.test_id: test.severity for test in plan.tests}
        actual = {result.test_id: result.severity for result in run.test_results}
        if len(actual) != len(run.test_results) or actual != expected:
            raise BuildStateError("run does not contain the complete declared test results")
        if any(not result.passed and result.severity is TestSeverity.ERROR for result in run.test_results):
            raise BuildStateError("a failing error-level test blocks publication")

    def _validate_run_plan(self, run: BuildRunState, plan: BuildPlan, *, expected_phase: BuildRunPhase) -> None:
        if (
            run.phase is not expected_phase
            or run.project_id != plan.project_id
            or run.plan_id != plan.plan_id
            or run.plan_revision != plan.revision
            or run.plan_digest != plan.digest
            or not run.approval.matches(plan)
        ):
            raise BuildStateError("run is not valid for this plan lifecycle operation")

    def _idempotent(
        self,
        key: str,
        operation: str,
        project_id: str,
        plan_digest: str | None,
    ) -> BuildRunState | WarehouseArtifact | None:
        _require_id(key, "idempotency_key")
        receipt = self._receipts.get(key)
        if receipt is None:
            return None
        if (receipt.operation, receipt.project_id, receipt.plan_digest) != (operation, project_id, plan_digest):
            raise IdempotencyConflictError("idempotency key was already used for another operation")
        return self._idempotent_results[key]

    def _remember(
        self,
        key: str,
        operation: str,
        project_id: str,
        plan_digest: str | None,
        result: BuildRunState | WarehouseArtifact,
        outcome: BuildOutcome | None = None,
    ) -> None:
        self._receipts[key] = OperationReceipt(
            receipt_id=f"receipt-{uuid.uuid4().hex}",
            idempotency_key=key,
            operation=operation,
            project_id=project_id,
            plan_digest=plan_digest,
            run_id=result.run_id if isinstance(result, BuildRunState) else None,
            outcome=outcome or result.outcome,
        )
        self._idempotent_results[key] = result


def _topological_models(models: tuple[ModelSpec, ...]) -> tuple[ModelSpec, ...]:
    """Produce a deterministic DAG order independent of caller list ordering."""
    if not models:
        return ()
    by_id = {model.model_id: model for model in models}
    if len(by_id) != len(models):
        raise PlanValidationError("model identifiers must be unique")
    remaining = {model_id: set(model.depends_on) for model_id, model in by_id.items()}
    ordered: list[ModelSpec] = []
    while remaining:
        ready = sorted(model_id for model_id, deps in remaining.items() if not deps)
        if not ready:
            raise PlanValidationError("model dependencies contain a cycle or unknown model")
        for model_id in ready:
            ordered.append(by_id[model_id])
            del remaining[model_id]
        completed = set(ready)
        for dependencies in remaining.values():
            dependencies.difference_update(completed)
    return tuple(ordered)
