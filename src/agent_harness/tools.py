"""Capability-gated tool execution for the Agent Harness.

This module deliberately owns the boundary between a graph node's declarative
action and an effectful dependency.  Nodes receive a :class:`ToolGateway`, not
database connectors, sandbox runners, or filesystem paths.
"""

from __future__ import annotations

import hashlib
import json
import math
import os
import threading
import time
import uuid
from collections import OrderedDict
from concurrent.futures import Future, ThreadPoolExecutor, TimeoutError
from dataclasses import dataclass, field
from enum import Enum
from pathlib import Path
from types import MappingProxyType
from typing import Any, Callable, FrozenSet, Mapping, Optional, Protocol, Sequence, Tuple, runtime_checkable

from src.agent_harness.protocol import ArtifactRef
from src.services.db_engine import DBConnector
from src.services.sandbox_runner import SandboxRunner
from src.services.sandbox_types import SandboxExecutionRequest
from src.utils.artifact_naming import ArtifactNamer


class Capability(str, Enum):
    """Capabilities granted to a run, never inferred from model output."""

    METADATA_READ = "metadata.read"
    DATA_READ = "data.read"
    COMPUTE_SANDBOX = "compute.sandbox"
    ARTIFACT_WRITE = "artifact.write"
    WAREHOUSE_PLAN = "warehouse.plan"
    WAREHOUSE_WRITE = "warehouse.write"


class ToolRisk(str, Enum):
    """Coarse effect class used by policy, approval, and future audit code."""

    READ_ONLY = "read_only"
    SANDBOXED_COMPUTE = "sandboxed_compute"
    LOCAL_WRITE = "local_write"
    WAREHOUSE_WRITE = "warehouse_write"


class ToolStatus(str, Enum):
    SUCCESS = "success"
    BLOCKED = "blocked"
    ERROR = "error"
    CANCELLED = "cancelled"


def _require_text(value: str, name: str) -> None:
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{name} must be non-empty text")


def _coerce_capabilities(values: Sequence[Capability] | FrozenSet[Capability]) -> FrozenSet[Capability]:
    try:
        return frozenset(Capability(value) for value in values)
    except (TypeError, ValueError) as exc:
        raise ValueError("capabilities must contain Capability values") from exc


@dataclass(frozen=True, slots=True)
class ToolSpec:
    name: str
    capability: Capability
    risk: ToolRisk
    timeout_seconds: float = 30.0
    max_output_bytes: int = 64 * 1024

    def __post_init__(self) -> None:
        _require_text(self.name, "tool.name")
        if not isinstance(self.capability, Capability):
            raise ValueError("tool.capability must be a Capability")
        if not isinstance(self.risk, ToolRisk):
            raise ValueError("tool.risk must be a ToolRisk")
        if (
            not isinstance(self.timeout_seconds, (int, float))
            or isinstance(self.timeout_seconds, bool)
            or not math.isfinite(float(self.timeout_seconds))
            or self.timeout_seconds <= 0
        ):
            raise ValueError("tool.timeout_seconds must be positive")
        if type(self.max_output_bytes) is not int or self.max_output_bytes <= 0:
            raise ValueError("tool.max_output_bytes must be positive")


@dataclass(frozen=True, slots=True)
class ToolRequest:
    project_id: str
    run_id: str
    action_id: str
    tool_name: str
    args: Mapping[str, Any]
    idempotency_key: str

    def __post_init__(self) -> None:
        _require_text(self.project_id, "tool_request.project_id")
        _require_text(self.run_id, "tool_request.run_id")
        _require_text(self.action_id, "tool_request.action_id")
        _require_text(self.tool_name, "tool_request.tool_name")
        _require_text(self.idempotency_key, "tool_request.idempotency_key")
        if not isinstance(self.args, Mapping):
            raise ValueError("tool_request.args must be a mapping")
        object.__setattr__(self, "args", _freeze_value(self.args))


