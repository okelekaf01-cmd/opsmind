"""Durable Agent Mode Task control API."""

from __future__ import annotations

from dataclasses import asdict, is_dataclass
from typing import Any, Literal, Mapping

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel, Field

from src.api.dependencies import get_current_user
from src.api.deps import get_opsmind_core, get_query_runtime, get_task_service
from src.agent_tasks.models import SideEffectClass, SideEffectStatus
from src.agent_tasks.store import InvalidTaskTransitionError, TaskRevisionConflictError
from src.runtime import CancelQuery, Principal, QueryRuntime


router = APIRouter(tags=["tasks"])

TASK_TEMPLATE = "sql_investigation"
_ROLE_FOR_KIND = {
    "sql_investigation": "sql_worker",
    "sql_worker": "sql_worker",
    "catalog": "sql_worker",
    "report": "report_worker",
    "report_worker": "report_worker",
    "evidence_report": "report_worker",
}
_ALLOWED_WORKER_ROLES = frozenset(_ROLE_FOR_KIND.values())


class CreateTaskRequest(BaseModel):
    """Phase-C task creation while preserving the original simple request."""

    session_id: str = Field(min_length=1, max_length=128)
    objective: str = Field(min_length=1, max_length=20_000)
    model_preset: Literal["fast", "deep", "pro"] = "fast"
    acceptance_contract: dict[str, Any] | str = Field(default_factory=dict)
    steps: list["TaskStepRequest"] | None = Field(default=None, max_length=32)
    # ``plan`` is accepted as an adapter alias for the desktop Task Center.
    # The public contract is normalized through the same restricted step shape.
    plan: dict[str, Any] | None = None
    budget: dict[str, Any] = Field(default_factory=dict)
    capability_policy: dict[str, Any] = Field(default_factory=dict)
    max_replans: int = Field(default=1, ge=0, le=3)


class TaskStepRequest(BaseModel):
    """Restricted public step shape; the service remains the policy gate."""

    key: str = Field(min_length=1, max_length=128)
    kind: str | None = Field(default=None, min_length=1, max_length=64)
    worker_role: str | None = Field(default=None, min_length=1, max_length=64)
    dependencies: list[str] = Field(default_factory=list, max_length=32)
    objective: str | None = Field(default=None, max_length=20_000)
    input: dict[str, Any] = Field(default_factory=dict)
    capabilities: dict[str, Any] = Field(default_factory=dict)
    side_effect_class: Literal[
        "READ_ONLY", "IDEMPOTENT_WRITE", "NON_IDEMPOTENT_WRITE"
    ] = "READ_ONLY"
    budget: dict[str, Any] = Field(default_factory=dict)
    acceptance_checks: dict[str, Any] = Field(default_factory=dict)
    retry_limit: int = Field(default=0, ge=0, le=5)
    timeout_seconds: int = Field(default=300, ge=1, le=3_600)

    def to_plan_payload(self, *, base_input: Mapping[str, Any]) -> dict[str, Any]:
        kind = (self.kind or self.worker_role or "").strip()
        worker_role = (self.worker_role or _ROLE_FOR_KIND.get(kind, "")).strip()
        canonical_role = _ROLE_FOR_KIND.get(kind)
        if canonical_role is None or worker_role not in _ALLOWED_WORKER_ROLES:
            raise ValueError("未知或不允许的 worker_role")
        if canonical_role != worker_role:
            raise ValueError("kind 与 worker_role 不匹配")
        # This composition only registers read-only workers.  Future writer
        # roles must be added with their approved ledger gateway, never merely
        # accepted by the HTTP request schema.
        if self.side_effect_class != SideEffectClass.READ_ONLY.value:
            raise ValueError("当前公开 worker 只允许 READ_ONLY；写操作必须经 Approval 和 Side-effect Ledger 注册")
        step_input = dict(base_input)
        step_input.update(self.input)
        # These values come from the authenticated user and authorized session.
        # A custom plan may add data inputs, but cannot replace execution identity.
        for key in ("principal_id", "session_id"):
            step_input[key] = base_input[key]
        if self.objective is not None:
            step_input["objective"] = self.objective.strip()
        return {
            "key": self.key.strip(),
            "kind": kind,
            "worker_role": worker_role,
            "dependencies": [item.strip() for item in self.dependencies],
            "input": step_input,
            "capability_grant": dict(self.capabilities),
            "acceptance_checks": dict(self.acceptance_checks),
            "retry_limit": self.retry_limit,
            "timeout_seconds": self.timeout_seconds,
            "side_effect_class": self.side_effect_class,
            "budget": dict(self.budget),
        }


