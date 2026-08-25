"""Local SQLite persistence for structured Harness runs.

The store is deliberately independent from OpsMind business databases.  It
persists immutable Harness state and event metadata, not an implicit chat
transcript, and it requires callers to provide the local database path.
"""

from __future__ import annotations

import json
import sqlite3
from collections.abc import Callable, Mapping
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from threading import RLock
from typing import Any, Iterator
from uuid import uuid4

from .context import ContextSnapshot, deserialize_context_snapshot, serialize_context_snapshot
from .protocol import (
    Action,
    AgentRunState,
    ArtifactRef,
    BudgetLedger,
    Claim,
    HarnessEvent,
    HarnessProtocolError,
    Hypothesis,
    InteractionInput,
    KernelUpdate,
    Objective,
    Observation,
    PlanStep,
    RunFailure,
    RunPhase,
    StopReason,
    TaskKind,
)


RUN_STORE_SCHEMA_VERSION = 1
DEFAULT_MAX_PAYLOAD_BYTES = 64 * 1024
_TERMINAL_PHASES = frozenset({RunPhase.COMPLETED, RunPhase.FAILED, RunPhase.CANCELLED})


class RunStoreError(RuntimeError):
    """Base error for the durable local Harness store."""


class RunStoreNotFoundError(RunStoreError, KeyError):
    """A requested durable run is missing."""


class RunStoreAlreadyExistsError(RunStoreError):
    """A durable run id has already been created."""


class RunStoreRevisionConflictError(RunStoreError):
    """The caller attempted a state update from a stale revision."""


class RunStorePayloadTooLargeError(RunStoreError):
    """Inline JSON exceeded the configured local metadata limit."""


class RunStoreReceiptConflictError(RunStoreError):
    """An idempotency key was reused for a different side effect."""


class MigrationRequiredError(RunStoreError):
    """A stored run cannot safely resume with the supplied manifests."""

    status = "migration_required"


@dataclass(frozen=True, slots=True)
class RunVersionManifest:
    """Versions that must match before a checkpoint is resumed."""

    state_schema: int
    harness_version: str
    context_manifest_version: str
    tool_manifest_version: str

    def __post_init__(self) -> None:
        if type(self.state_schema) is not int or self.state_schema <= 0:
            raise HarnessProtocolError("state_schema must be a positive integer")
        for field_name, value in (
            ("harness_version", self.harness_version),
            ("context_manifest_version", self.context_manifest_version),
            ("tool_manifest_version", self.tool_manifest_version),
        ):
            if not isinstance(value, str) or not value.strip():
                raise HarnessProtocolError(f"{field_name} must be a non-empty string")

    def as_dict(self) -> dict[str, object]:
        return {
            "state_schema": self.state_schema,
            "harness_version": self.harness_version,
            "context_manifest_version": self.context_manifest_version,
            "tool_manifest_version": self.tool_manifest_version,
        }

    @classmethod
    def from_dict(cls, value: Mapping[str, object]) -> RunVersionManifest:
        try:
            return cls(
                state_schema=int(value["state_schema"]),
                harness_version=str(value["harness_version"]),
                context_manifest_version=str(value["context_manifest_version"]),
                tool_manifest_version=str(value["tool_manifest_version"]),
            )
        except (KeyError, TypeError, ValueError) as error:
            raise MigrationRequiredError("stored version manifest is invalid") from error


@dataclass(frozen=True, slots=True)
class RunCheckpoint:
    checkpoint_id: str
    run_id: str
    revision: int
    state: AgentRunState
    version_manifest: RunVersionManifest
    context_snapshot: ContextSnapshot | None
    reason: str | None
    created_at: str


@dataclass(frozen=True, slots=True)
class ApprovalRecord:
    approval_id: str
    run_id: str
    plan_id: str
    plan_revision: int
    decision: str
    actor: str
    payload: Mapping[str, object]
    created_at: str


@dataclass(frozen=True, slots=True)
class SideEffectClaim:
    idempotency_key: str
    run_id: str
    action_fingerprint: str
    acquired: bool
    completed: bool
    receipt_id: str | None