@dataclass(frozen=True, slots=True)
class ToolObservation:
    """A bounded, graph-consumable outcome of one requested tool action."""

    status: ToolStatus
    failure_code: Optional[str] = None
    data: Mapping[str, Any] = field(default_factory=dict)
    artifact_refs: Tuple[ArtifactRef, ...] = ()
    fingerprint: str = ""

    def __post_init__(self) -> None:
        if not isinstance(self.status, ToolStatus):
            raise ValueError("observation.status must be a ToolStatus")
        if self.failure_code is not None:
            _require_text(self.failure_code, "observation.failure_code")
        if not isinstance(self.data, Mapping):
            raise ValueError("observation.data must be a mapping")
        object.__setattr__(self, "data", _freeze_value(self.data))
        if not isinstance(self.artifact_refs, tuple) or not all(
            isinstance(ref, ArtifactRef) for ref in self.artifact_refs
        ):
            raise ValueError("observation.artifact_refs must be a tuple of ArtifactRef")
        if self.fingerprint:
            _require_text(self.fingerprint, "observation.fingerprint")

    @property
    def ok(self) -> bool:
        return self.status is ToolStatus.SUCCESS

    @classmethod
    def success(
        cls,
        *,
        data: Optional[Mapping[str, Any]] = None,
        artifact_refs: Tuple[ArtifactRef, ...] = (),
    ) -> "ToolObservation":
        return cls(status=ToolStatus.SUCCESS, data=data or {}, artifact_refs=artifact_refs)

    @classmethod
    def blocked(cls, failure_code: str, *, data: Optional[Mapping[str, Any]] = None) -> "ToolObservation":
        return cls(status=ToolStatus.BLOCKED, failure_code=failure_code, data=data or {})

    @classmethod
    def error(cls, failure_code: str, *, data: Optional[Mapping[str, Any]] = None) -> "ToolObservation":
        return cls(status=ToolStatus.ERROR, failure_code=failure_code, data=data or {})

    @classmethod
    def cancelled(cls, *, data: Optional[Mapping[str, Any]] = None) -> "ToolObservation":
        return cls(status=ToolStatus.CANCELLED, failure_code="cancelled", data=data or {})


@dataclass(frozen=True, slots=True)
class CapabilityGrant:
    """Run-scoped authority supplied by the Runtime, not by a node or model."""

    project_id: str
    capabilities: FrozenSet[Capability]
    allowed_tools: FrozenSet[str] = frozenset()

    def __post_init__(self) -> None:
        _require_text(self.project_id, "grant.project_id")
        object.__setattr__(self, "capabilities", _coerce_capabilities(self.capabilities))
        if not isinstance(self.allowed_tools, frozenset) or not all(
            isinstance(name, str) and name.strip() for name in self.allowed_tools
        ):
            raise ValueError("grant.allowed_tools must be a frozenset of non-empty names")

    def permits(self, spec: ToolSpec) -> bool:
        return spec.capability in self.capabilities and (
            not self.allowed_tools or spec.name in self.allowed_tools
        )


@dataclass(frozen=True, slots=True)
class ToolPolicy:
    """Deployment-wide constraints that can only narrow a CapabilityGrant."""

    allowed_projects: Optional[FrozenSet[str]] = None
    denied_capabilities: FrozenSet[Capability] = frozenset()
    allowed_risks: FrozenSet[ToolRisk] = frozenset(
        {ToolRisk.READ_ONLY, ToolRisk.SANDBOXED_COMPUTE, ToolRisk.LOCAL_WRITE}
    )
    max_timeout_seconds: float = 120.0
    max_output_bytes: int = 64 * 1024
    max_inflight: int = 128

    def __post_init__(self) -> None:
        if self.allowed_projects is not None:
            if not isinstance(self.allowed_projects, frozenset) or not all(
                isinstance(project_id, str) and project_id.strip()
                for project_id in self.allowed_projects
            ):
                raise ValueError("policy.allowed_projects must be a frozenset of project ids")
        object.__setattr__(self, "denied_capabilities", _coerce_capabilities(self.denied_capabilities))
        try:
            risks = frozenset(ToolRisk(value) for value in self.allowed_risks)
        except (TypeError, ValueError) as exc:
            raise ValueError("policy.allowed_risks must contain ToolRisk values") from exc
        object.__setattr__(self, "allowed_risks", risks)
        if (
            not isinstance(self.max_timeout_seconds, (int, float))
            or isinstance(self.max_timeout_seconds, bool)
            or not math.isfinite(float(self.max_timeout_seconds))
            or self.max_timeout_seconds <= 0
            or type(self.max_output_bytes) is not int
            or self.max_output_bytes <= 0
            or type(self.max_inflight) is not int
            or self.max_inflight <= 0
        ):
            raise ValueError("policy limits must be positive")

    def denial_code(self, request: ToolRequest, grant: CapabilityGrant, spec: ToolSpec) -> Optional[str]:
        if grant.project_id != request.project_id:
            return "project_grant_mismatch"
        if self.allowed_projects is not None and request.project_id not in self.allowed_projects:
            return "project_not_allowed"
        if not grant.permits(spec):
            return "capability_denied"
        if spec.capability in self.denied_capabilities:
            return "capability_denied"
        if spec.risk not in self.allowed_risks:
            return "approval_required"
        return None