class RerunTaskRequest(BaseModel):
    expected_revision: int | None = Field(default=None, ge=0)


# FastAPI supports both Pydantic major versions used by supported local
# installations; resolve the forward-declared optional step list explicitly.
if hasattr(CreateTaskRequest, "model_rebuild"):
    CreateTaskRequest.model_rebuild()
else:  # pragma: no cover - Pydantic v1 compatibility
    CreateTaskRequest.update_forward_refs()


class ApprovalDecisionRequest(BaseModel):
    reason: str | None = Field(default=None, max_length=10_000)
    expected_revision: int | None = Field(default=None, ge=0)


class ReconcileSideEffectRequest(BaseModel):
    resolution: Literal["succeeded", "failed"]
    receipt: dict[str, Any] | str | None = None
    reason: str | None = Field(default=None, max_length=10_000)
    expected_revision: int | None = Field(default=None, ge=0)


def _to_payload(value: Any) -> Any:
    """Convert the task layer's immutable records to JSON-compatible values."""
    if is_dataclass(value):
        value = asdict(value)
    if isinstance(value, Mapping):
        return {str(key): _to_payload(item) for key, item in value.items()}
    if isinstance(value, tuple | list):
        return [_to_payload(item) for item in value]
    if hasattr(value, "value"):
        return _to_payload(value.value)
    return value


def _not_found(exc: Exception) -> HTTPException:
    # TaskService deliberately uses a single not-found outcome for absent and
    # foreign-owned records, so task IDs cannot be used for discovery.
    return HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="任务不存在")


def _conflict(exc: Exception) -> HTTPException:
    return HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc))


def _bad_request(exc: Exception) -> HTTPException:
    return HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(exc))


def _snapshot_payload(service: Any, snapshot: Any, *, owner_id: str) -> dict[str, Any]:
    """Expose Phase-C inspection facets without changing the legacy snapshot."""
    payload = _to_payload(snapshot)
    task_id = snapshot.task.task_id
    payload["plan"] = _to_payload(service.get_plan(task_id=task_id, principal_id=owner_id))
    payload["conflicts"] = _to_payload(
        service.list_artifact_conflicts(task_id=task_id, principal_id=owner_id)
    )
    payload["budget"] = _to_payload(
        service.run_budget(task_id=task_id, principal_id=owner_id)
    )
    return payload


def _step_from_plan_payload(value: Mapping[str, Any]) -> TaskStepRequest:
    """Normalize the UI's plan representation to the restricted API schema."""
    payload = dict(value)
    if "key" not in payload and "logical_key" in payload:
        payload["key"] = payload["logical_key"]
    if "capabilities" not in payload and "capability_grant" in payload:
        payload["capabilities"] = payload["capability_grant"]
    if hasattr(TaskStepRequest, "model_validate"):
        return TaskStepRequest.model_validate(payload)
    return TaskStepRequest.parse_obj(payload)


@router.post("/tasks", status_code=status.HTTP_201_CREATED)
async def create_task(
    body: CreateTaskRequest,
    service=Depends(get_task_service),
    core=Depends(get_opsmind_core),
    current_user=Depends(get_current_user),
):
    owner_id = str(current_user["id"])
    session_id = body.session_id.strip()
    session = core.context_manager.db.get_session(session_id, user_id=owner_id)
    if session is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="会话不存在")
    # A task is owned by the data project when the authorized session has been
    # migrated to one.  Keep the former session-scoped value for legacy
    # sessions so existing task history and callers remain usable.
    project_id = str(session.get("project_id") or session_id)
    contract = (
        body.acceptance_contract
        if isinstance(body.acceptance_contract, dict)
        else {
            "criteria": body.acceptance_contract.strip(),
            "require_output": True,
            "required_output_keys": ["outcome", "response"],
        }
    )
    try:
        base_input = {
            "session_id": session_id,
            "objective": body.objective.strip(),
            "model_preset": body.model_preset,
            "principal_id": owner_id,
            "template": TASK_TEMPLATE,
        }
        dag = None
        step_requests = body.steps
        plan_budget = body.budget
        plan_replans = body.max_replans
        if step_requests is None and body.plan is not None:
            raw_steps = body.plan.get("steps")
            if not isinstance(raw_steps, list) or not all(
                isinstance(item, Mapping) for item in raw_steps
            ):
                raise ValueError("plan.steps 必须是对象数组")
            step_requests = [_step_from_plan_payload(item) for item in raw_steps]
            if not plan_budget and isinstance(body.plan.get("budget"), Mapping):
                plan_budget = dict(body.plan["budget"])
            if isinstance(body.plan.get("max_replans"), int):
                plan_replans = body.plan["max_replans"]
                if not 0 <= plan_replans <= 3:
                    raise ValueError("plan.max_replans 必须在 0 到 3 之间")
        if step_requests is not None:
            dag = {
                "version": "dag/v1",
                "max_replans": plan_replans,
                "steps": [step.to_plan_payload(base_input=base_input) for step in step_requests],
            }
        task = service.create_dag_task(
            project_id=project_id,
            principal_id=owner_id,
            objective=body.objective.strip(),
            input_snapshot=base_input,
            dag=dag,
            acceptance_contract=contract,
            capability_policy=body.capability_policy,
            budget=plan_budget,
        )
    except (KeyError, LookupError, PermissionError) as exc:
        raise _not_found(exc) from exc
    except ValueError as exc:
        raise _bad_request(exc) from exc
    return _snapshot_payload(service, task, owner_id=owner_id)