@dataclass(frozen=True, slots=True)
class SideEffectReceipt:
    receipt_id: str
    idempotency_key: str
    run_id: str
    action_fingerprint: str
    result: Mapping[str, object]
    external_ref: ArtifactRef | None
    created_at: str


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _require_text(value: object, field_name: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise HarnessProtocolError(f"{field_name} must be a non-empty string")
    return value


def _json_value(value: object) -> object:
    """Convert supported metadata while forcing large bodies behind ArtifactRef."""
    if isinstance(value, ArtifactRef):
        return {"artifact_ref": {"artifact_id": value.artifact_id, "uri": value.uri}}
    if value is None or isinstance(value, (str, int, float, bool)):
        return value
    if isinstance(value, Mapping):
        if not all(isinstance(key, str) for key in value):
            raise HarnessProtocolError("JSON metadata keys must be strings")
        return {key: _json_value(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_json_value(item) for item in value]
    raise HarnessProtocolError(f"unsupported durable metadata type: {type(value).__name__}")


def _decode_json_value(value: object) -> object:
    if isinstance(value, list):
        return [_decode_json_value(item) for item in value]
    if not isinstance(value, dict):
        return value
    artifact = value.get("artifact_ref")
    if isinstance(artifact, dict) and set(value) == {"artifact_ref"}:
        return ArtifactRef(str(artifact["artifact_id"]), str(artifact["uri"]))
    return {key: _decode_json_value(item) for key, item in value.items()}


def _dump_json(value: object, *, max_payload_bytes: int) -> str:
    encoded = json.dumps(_json_value(value), ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    if len(encoded.encode("utf-8")) > max_payload_bytes:
        raise RunStorePayloadTooLargeError(
            "payload exceeds inline limit; store the body externally and pass ArtifactRef"
        )
    return encoded


def _load_json(value: str) -> object:
    try:
        return _decode_json_value(json.loads(value))
    except (TypeError, ValueError, KeyError) as error:
        raise RunStoreError("stored JSON payload is invalid") from error


def serialize_agent_run_state(state: AgentRunState) -> dict[str, object]:
    """Serialize the full structured state needed for resume, never a transcript."""
    if not isinstance(state, AgentRunState):
        raise HarnessProtocolError("state must be AgentRunState")
    return {
        "schema_version": state.schema_version,
        "run_id": state.run_id,
        "task_kind": state.task_kind.value,
        "phase": state.phase.value,
        "objective": state.objective.text,
        "revision": state.revision,
        "event_sequence": state.event_sequence,
        "budget": {
            "max_steps": state.budget.max_steps,
            "max_model_calls": state.budget.max_model_calls,
            "max_tool_calls": state.budget.max_tool_calls,
            "steps_used": state.budget.steps_used,
            "model_calls_used": state.budget.model_calls_used,
            "tool_calls_used": state.budget.tool_calls_used,
        },
        "plan": [{"step_id": item.step_id, "description": item.description} for item in state.plan],
        "hypotheses": [
            {"hypothesis_id": item.hypothesis_id, "statement": item.statement}
            for item in state.hypotheses
        ],
        "actions": [
            {"action_id": item.action_id, "kind": item.kind, "purpose": item.purpose}
            for item in state.actions
        ],
        "observations": [
            {
                "observation_id": item.observation_id,
                "action_id": item.action_id,
                "summary": item.summary,
            }
            for item in state.observations
        ],
        "claims": [{"claim_id": item.claim_id, "statement": item.statement} for item in state.claims],
        "artifacts": [
            {"artifact_id": item.artifact_id, "uri": item.uri} for item in state.artifacts
        ],
        "failures": [{"code": item.code, "message": item.message} for item in state.failures],
        "inputs": [{"input_id": item.input_id, "content": item.content} for item in state.inputs],
        "stop_reason": state.stop_reason.value if state.stop_reason is not None else None,
    }


def deserialize_agent_run_state(value: Mapping[str, object]) -> AgentRunState:
    """Restore typed state directly; no model or message-history reconstruction occurs."""
    try:
        budget = value["budget"]
        if not isinstance(budget, Mapping):
            raise TypeError("budget must be a mapping")
        return AgentRunState(
            schema_version=int(value["schema_version"]),
            run_id=str(value["run_id"]),
            task_kind=TaskKind(str(value["task_kind"])),
            phase=RunPhase(str(value["phase"])),
            objective=Objective(str(value["objective"])),
            revision=int(value["revision"]),
            event_sequence=int(value["event_sequence"]),
            budget=BudgetLedger(
                max_steps=int(budget["max_steps"]),
                max_model_calls=int(budget["max_model_calls"]),
                max_tool_calls=int(budget["max_tool_calls"]),
                steps_used=int(budget["steps_used"]),
                model_calls_used=int(budget["model_calls_used"]),
                tool_calls_used=int(budget["tool_calls_used"]),
            ),
            plan=tuple(PlanStep(str(item["step_id"]), str(item["description"])) for item in _items(value, "plan")),
            hypotheses=tuple(Hypothesis(str(item["hypothesis_id"]), str(item["statement"])) for item in _items(value, "hypotheses")),
            actions=tuple(Action(str(item["action_id"]), str(item["kind"]), str(item["purpose"])) for item in _items(value, "actions")),
            observations=tuple(
                Observation(str(item["observation_id"]), str(item["action_id"]), str(item["summary"]))
                for item in _items(value, "observations")
            ),
            claims=tuple(Claim(str(item["claim_id"]), str(item["statement"])) for item in _items(value, "claims")),
            artifacts=tuple(ArtifactRef(str(item["artifact_id"]), str(item["uri"])) for item in _items(value, "artifacts")),
            failures=tuple(RunFailure(str(item["code"]), str(item["message"])) for item in _items(value, "failures")),
            inputs=tuple(InteractionInput(str(item["input_id"]), str(item["content"])) for item in _items(value, "inputs")),
            stop_reason=StopReason(str(value["stop_reason"])) if value.get("stop_reason") is not None else None,
        )
    except (KeyError, TypeError, ValueError, HarnessProtocolError) as error:
        raise RunStoreError("stored AgentRunState is invalid") from error


def _items(value: Mapping[str, object], name: str) -> list[Mapping[str, object]]:
    raw = value.get(name, [])
    if not isinstance(raw, list) or not all(isinstance(item, Mapping) for item in raw):
        raise TypeError(f"{name} must be a list of mappings")
    return list(raw)


def serialize_harness_event(event: HarnessEvent) -> dict[str, object]:
    if not isinstance(event, HarnessEvent):
        raise HarnessProtocolError("event must be HarnessEvent")
    return {
        "run_id": event.run_id,
        "sequence": event.sequence,
        "state_revision": event.state_revision,
        "kind": event.kind,
        "data": dict(event.data),
    }


def deserialize_harness_event(value: Mapping[str, object]) -> HarnessEvent:
    try:
        data = value["data"]
        if not isinstance(data, Mapping):
            raise TypeError("event data must be a mapping")
        return HarnessEvent(
            run_id=str(value["run_id"]),
            sequence=int(value["sequence"]),
            state_revision=int(value["state_revision"]),
            kind=str(value["kind"]),
            data={str(key): str(item) for key, item in data.items()},
        )
    except (KeyError, TypeError, ValueError, HarnessProtocolError) as error:
        raise RunStoreError("stored HarnessEvent is invalid") from error


class SQLiteRunStore:
    """Thread-safe local Run/Event/Checkpoint store with revision CAS semantics."""

    def __init__(self, path: str | Path, *, max_payload_bytes: int = DEFAULT_MAX_PAYLOAD_BYTES) -> None:
        if type(max_payload_bytes) is not int or max_payload_bytes <= 0:
            raise ValueError("max_payload_bytes must be a positive integer")
        if str(path) != ":memory:":
            database_path = Path(path)
            if not database_path.parent.exists():
                raise FileNotFoundError(f"SQLite RunStore parent does not exist: {database_path.parent}")
            self._path = str(database_path)
        else:
            self._path = ":memory:"
        self._max_payload_bytes = max_payload_bytes
        self._lock = RLock()
        self._connection = sqlite3.connect(
            self._path,
            check_same_thread=False,
            isolation_level=None,
        )
        self._connection.row_factory = sqlite3.Row
        with self._lock:
            self._connection.execute("PRAGMA foreign_keys = ON")
            self._connection.execute("PRAGMA journal_mode = WAL")
            self._initialize_schema()

    def close(self) -> None:
        with self._lock:
            self._connection.close()

    def __enter__(self) -> SQLiteRunStore:
        return self

    def __exit__(self, exc_type: object, exc: object, traceback: object) -> None:
        self.close()

    def create_run(
        self,
        initial: KernelUpdate,
        *,
        version_manifest: RunVersionManifest,
        context_snapshot: ContextSnapshot | None = None,
        metadata: Mapping[str, object] | None = None,
    ) -> AgentRunState:
        """Create one run, its immutable initial events, and revision-zero checkpoint."""
        self._validate_initial(initial, version_manifest)
        state = initial.state
        created_at = _now()
        state_json = self._dump_state(state)
        manifest_json = self._dump(version_manifest.as_dict())
        context_json = self._dump(serialize_context_snapshot(context_snapshot)) if context_snapshot else None
        metadata_json = self._dump(dict(metadata or {}))
        with self._transaction() as connection:
            try:
                connection.execute(
                    """
                    INSERT INTO harness_runs (
                        run_id, created_at, updated_at, latest_revision, latest_sequence,
                        state_json, version_manifest_json, metadata_json, interrupted
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, 0)
                    """,
                    (
                        state.run_id,
                        created_at,
                        created_at,
                        state.revision,
                        state.event_sequence,
                        state_json,
                        manifest_json,
                        metadata_json,
                    ),
                )
            except sqlite3.IntegrityError as error:
                raise RunStoreAlreadyExistsError(f"run already exists: {state.run_id}") from error
            self._insert_events(connection, initial.events, created_at)
            self._insert_checkpoint(
                connection,
                run_id=state.run_id,
                revision=state.revision,
                state_json=state_json,
                context_json=context_json,
                reason="run_created",
                created_at=created_at,
            )
        return state

    def append_update(
        self,
        expected_revision: int,
        update: KernelUpdate,
        *,
        context_snapshot: ContextSnapshot | None = None,
        checkpoint: bool = True,
        causation_id: str | None = None,
        correlation_id: str | None = None,
    ) -> AgentRunState:
        """Append one Kernel update atomically using run revision compare-and-swap."""
        if type(expected_revision) is not int or expected_revision < 0:
            raise RunStoreRevisionConflictError("expected_revision must be non-negative")
        if not isinstance(update, KernelUpdate):
            raise HarnessProtocolError("update must be KernelUpdate")
        if type(checkpoint) is not bool:
            raise HarnessProtocolError("checkpoint must be a bool")
        for field_name, value in (("causation_id", causation_id), ("correlation_id", correlation_id)):
            if value is not None:
                _require_text(value, field_name)
        state = update.state
        state_json = self._dump_state(state)
        context_json = self._dump(serialize_context_snapshot(context_snapshot)) if context_snapshot else None
        now = _now()
        with self._transaction() as connection:
            row = self._run_row(connection, state.run_id)
            current = deserialize_agent_run_state(_mapping(self._load(row["state_json"])))
            if row["latest_revision"] != expected_revision or current.revision != expected_revision:
                raise RunStoreRevisionConflictError(
                    f"run {state.run_id} is at revision {current.revision}, not {expected_revision}"
                )
            self._validate_append(current, update, int(row["latest_sequence"]))
            changed = connection.execute(
                """
                UPDATE harness_runs
                SET latest_revision = ?, latest_sequence = ?, state_json = ?, updated_at = ?
                WHERE run_id = ? AND latest_revision = ?
                """,
                (state.revision, state.event_sequence, state_json, now, state.run_id, expected_revision),
            ).rowcount
            if changed != 1:
                raise RunStoreRevisionConflictError("concurrent revision update prevented commit")
            self._insert_events(
                connection,
                update.events,
                now,
                causation_id=causation_id,
                correlation_id=correlation_id,
            )
            if checkpoint:
                self._insert_checkpoint(
                    connection,
                    run_id=state.run_id,
                    revision=state.revision,
                    state_json=state_json,
                    context_json=context_json,
                    reason="node_reduced",
                    created_at=now,
                )
        return state

    create = create_run
    commit = append_update

    def snapshot(self, run_id: str) -> AgentRunState:
        with self._lock:
            row = self._run_row(self._connection, run_id)
            return deserialize_agent_run_state(_mapping(self._load(row["state_json"])))

    latest_state = snapshot

    def events(self, run_id: str, *, after_sequence: int = 0) -> tuple[HarnessEvent, ...]:
        """Replay the ordered durable Harness event stream without invoking a model."""
        if type(after_sequence) is not int or after_sequence < 0:
            raise ValueError("after_sequence must be a non-negative integer")
        with self._lock:
            self._run_row(self._connection, run_id)
            rows = self._connection.execute(
                """
                SELECT run_id, sequence, state_revision, event_kind, payload_json
                FROM harness_events WHERE run_id = ? AND sequence > ? ORDER BY sequence ASC
                """,
                (run_id, after_sequence),
            ).fetchall()
        return tuple(
            HarnessEvent(
                run_id=str(row["run_id"]),
                sequence=int(row["sequence"]),
                state_revision=int(row["state_revision"]),
                kind=str(row["event_kind"]),
                data={str(key): str(value) for key, value in _mapping(self._load(row["payload_json"])).items()},
            )
            for row in rows
        )

    replay_events = events

    def create_checkpoint(
        self,
        run_id: str,
        *,
        expected_revision: int | None = None,
        context_snapshot: ContextSnapshot | None = None,
        reason: str = "manual",
    ) -> RunCheckpoint:
        """Persist a recoverable structured state snapshot at the current revision."""
        _require_text(reason, "checkpoint reason")
        with self._transaction() as connection:
            row = self._run_row(connection, run_id)
            state = deserialize_agent_run_state(_mapping(self._load(row["state_json"])))
            if expected_revision is not None and state.revision != expected_revision:
                raise RunStoreRevisionConflictError("checkpoint revision is stale")
            now = _now()
            context_json = self._dump(serialize_context_snapshot(context_snapshot)) if context_snapshot else None
            checkpoint_id = self._insert_checkpoint(
                connection,
                run_id=run_id,
                revision=state.revision,
                state_json=row["state_json"],
                context_json=context_json,
                reason=reason,
                created_at=now,
            )
            return RunCheckpoint(
                checkpoint_id=checkpoint_id,
                run_id=run_id,
                revision=state.revision,
                state=state,
                version_manifest=self._manifest_from_row(row),
                context_snapshot=context_snapshot,
                reason=reason,
                created_at=now,
            )

    def load_latest_checkpoint(
        self,
        run_id: str,
        *,
        expected_manifest: RunVersionManifest | None = None,
    ) -> RunCheckpoint:
        with self._lock:
            row = self._run_row(self._connection, run_id)
            manifest = self._manifest_from_row(row)
            if expected_manifest is not None:
                self._require_compatible(manifest, expected_manifest)
            checkpoint = self._connection.execute(
                """
                SELECT checkpoint_id, revision, state_json, context_snapshot_json, reason, created_at
                FROM harness_checkpoints WHERE run_id = ?
                ORDER BY checkpoint_index DESC LIMIT 1
                """,
                (run_id,),
            ).fetchone()
            if checkpoint is None:
                raise RunStoreError(f"run {run_id} has no checkpoint")
        context = checkpoint["context_snapshot_json"]
        snapshot = (
            deserialize_context_snapshot(_mapping(self._load(context))) if context is not None else None
        )
        return RunCheckpoint(
            checkpoint_id=str(checkpoint["checkpoint_id"]),
            run_id=run_id,
            revision=int(checkpoint["revision"]),
            state=deserialize_agent_run_state(_mapping(self._load(checkpoint["state_json"]))),
            version_manifest=manifest,
            context_snapshot=snapshot,
            reason=str(checkpoint["reason"]) if checkpoint["reason"] is not None else None,
            created_at=str(checkpoint["created_at"]),
        )

    def manifest_status(self, run_id: str, expected_manifest: RunVersionManifest) -> str:
        with self._lock:
            stored = self._manifest_from_row(self._run_row(self._connection, run_id))
        return "ready" if stored == expected_manifest else "migration_required"

    def interrupt(
        self,
        run_id: str,
        *,
        reason: str,
        expected_revision: int | None = None,
        context_snapshot: ContextSnapshot | None = None,
    ) -> RunCheckpoint:
        """Record an append-only interrupt and checkpoint before external input is awaited."""
        _require_text(reason, "interrupt reason")
        with self._transaction() as connection:
            row = self._run_row(connection, run_id)
            state = deserialize_agent_run_state(_mapping(self._load(row["state_json"])))
            if state.phase in _TERMINAL_PHASES:
                raise RunStoreError("terminal runs cannot be interrupted")
            if expected_revision is not None and state.revision != expected_revision:
                raise RunStoreRevisionConflictError("interrupt revision is stale")
            now = _now()
            context_json = self._dump(serialize_context_snapshot(context_snapshot)) if context_snapshot else None
            checkpoint_id = self._insert_checkpoint(
                connection,
                run_id=run_id,
                revision=state.revision,
                state_json=row["state_json"],
                context_json=context_json,
                reason="interrupt",
                created_at=now,
            )
            interrupt_id = uuid4().hex
            connection.execute(
                """
                INSERT INTO harness_interrupts (interrupt_id, run_id, revision, checkpoint_id, reason, created_at)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (interrupt_id, run_id, state.revision, checkpoint_id, reason, now),
            )
            connection.execute(
                "UPDATE harness_runs SET interrupted = 1, updated_at = ? WHERE run_id = ?",
                (now, run_id),
            )
            return RunCheckpoint(
                checkpoint_id=checkpoint_id,
                run_id=run_id,
                revision=state.revision,
                state=state,
                version_manifest=self._manifest_from_row(row),
                context_snapshot=context_snapshot,
                reason="interrupt",
                created_at=now,
            )

    def resume(
        self,
        run_id: str,
        *,
        expected_manifest: RunVersionManifest,
        expected_revision: int | None = None,
    ) -> RunCheckpoint:
        """Validate manifests then expose the latest structured checkpoint for a caller to reduce."""
        with self._transaction() as connection:
            row = self._run_row(connection, run_id)
            manifest = self._manifest_from_row(row)
            self._require_compatible(manifest, expected_manifest)
            state = deserialize_agent_run_state(_mapping(self._load(row["state_json"])))
            if expected_revision is not None and state.revision != expected_revision:
                raise RunStoreRevisionConflictError("resume revision is stale")
            if not bool(row["interrupted"]):
                raise RunStoreError("run is not interrupted")
            now = _now()
            connection.execute(
                "INSERT INTO harness_resumptions (resume_id, run_id, revision, created_at) VALUES (?, ?, ?, ?)",
                (uuid4().hex, run_id, state.revision, now),
            )
            connection.execute(
                "UPDATE harness_runs SET interrupted = 0, updated_at = ? WHERE run_id = ?",
                (now, run_id),
            )
        return self.load_latest_checkpoint(run_id, expected_manifest=expected_manifest)

    def record_approval(
        self,
        *,
        run_id: str,
        approval_id: str,
        plan_id: str,
        plan_revision: int,
        decision: str,
        actor: str,
        payload: Mapping[str, object] | None = None,
    ) -> ApprovalRecord:
        """Append an approval decision; callers invalidate obsolete plan revisions themselves."""
        for field_name, value in (
            ("approval_id", approval_id),
            ("plan_id", plan_id),
            ("decision", decision),
            ("actor", actor),
        ):
            _require_text(value, field_name)
        if type(plan_revision) is not int or plan_revision < 0:
            raise HarnessProtocolError("plan_revision must be a non-negative integer")
        created_at = _now()
        payload_value = dict(payload or {})
        payload_json = self._dump(payload_value)
        with self._transaction() as connection:
            self._run_row(connection, run_id)
            try:
                connection.execute(
                    """
                    INSERT INTO harness_approvals
                    (approval_id, run_id, plan_id, plan_revision, decision, actor, payload_json, created_at)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (approval_id, run_id, plan_id, plan_revision, decision, actor, payload_json, created_at),
                )
            except sqlite3.IntegrityError as error:
                raise RunStoreError(f"approval already exists: {approval_id}") from error
        return ApprovalRecord(
            approval_id=approval_id,
            run_id=run_id,
            plan_id=plan_id,
            plan_revision=plan_revision,
            decision=decision,
            actor=actor,
            payload=_mapping(self._load(payload_json)),
            created_at=created_at,
        )

    def claim_side_effect(
        self,
        *,
        run_id: str,
        idempotency_key: str,
        action_fingerprint: str,
    ) -> SideEffectClaim:
        """Atomically reserve a side effect; retained claims are never auto-retried."""
        _require_text(idempotency_key, "idempotency_key")
        _require_text(action_fingerprint, "action_fingerprint")
        with self._transaction() as connection:
            self._run_row(connection, run_id)
            existing = connection.execute(
                """
                SELECT run_id, action_fingerprint FROM harness_side_effect_claims
                WHERE idempotency_key = ?
                """,
                (idempotency_key,),
            ).fetchone()
            if existing is not None:
                if str(existing["run_id"]) != run_id or str(existing["action_fingerprint"]) != action_fingerprint:
                    raise RunStoreReceiptConflictError("idempotency key maps to a different side effect")
                receipt = connection.execute(
                    "SELECT receipt_id FROM harness_side_effect_receipts WHERE idempotency_key = ?",
                    (idempotency_key,),
                ).fetchone()
                return SideEffectClaim(
                    idempotency_key=idempotency_key,
                    run_id=run_id,
                    action_fingerprint=action_fingerprint,
                    acquired=False,
                    completed=receipt is not None,
                    receipt_id=str(receipt["receipt_id"]) if receipt is not None else None,
                )
            connection.execute(
                """
                INSERT INTO harness_side_effect_claims
                (idempotency_key, run_id, action_fingerprint, created_at)
                VALUES (?, ?, ?, ?)
                """,
                (idempotency_key, run_id, action_fingerprint, _now()),
            )
            return SideEffectClaim(
                idempotency_key=idempotency_key,
                run_id=run_id,
                action_fingerprint=action_fingerprint,
                acquired=True,
                completed=False,
                receipt_id=None,
            )

    def record_side_effect_receipt(
        self,
        *,
        run_id: str,
        idempotency_key: str,
        action_fingerprint: str,
        result: Mapping[str, object] | None = None,
        external_ref: ArtifactRef | None = None,
    ) -> SideEffectReceipt:
        """Append the completed receipt after a claimed external side effect succeeds."""
        _require_text(idempotency_key, "idempotency_key")
        _require_text(action_fingerprint, "action_fingerprint")
        if external_ref is not None and not isinstance(external_ref, ArtifactRef):
            raise HarnessProtocolError("external_ref must be ArtifactRef")
        result_json = self._dump(dict(result or {}))
        now = _now()
        with self._transaction() as connection:
            claim = connection.execute(
                """
                SELECT run_id, action_fingerprint FROM harness_side_effect_claims
                WHERE idempotency_key = ?
                """,
                (idempotency_key,),
            ).fetchone()
            if claim is None:
                raise RunStoreReceiptConflictError("side effect receipt requires a prior claim")
            if str(claim["run_id"]) != run_id or str(claim["action_fingerprint"]) != action_fingerprint:
                raise RunStoreReceiptConflictError("receipt does not match the side effect claim")
            existing = connection.execute(
                "SELECT receipt_id FROM harness_side_effect_receipts WHERE idempotency_key = ?",
                (idempotency_key,),
            ).fetchone()
            if existing is not None:
                raise RunStoreReceiptConflictError("side effect receipt already exists")
            receipt_id = uuid4().hex
            connection.execute(
                """
                INSERT INTO harness_side_effect_receipts
                (receipt_id, idempotency_key, run_id, action_fingerprint, result_json,
                 external_artifact_id, external_artifact_uri, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    receipt_id,
                    idempotency_key,
                    run_id,
                    action_fingerprint,
                    result_json,
                    external_ref.artifact_id if external_ref else None,
                    external_ref.uri if external_ref else None,
                    now,
                ),
            )
        return SideEffectReceipt(
            receipt_id=receipt_id,
            idempotency_key=idempotency_key,
            run_id=run_id,
            action_fingerprint=action_fingerprint,
            result=_mapping(self._load(result_json)),
            external_ref=external_ref,
            created_at=now,
        )

    def side_effect_receipt(self, idempotency_key: str) -> SideEffectReceipt | None:
        _require_text(idempotency_key, "idempotency_key")
        with self._lock:
            row = self._connection.execute(
                "SELECT * FROM harness_side_effect_receipts WHERE idempotency_key = ?",
                (idempotency_key,),
            ).fetchone()
        if row is None:
            return None
        artifact_id = row["external_artifact_id"]
        external_ref = (
            ArtifactRef(str(artifact_id), str(row["external_artifact_uri"]))
            if artifact_id is not None
            else None
        )
        return SideEffectReceipt(
            receipt_id=str(row["receipt_id"]),
            idempotency_key=str(row["idempotency_key"]),
            run_id=str(row["run_id"]),
            action_fingerprint=str(row["action_fingerprint"]),
            result=_mapping(self._load(row["result_json"])),
            external_ref=external_ref,
            created_at=str(row["created_at"]),
        )

    @contextmanager
    def _transaction(self) -> Iterator[sqlite3.Connection]:
        with self._lock:
            try:
                self._connection.execute("BEGIN IMMEDIATE")
                yield self._connection
            except Exception:
                self._connection.execute("ROLLBACK")
                raise
            else:
                self._connection.execute("COMMIT")

    def _initialize_schema(self) -> None:
        self._connection.executescript(
            """
            CREATE TABLE IF NOT EXISTS harness_store_meta (
                key TEXT PRIMARY KEY,
                value TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS harness_runs (
                run_id TEXT PRIMARY KEY,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL,
                latest_revision INTEGER NOT NULL,
                latest_sequence INTEGER NOT NULL,
                state_json TEXT NOT NULL,
                version_manifest_json TEXT NOT NULL,
                metadata_json TEXT NOT NULL,
                interrupted INTEGER NOT NULL DEFAULT 0 CHECK (interrupted IN (0, 1))
            );
            CREATE TABLE IF NOT EXISTS harness_events (
                run_id TEXT NOT NULL REFERENCES harness_runs(run_id),
                sequence INTEGER NOT NULL,
                state_revision INTEGER NOT NULL,
                event_kind TEXT NOT NULL,
                payload_json TEXT NOT NULL,
                causation_id TEXT,
                correlation_id TEXT,
                occurred_at TEXT NOT NULL,
                PRIMARY KEY (run_id, sequence)
            );
            CREATE TABLE IF NOT EXISTS harness_checkpoints (
                checkpoint_index INTEGER PRIMARY KEY AUTOINCREMENT,
                checkpoint_id TEXT NOT NULL UNIQUE,
                run_id TEXT NOT NULL REFERENCES harness_runs(run_id),
                revision INTEGER NOT NULL,
                state_json TEXT NOT NULL,
                context_snapshot_json TEXT,
                reason TEXT,
                created_at TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS harness_approvals (
                approval_id TEXT PRIMARY KEY,
                run_id TEXT NOT NULL REFERENCES harness_runs(run_id),
                plan_id TEXT NOT NULL,
                plan_revision INTEGER NOT NULL,
                decision TEXT NOT NULL,
                actor TEXT NOT NULL,
                payload_json TEXT NOT NULL,
                created_at TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS harness_interrupts (
                interrupt_id TEXT PRIMARY KEY,
                run_id TEXT NOT NULL REFERENCES harness_runs(run_id),
                revision INTEGER NOT NULL,
                checkpoint_id TEXT NOT NULL REFERENCES harness_checkpoints(checkpoint_id),
                reason TEXT NOT NULL,
                created_at TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS harness_resumptions (
                resume_id TEXT PRIMARY KEY,
                run_id TEXT NOT NULL REFERENCES harness_runs(run_id),
                revision INTEGER NOT NULL,
                created_at TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS harness_side_effect_claims (
                idempotency_key TEXT PRIMARY KEY,
                run_id TEXT NOT NULL REFERENCES harness_runs(run_id),
                action_fingerprint TEXT NOT NULL,
                created_at TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS harness_side_effect_receipts (
                receipt_id TEXT PRIMARY KEY,
                idempotency_key TEXT NOT NULL UNIQUE REFERENCES harness_side_effect_claims(idempotency_key),
                run_id TEXT NOT NULL REFERENCES harness_runs(run_id),
                action_fingerprint TEXT NOT NULL,
                result_json TEXT NOT NULL,
                external_artifact_id TEXT,
                external_artifact_uri TEXT,
                created_at TEXT NOT NULL
            );
            """
        )
        row = self._connection.execute(
            "SELECT value FROM harness_store_meta WHERE key = 'schema_version'"
        ).fetchone()
        if row is None:
            self._connection.execute(
                "INSERT INTO harness_store_meta (key, value) VALUES ('schema_version', ?)",
                (str(RUN_STORE_SCHEMA_VERSION),),
            )
        elif int(row["value"]) != RUN_STORE_SCHEMA_VERSION:
            raise MigrationRequiredError("SQLite RunStore schema migration is required")

    def _dump(self, value: object) -> str:
        return _dump_json(value, max_payload_bytes=self._max_payload_bytes)

    @staticmethod
    def _load(value: str) -> object:
        return _load_json(value)

    def _dump_state(self, state: AgentRunState) -> str:
        return self._dump(serialize_agent_run_state(state))

    @staticmethod
    def _run_row(connection: sqlite3.Connection, run_id: str) -> sqlite3.Row:
        _require_text(run_id, "run_id")
        row = connection.execute("SELECT * FROM harness_runs WHERE run_id = ?", (run_id,)).fetchone()
        if row is None:
            raise RunStoreNotFoundError(run_id)
        return row

    def _insert_events(
        self,
        connection: sqlite3.Connection,
        events: tuple[HarnessEvent, ...],
        occurred_at: str,
        *,
        causation_id: str | None = None,
        correlation_id: str | None = None,
    ) -> None:
        for event in events:
            connection.execute(
                """
                INSERT INTO harness_events
                (run_id, sequence, state_revision, event_kind, payload_json,
                 causation_id, correlation_id, occurred_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    event.run_id,
                    event.sequence,
                    event.state_revision,
                    event.kind,
                    self._dump(dict(event.data)),
                    causation_id,
                    correlation_id,
                    occurred_at,
                ),
            )

    @staticmethod
    def _insert_checkpoint(
        connection: sqlite3.Connection,
        *,
        run_id: str,
        revision: int,
        state_json: str,
        context_json: str | None,
        reason: str,
        created_at: str,
    ) -> str:
        checkpoint_id = uuid4().hex
        connection.execute(
            """
            INSERT INTO harness_checkpoints
            (checkpoint_id, run_id, revision, state_json, context_snapshot_json, reason, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            (checkpoint_id, run_id, revision, state_json, context_json, reason, created_at),
        )
        return checkpoint_id

    @staticmethod
    def _validate_initial(initial: KernelUpdate, manifest: RunVersionManifest) -> None:
        if not isinstance(initial, KernelUpdate):
            raise HarnessProtocolError("initial must be KernelUpdate")
        if not isinstance(manifest, RunVersionManifest):
            raise HarnessProtocolError("version_manifest must be RunVersionManifest")
        if initial.state.revision != 0 or initial.state.event_sequence != 2:
            raise HarnessProtocolError("initial state must be revision zero with start events")
        if initial.state.schema_version != manifest.state_schema:
            raise MigrationRequiredError("state schema does not match run version manifest")
        expected_kinds = ("run.started", "phase.entered")
        if tuple(event.kind for event in initial.events) != expected_kinds:
            raise HarnessProtocolError("initial update must contain start events")
        SQLiteRunStore._validate_events(initial.state, initial.events, first_sequence=1)

    @staticmethod
    def _validate_append(current: AgentRunState, update: KernelUpdate, latest_sequence: int) -> None:
        if current.phase in _TERMINAL_PHASES:
            raise HarnessProtocolError("terminal runs cannot receive durable updates")
        candidate = update.state
        if candidate.run_id != current.run_id or candidate.schema_version != current.schema_version:
            raise HarnessProtocolError("durable update cannot change run identity")
        if candidate.revision != current.revision + 1:
            raise HarnessProtocolError("durable update must advance exactly one revision")
        if candidate.task_kind is not current.task_kind or candidate.objective != current.objective:
            raise HarnessProtocolError("durable update cannot change task identity")
        if (
            candidate.budget.max_steps != current.budget.max_steps
            or candidate.budget.max_model_calls != current.budget.max_model_calls
            or candidate.budget.max_tool_calls != current.budget.max_tool_calls
        ):
            raise HarnessProtocolError("durable update cannot change budget limits")
        if (
            candidate.budget.steps_used < current.budget.steps_used
            or candidate.budget.model_calls_used < current.budget.model_calls_used
            or candidate.budget.tool_calls_used < current.budget.tool_calls_used
        ):
            raise HarnessProtocolError("durable update cannot reduce budget usage")
        SQLiteRunStore._validate_events(candidate, update.events, first_sequence=latest_sequence + 1)

    @staticmethod
    def _validate_events(state: AgentRunState, events: tuple[HarnessEvent, ...], *, first_sequence: int) -> None:
        if not events:
            raise HarnessProtocolError("durable update must include events")
        if events[-1].sequence != state.event_sequence:
            raise HarnessProtocolError("state event sequence must match final durable event")
        for offset, event in enumerate(events):
            if event.run_id != state.run_id:
                raise HarnessProtocolError("event run id must match state")
            if event.sequence != first_sequence + offset:
                raise HarnessProtocolError("durable event sequences must be contiguous")
            if event.state_revision != state.revision:
                raise HarnessProtocolError("event revision must match state")

    @staticmethod
    def _manifest_from_row(row: sqlite3.Row) -> RunVersionManifest:
        return RunVersionManifest.from_dict(_mapping(_load_json(row["version_manifest_json"])))

    @staticmethod
    def _require_compatible(stored: RunVersionManifest, expected: RunVersionManifest) -> None:
        if stored != expected:
            raise MigrationRequiredError(
                "run manifest is incompatible; explicit migration is required before resume"
            )


def _mapping(value: object) -> Mapping[str, object]:
    if not isinstance(value, Mapping):
        raise RunStoreError("stored JSON object must be a mapping")
    return value