@runtime_checkable
class ToolAdapter(Protocol):
    """An adapter owns exactly one real dependency boundary."""

    spec: ToolSpec

    def execute(
        self,
        request: ToolRequest,
        *,
        cancellation_token: Optional[threading.Event] = None,
    ) -> ToolObservation:
        ...


class ToolRegistry:
    """Thread-safe registry; registration happens during composition, not in nodes."""

    def __init__(self, adapters: Sequence[ToolAdapter] = ()) -> None:
        self._lock = threading.RLock()
        self._adapters: dict[str, ToolAdapter] = {}
        for adapter in adapters:
            self.register(adapter)

    def register(self, adapter: ToolAdapter) -> None:
        if not isinstance(adapter, ToolAdapter):
            raise TypeError("adapter must implement ToolAdapter")
        with self._lock:
            if adapter.spec.name in self._adapters:
                raise ValueError(f"tool already registered: {adapter.spec.name}")
            self._adapters[adapter.spec.name] = adapter

    def get(self, name: str) -> Optional[ToolAdapter]:
        with self._lock:
            return self._adapters.get(name)

    def specs(self) -> Tuple[ToolSpec, ...]:
        with self._lock:
            return tuple(adapter.spec for _, adapter in sorted(self._adapters.items()))


@dataclass(slots=True)
class _InflightCall:
    fingerprint: str
    completion: Future[ToolObservation]
    cancellation_token: threading.Event