@router.get("/tasks")
async def list_tasks(
    service=Depends(get_task_service),
    current_user=Depends(get_current_user),
):
    tasks = service.list_for_principal(principal_id=str(current_user["id"]))
    return {"tasks": _to_payload(tasks)}


@router.get("/tasks/{task_id}")
async def get_task(
    task_id: str,
    service=Depends(get_task_service),
    current_user=Depends(get_current_user),
):
    try:
        task = service.task_detail(task_id=task_id, principal_id=str(current_user["id"]))
    except (KeyError, LookupError, PermissionError) as exc:
        raise _not_found(exc) from exc
    return _snapshot_payload(service, task, owner_id=str(current_user["id"]))


@router.post("/tasks/{task_id}/rerun", status_code=status.HTTP_201_CREATED)
async def rerun_task(
    task_id: str,
    body: RerunTaskRequest | None = None,
    service=Depends(get_task_service),
    current_user=Depends(get_current_user),
):
    owner_id = str(current_user["id"])
    try:
        snapshot = service.rerun(
            task_id=task_id,
            principal_id=owner_id,
            expected_revision=(body.expected_revision if body else None),
        )
    except (KeyError, LookupError, PermissionError) as exc:
        raise _not_found(exc) from exc
    except (ValueError, InvalidTaskTransitionError, TaskRevisionConflictError) as exc:
        raise _conflict(exc) from exc
    return _snapshot_payload(service, snapshot, owner_id=owner_id)


@router.get("/tasks/{task_id}/events")
async def list_task_events(
    task_id: str,
    after: int = Query(default=0, ge=0),
    service=Depends(get_task_service),
    current_user=Depends(get_current_user),
):
    try:
        events = service.events(
            task_id=task_id,
            principal_id=str(current_user["id"]),
            after=after,
        )
    except (KeyError, LookupError, PermissionError) as exc:
        raise _not_found(exc) from exc
    serialized = _to_payload(events)
    for event in serialized:
        event["event"] = event["kind"]
        event["data"] = event["payload"]
    return {"events": serialized}


async def _transition_task(
    task_id: str,
    operation: Literal["pause", "resume", "cancel"],
    service: Any,
    owner_id: str,
    runtime: QueryRuntime | None = None,
):
    try:
        detail = service.task_detail(task_id=task_id, principal_id=owner_id)
        task = getattr(service, operation)(
            task_id=task_id,
            principal_id=owner_id,
        )
    except (KeyError, LookupError, PermissionError) as exc:
        raise _not_found(exc) from exc
    except (ValueError, InvalidTaskTransitionError, TaskRevisionConflictError) as exc:
        raise _conflict(exc) from exc
    if runtime is not None and operation in {"pause", "cancel"}:
        await runtime.cancel(
            CancelQuery(
                principal=Principal(subject=owner_id),
                session_id=str(detail.run.input_snapshot["session_id"]),
            )
        )
    return _to_payload(task)


@router.post("/tasks/{task_id}/pause")
async def pause_task(
    task_id: str,
    service=Depends(get_task_service),
    runtime=Depends(get_query_runtime),
    current_user=Depends(get_current_user),
):
    return await _transition_task(task_id, "pause", service, str(current_user["id"]), runtime)