class ToolGateway:
    """The only synchronous entry point from graph actions to real tools.

    Python cannot safely kill an arbitrary thread.  A timeout therefore returns
    promptly, signals the adapter's cooperative cancellation token, and keeps
    its idempotency slot until the underlying call has actually settled.
    """

    def __init__(
        self,
        registry: ToolRegistry,
        *,
        policy: Optional[ToolPolicy] = None,
        idempotency_capacity: int = 256,
        max_workers: int = 8,
    ) -> None:
        if idempotency_capacity <= 0 or max_workers <= 0:
            raise ValueError("gateway capacities must be positive")
        self._registry = registry
        self._policy = policy or ToolPolicy()
        self._idempotency_capacity = idempotency_capacity
        self._lock = threading.RLock()
        self._cache: OrderedDict[Tuple[str, str, str, str], ToolObservation] = OrderedDict()
        self._inflight: dict[Tuple[str, str, str, str], _InflightCall] = {}
        self._executor = ThreadPoolExecutor(max_workers=max_workers, thread_name_prefix="opsmind-tool")
        self._closed = False

    def execute(
        self,
        request: ToolRequest,
        *,
        grant: CapabilityGrant,
        cancellation_token: Optional[threading.Event] = None,
    ) -> ToolObservation:
        """Authorize, de-duplicate, invoke, and normalize one tool request."""
        if cancellation_token is not None and cancellation_token.is_set():
            return ToolObservation.cancelled(data={"stage": "before_authorization"})

        adapter = self._registry.get(request.tool_name)
        if adapter is None:
            return ToolObservation.blocked("tool_not_found")
        spec = adapter.spec
        denial = self._policy.denial_code(request, grant, spec)
        if denial is not None:
            return ToolObservation.blocked(denial, data={"tool_name": spec.name})

        fingerprint = self._fingerprint(request)
        # Idempotency is scoped to one Run. Resume/replay can reuse that Run,
        # while unrelated runs cannot inherit observations or artifact refs.
        cache_key = (
            request.project_id,
            request.run_id,
            request.tool_name,
            request.idempotency_key,
        )
        with self._lock:
            if self._closed:
                return ToolObservation.error("gateway_closed")
            cached = self._cache.get(cache_key)
            if cached is not None:
                self._cache.move_to_end(cache_key)
                if cached.fingerprint != fingerprint:
                    return ToolObservation.blocked("idempotency_conflict")
                return self._after_wait(cached, cancellation_token)

            inflight = self._inflight.get(cache_key)
            if inflight is not None:
                if inflight.fingerprint != fingerprint:
                    return ToolObservation.blocked("idempotency_conflict")
            else:
                if len(self._inflight) >= self._policy.max_inflight:
                    return ToolObservation.error("resource_exhausted")
                inflight = self._start(adapter, request, spec, fingerprint, cache_key)
                self._inflight[cache_key] = inflight

        return self._wait(inflight, spec, cancellation_token)

    def close(self, *, wait: bool = False) -> None:
        """Refuse new calls; active adapter calls retain their cooperative token."""
        with self._lock:
            self._closed = True
            for inflight in self._inflight.values():
                inflight.cancellation_token.set()
        self._executor.shutdown(wait=wait, cancel_futures=True)

    def _start(
        self,
        adapter: ToolAdapter,
        request: ToolRequest,
        spec: ToolSpec,
        fingerprint: str,
        cache_key: Tuple[str, str, str, str],
    ) -> _InflightCall:
        internal_cancel = threading.Event()
        completion: Future[ToolObservation] = Future()
        raw_future = self._executor.submit(
            adapter.execute,
            request,
            cancellation_token=internal_cancel,
        )

        def settle(future: Future[ToolObservation]) -> None:
            try:
                raw = future.result()
                observation = self._normalize_observation(raw, spec, fingerprint)
            except BaseException as exc:  # Executor boundary: never leak adapter exceptions to graph nodes.
                observation = self._normalize_exception(exc, fingerprint)
            with self._lock:
                self._inflight.pop(cache_key, None)
                self._remember(cache_key, observation)
            completion.set_result(observation)

        raw_future.add_done_callback(settle)
        return _InflightCall(
            fingerprint=fingerprint,
            completion=completion,
            cancellation_token=internal_cancel,
        )

    def _wait(
        self,
        inflight: _InflightCall,
        spec: ToolSpec,
        cancellation_token: Optional[threading.Event],
    ) -> ToolObservation:
        deadline = time.monotonic() + min(spec.timeout_seconds, self._policy.max_timeout_seconds)
        while True:
            if cancellation_token is not None and cancellation_token.is_set():
                inflight.cancellation_token.set()
                return ToolObservation.cancelled(data={"stage": "during_execution"})
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                inflight.cancellation_token.set()
                return ToolObservation.error("execution_timeout", data={"tool_name": spec.name})
            try:
                observation = inflight.completion.result(timeout=min(0.05, remaining))
                return self._after_wait(observation, cancellation_token)
            except TimeoutError:
                continue

    @staticmethod
    def _after_wait(
        observation: ToolObservation,
        cancellation_token: Optional[threading.Event],
    ) -> ToolObservation:
        if cancellation_token is not None and cancellation_token.is_set():
            return ToolObservation.cancelled(data={"stage": "after_execution"})
        return observation

    def _remember(
        self,
        cache_key: Tuple[str, str, str, str],
        observation: ToolObservation,
    ) -> None:
        self._cache[cache_key] = observation
        self._cache.move_to_end(cache_key)
        while len(self._cache) > self._idempotency_capacity:
            self._cache.popitem(last=False)

    @staticmethod
    def _fingerprint(request: ToolRequest) -> str:
        # Run/action IDs are audit identifiers, not action semantics; excluding
        # them lets a replay safely reuse the same idempotency key.
        payload = {
            "project_id": request.project_id,
            "tool_name": request.tool_name,
            "args": _json_safe(request.args),
        }
        encoded = json.dumps(payload, ensure_ascii=True, sort_keys=True, separators=(",", ":"), default=str)
        return hashlib.sha256(encoded.encode("utf-8")).hexdigest()

    def _normalize_observation(
        self,
        observation: ToolObservation,
        spec: ToolSpec,
        fingerprint: str,
    ) -> ToolObservation:
        if not isinstance(observation, ToolObservation):
            return ToolObservation(
                status=ToolStatus.ERROR,
                failure_code="invalid_tool_observation",
                data={"tool_name": spec.name},
                fingerprint=fingerprint,
            )
        limit = min(spec.max_output_bytes, self._policy.max_output_bytes)
        return ToolObservation(
            status=observation.status,
            failure_code=observation.failure_code,
            data=_bound_mapping(observation.data, limit),
            artifact_refs=observation.artifact_refs[:32],
            fingerprint=fingerprint,
        )

    @staticmethod
    def _normalize_exception(exc: BaseException, fingerprint: str) -> ToolObservation:
        if isinstance(exc, PermissionError):
            code = "permission_denied"
        elif isinstance(exc, FileNotFoundError):
            code = "context_missing"
        elif isinstance(exc, TimeoutError):
            code = "execution_timeout"
        elif isinstance(exc, MemoryError):
            code = "resource_exhausted"
        elif isinstance(exc, ValueError):
            code = "invalid_action"
        else:
            code = "external_dependency_failure"
        return ToolObservation(
            status=ToolStatus.ERROR,
            failure_code=code,
            data={"error_type": type(exc).__name__},
            fingerprint=fingerprint,
        )


class CatalogTool:
    """Read-only catalog boundary over the existing DBConnector methods."""

    spec = ToolSpec(
        name="catalog",
        capability=Capability.METADATA_READ,
        risk=ToolRisk.READ_ONLY,
        timeout_seconds=15.0,
    )

    def __init__(self, connector: DBConnector) -> None:
        self._connector = connector

    def execute(
        self,
        request: ToolRequest,
        *,
        cancellation_token: Optional[threading.Event] = None,
    ) -> ToolObservation:
        if _is_cancelled(cancellation_token):
            return ToolObservation.cancelled()
        operation = _required_text_arg(request.args, "operation")
        schema = _optional_text_arg(request.args, "schema")
        if operation == "list_tables":
            tables = self._connector.list_tables(schema=schema)
            return ToolObservation.success(data={"tables": tables, "table_count": len(tables)})
        if operation == "describe_table":
            table = _required_text_arg(request.args, "table")
            metadata_only = request.args.get("metadata_only", False)
            if type(metadata_only) is not bool:
                return ToolObservation.error("invalid_action")
            if metadata_only:
                description = self._connector.describe_table(table, schema=schema, include_samples=False)
            else:
                description = self._connector.describe_table(table, schema=schema)
            return ToolObservation.success(data={"table": description})
        return ToolObservation.error("invalid_action", data={"supported_operations": ["list_tables", "describe_table"]})


class ReadSqlTool:
    """Read-only SQL boundary that delegates validation to DBConnector itself."""

    spec = ToolSpec(
        name="read_sql",
        capability=Capability.DATA_READ,
        risk=ToolRisk.READ_ONLY,
        timeout_seconds=45.0,
    )

    def __init__(self, connector: DBConnector) -> None:
        self._connector = connector

    def execute(
        self,
        request: ToolRequest,
        *,
        cancellation_token: Optional[threading.Event] = None,
    ) -> ToolObservation:
        if _is_cancelled(cancellation_token):
            return ToolObservation.cancelled()
        sql = _required_text_arg(request.args, "sql")
        limit_raw = request.args.get("limit")
        limit = int(limit_raw) if limit_raw is not None else None
        if limit is not None and limit <= 0:
            raise ValueError("limit must be positive")

        # Do not pre-validate here: DBConnector.execute_sql owns the existing
        # SQL validator, read-only transaction policy, and result-size rules.
        if request.args.get("snapshot") is True:
            result = self._connector.execute_snapshot(sql,
                parameters=dict(request.args.get("parameters") or {}), limit=limit or 1000,
                cancellation_token=cancellation_token)
        else:
            result = self._connector.execute_sql(sql, limit=limit, as_dataframe=False)
        if not result.success:
            return ToolObservation.error(
                "query_invalid",
                data={
                    "error": result.error or "SQL execution failed",
                    "validation_issues": list(result.validation.issues) if result.validation else [],
                },
            )
        if _is_cancelled(cancellation_token):
            return ToolObservation.cancelled()
        column_types = {}
        if request.args.get("snapshot") is True:
            from datetime import date, datetime
            from decimal import Decimal
            for row in result.rows:
                for value in row.values():
                    if (value is not None and not isinstance(value,(str,bool,int,float,Decimal,date,datetime))) or (
                        isinstance(value,float) and not math.isfinite(value)) or (
                        isinstance(value,Decimal) and not value.is_finite()):
                        return ToolObservation.error("unsupported_result_value",data={"error":"查询包含不支持或非有限的值，请在 SQL 中明确转换"})
            for column in result.columns:
                sample = next((row[column] for row in result.rows if row[column] is not None), None)
                column_types[column] = ("decimal" if isinstance(sample, Decimal) else
                    "datetime" if isinstance(sample, (datetime,date)) else
                    "number" if type(sample) in (int,float) else "unknown" if sample is None else "text")
        return ToolObservation.success(
            data={
                "columns": result.columns,
                "rows": result.rows,
                "row_count": result.row_count,
                "truncated": result.truncated,
                "elapsed_ms": result.elapsed_ms,
                "executed_sql": result.executed_sql,
                "column_types": column_types,
            }
        )