@router.post("/tasks/{task_id}/resume")
async def resume_task(
    task_id: str,
    service=Depends(get_task_service),
    current_user=Depends(get_current_user),
):
    return await _transition_task(task_id, "resume", service, str(current_user["id"]))


@router.post("/tasks/{task_id}/cancel")
async def cancel_task(
    task_id: str,
    service=Depends(get_task_service),
    runtime=Depends(get_query_runtime),
    current_user=Depends(get_current_user),
):
    return await _transition_task(task_id, "cancel", service, str(current_user["id"]), runtime)


@router.get("/tasks/{task_id}/approvals")
async def list_task_approvals(
    task_id: str,
    service=Depends(get_task_service),
    current_user=Depends(get_current_user),
):
    try:
        approvals = service.list_approvals(
            task_id=task_id,
            principal_id=str(current_user["id"]),
        )
    except (KeyError, LookupError, PermissionError) as exc:
        raise _not_found(exc) from exc
    return {"approvals": _to_payload(approvals)}


async def _decide_approval(
    *,
    task_id: str,
    approval_id: str,
    approved: bool,
    body: ApprovalDecisionRequest,
    service: Any,
    owner_id: str,
):
    try:
        approval = service.decide_approval(
            task_id=task_id,
            approval_id=approval_id,
            principal_id=owner_id,
            approved=approved,
            note=body.reason,
            expected_revision=body.expected_revision,
        )
    except (KeyError, LookupError, PermissionError) as exc:
        raise _not_found(exc) from exc
    except (ValueError, InvalidTaskTransitionError, TaskRevisionConflictError) as exc:
        raise _conflict(exc) from exc
    return {"approval": _to_payload(approval)}


@router.post("/tasks/{task_id}/approvals/{approval_id}/approve")
async def approve_task_approval(
    task_id: str,
    approval_id: str,
    body: ApprovalDecisionRequest | None = None,
    service=Depends(get_task_service),
    current_user=Depends(get_current_user),
):
    return await _decide_approval(
        task_id=task_id,
        approval_id=approval_id,
        approved=True,
        body=body or ApprovalDecisionRequest(),
        service=service,
        owner_id=str(current_user["id"]),
    )


@router.post("/tasks/{task_id}/approvals/{approval_id}/reject")
async def reject_task_approval(
    task_id: str,
    approval_id: str,
    body: ApprovalDecisionRequest | None = None,
    service=Depends(get_task_service),
    current_user=Depends(get_current_user),
):
    return await _decide_approval(
        task_id=task_id,
        approval_id=approval_id,
        approved=False,
        body=body or ApprovalDecisionRequest(),
        service=service,
        owner_id=str(current_user["id"]),
    )


@router.get("/tasks/{task_id}/side-effects")
async def list_task_side_effects(
    task_id: str,
    service=Depends(get_task_service),
    current_user=Depends(get_current_user),
):
    try:
        effects = service.list_side_effects(
            task_id=task_id,
            principal_id=str(current_user["id"]),
        )
    except (KeyError, LookupError, PermissionError) as exc:
        raise _not_found(exc) from exc
    return {"side_effects": _to_payload(effects)}


@router.post("/tasks/{task_id}/side-effects/{side_effect_id}/reconcile")
async def reconcile_task_side_effect(
    task_id: str,
    side_effect_id: str,
    body: ReconcileSideEffectRequest,
    service=Depends(get_task_service),
    current_user=Depends(get_current_user),
):
    resolution: dict[str, Any] = {}
    if body.receipt is not None:
        resolution["receipt"] = body.receipt
    if body.reason:
        resolution["reason"] = body.reason
    try:
        effect = service.reconcile_side_effect(
            task_id=task_id,
            side_effect_id=side_effect_id,
            principal_id=str(current_user["id"]),
            resolved_status=(
                SideEffectStatus.SUCCEEDED
                if body.resolution == "succeeded"
                else SideEffectStatus.FAILED
            ),
            resolution=resolution or None,
            expected_revision=body.expected_revision,
        )
    except (KeyError, LookupError, PermissionError) as exc:
        raise _not_found(exc) from exc
    except (ValueError, InvalidTaskTransitionError, TaskRevisionConflictError) as exc:
        raise _conflict(exc) from exc
    return {"side_effect": _to_payload(effect)}