class SandboxTool:
    """Sandbox boundary; the Runner, not a graph node, resolves the provider."""

    spec = ToolSpec(
        name="sandbox",
        capability=Capability.COMPUTE_SANDBOX,
        risk=ToolRisk.SANDBOXED_COMPUTE,
        timeout_seconds=95.0,
    )

    def __init__(self, runner: SandboxRunner) -> None:
        self._runner = runner

    def execute(
        self,
        request: ToolRequest,
        *,
        cancellation_token: Optional[threading.Event] = None,
    ) -> ToolObservation:
        if _is_cancelled(cancellation_token):
            return ToolObservation.cancelled()
        args = request.args
        runner_request = SandboxExecutionRequest(
            query=_required_text_arg(args, "query"),
            code=_required_text_arg(args, "code"),
            snapshot_path=_required_text_arg(args, "snapshot_path"),
            session_id=_optional_text_arg(args, "session_id"),
            timeout_seconds=_positive_int_arg(args, "timeout_seconds", default=90),
            metadata=dict(args.get("metadata") or {}),
            workspace_mode=bool(args.get("workspace_mode", False)),
        )
        result = self._runner.run(runner_request)
        if _is_cancelled(cancellation_token):
            return ToolObservation.cancelled()
        data = result.to_dict()
        if result.success:
            return ToolObservation.success(data=data)
        return ToolObservation.error(result.error_type or "external_dependency_failure", data=data)


class LocalArtifactTool:
    """Atomic text artifact writer constrained to configured project workspaces."""

    spec = ToolSpec(
        name="local_artifact",
        capability=Capability.ARTIFACT_WRITE,
        risk=ToolRisk.LOCAL_WRITE,
        timeout_seconds=10.0,
    )

    def __init__(self, project_workspaces: Mapping[str, str | Path]) -> None:
        self._workspaces = {project_id: Path(path).resolve() for project_id, path in project_workspaces.items()}
        if not self._workspaces or any(
            not isinstance(project_id, str) or not project_id.strip()
            for project_id in self._workspaces
        ):
            raise ValueError("project_workspaces must contain non-empty project ids")
        self._artifact_namer = ArtifactNamer(namespace="harness_artifact")

    def execute(
        self,
        request: ToolRequest,
        *,
        cancellation_token: Optional[threading.Event] = None,
    ) -> ToolObservation:
        if _is_cancelled(cancellation_token):
            return ToolObservation.cancelled()
        root = self._workspaces.get(request.project_id)
        if root is None:
            return ToolObservation.blocked("project_workspace_missing")
        relative_path = _required_text_arg(request.args, "relative_path")
        content = request.args.get("content")
        if not isinstance(content, str):
            raise ValueError("content must be text")
        encoding = str(request.args.get("encoding") or "utf-8")
        payload = content.encode(encoding)
        target = _resolve_workspace_path(root, relative_path)
        if _is_cancelled(cancellation_token):
            return ToolObservation.cancelled()

        target.parent.mkdir(parents=True, exist_ok=True)
        # Resolve again after mkdir to reject a symlink introduced in a parent.
        target = _resolve_workspace_path(root, relative_path)
        temp = target.with_name(f".{target.name}.{uuid.uuid4().hex}.tmp")
        try:
            with open(temp, "xb") as handle:
                handle.write(payload)
                handle.flush()
                os.fsync(handle.fileno())
            if _is_cancelled(cancellation_token):
                temp.unlink(missing_ok=True)
                return ToolObservation.cancelled()
            os.replace(temp, target)
        finally:
            temp.unlink(missing_ok=True)

        artifact_ref = ArtifactRef(
            artifact_id=self._artifact_namer.token(),
            uri=f"artifact://{request.project_id}/{Path(relative_path).as_posix()}",
        )
        return ToolObservation.success(
            data={
                "relative_path": Path(relative_path).as_posix(),
                "bytes_written": len(payload),
                "sha256": hashlib.sha256(payload).hexdigest(),
            },
            artifact_refs=(artifact_ref,),
        )


def _json_safe(value: Any) -> Any:
    if value is None or isinstance(value, (bool, int, float, str)):
        return value
    if isinstance(value, Mapping):
        return {str(key): _json_safe(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_json_safe(item) for item in value]
    if isinstance(value, (set, frozenset)):
        items = [_json_safe(item) for item in value]
        return sorted(
            items,
            key=lambda item: json.dumps(item, ensure_ascii=True, sort_keys=True, separators=(",", ":"), default=str),
        )
    return str(value)


def _freeze_value(value: Any) -> Any:
    if isinstance(value, Mapping):
        return MappingProxyType({str(key): _freeze_value(item) for key, item in value.items()})
    if isinstance(value, (list, tuple)):
        return tuple(_freeze_value(item) for item in value)
    if isinstance(value, (set, frozenset)):
        return frozenset(_freeze_value(item) for item in value)
    return value


def _bound_mapping(data: Mapping[str, Any], limit: int) -> Mapping[str, Any]:
    safe = _json_safe(data)
    encoded = json.dumps(safe, ensure_ascii=True, sort_keys=True, separators=(",", ":"), default=str).encode("utf-8")
    if len(encoded) <= limit:
        return safe
    preview_limit = max(0, limit - 128)
    return {
        "truncated": True,
        "original_bytes": len(encoded),
        "preview": encoded[:preview_limit].decode("utf-8", errors="ignore"),
    }


def _required_text_arg(args: Mapping[str, Any], name: str) -> str:
    value = args.get(name)
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{name} must be non-empty text")
    return value


def _optional_text_arg(args: Mapping[str, Any], name: str) -> Optional[str]:
    value = args.get(name)
    if value is None:
        return None
    if not isinstance(value, str):
        raise ValueError(f"{name} must be text")
    return value or None


def _positive_int_arg(args: Mapping[str, Any], name: str, *, default: int) -> int:
    value = args.get(name, default)
    try:
        parsed = int(value)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"{name} must be an integer") from exc
    if parsed <= 0:
        raise ValueError(f"{name} must be positive")
    return parsed


def _is_cancelled(token: Optional[threading.Event]) -> bool:
    return token is not None and token.is_set()


def _resolve_workspace_path(root: Path, relative_path: str) -> Path:
    candidate = Path(relative_path)
    if candidate.is_absolute():
        raise PermissionError("absolute artifact paths are not allowed")
    resolved_root = root.resolve()
    resolved_target = (resolved_root / candidate).resolve(strict=False)
    try:
        resolved_target.relative_to(resolved_root)
    except ValueError as exc:
        raise PermissionError("artifact path escapes project workspace") from exc
    return resolved_target


__all__ = [
    "Capability",
    "CapabilityGrant",
    "CatalogTool",
    "LocalArtifactTool",
    "ReadSqlTool",
    "SandboxTool",
    "ToolAdapter",
    "ToolGateway",
    "ToolObservation",
    "ToolPolicy",
    "ToolRegistry",
    "ToolRequest",
    "ToolRisk",
    "ToolSpec",
    "ToolStatus",
]
