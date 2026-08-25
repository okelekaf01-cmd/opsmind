from __future__ import annotations

import threading
from pathlib import Path
from typing import Any

import duckdb
import pytest

from src.agent_harness import (
    ActivationPolicy,
    AgentHarnessService,
    AgentHarnessServiceConfig,
    BoundedVerificationLoop,
    BuildOutcome,
    BuildProject,
    BuildRunPhase,
    BuildStateError,
    BuildTest,
    BuildTestKind,
    Capability,
    CapabilityGrant,
    Clarification,
    HarnessServiceConfigurationError,
    InMemoryRunJournal,
    InvestigationGraph,
    InvestigationProgram,
    ModelSpec,
    SourceProfile,
    SpecialistWorkerPool,
    StaticInvestigationPlanner,
    TestSeverity as WarehouseTestSeverity,
    ToolGateway,
    ToolManifest,
    ToolRegistry,
    ToolRisk,
    ToolSpec,
    TaskBrief,
    VerifierRegistry,
    WarehouseBuildGraph,
    WorkerActivationEvidence,
    WorkerAssignment,
    WorkerBudget,
    WorkerCoordinator,
    WorkerObservation,
    WorkerResult,
    WorkerResultStatus,
    WorkerRole,
    WorkerUsage,
)
from src.agent_harness.warehouse_build import ApprovalRequiredError
from src.agent_harness.workers import StateProjection


class _RecordingWorker:
    """Injected local worker used to exercise coordinator boundaries."""

    def __init__(
        self,
        role: WorkerRole,
        *,
        observations: tuple[WorkerObservation, ...] = (),
        usage: WorkerUsage | None = None,
    ) -> None:
        self.role = role
        self.observations = observations
        self.usage = usage or WorkerUsage(turns=1, tokens=1)
        self.calls = 0

    def execute(self, *, worker_id: str, **_: Any) -> WorkerResult:
        self.calls += 1
        return WorkerResult(
            worker_id=worker_id,
            role=self.role,
            status=WorkerResultStatus.SUCCEEDED,
            observations=self.observations,
            usage=self.usage,
        )


class _RecordingFallback:
    def __init__(self, role: WorkerRole) -> None:
        self.role = role
        self.calls = 0

    def execute(self, *, worker_id: str, role: WorkerRole, **_: Any) -> WorkerResult:
        self.calls += 1
        return WorkerResult(
            worker_id=worker_id,
            role=role,
            status=WorkerResultStatus.SUCCEEDED,
            observations=(
                WorkerObservation("fallback", "worker", "serial fallback completed"),
            ),
            usage=WorkerUsage(turns=1, tokens=1),
        )


def _gateway() -> ToolGateway:
    return ToolGateway(ToolRegistry())


def _warehouse_plan(
    graph: WarehouseBuildGraph,
    *,
    project_id: str,
    plan_id: str,
    value: int = 1,
    minimum_rows: int = 1,
    sources: tuple[SourceProfile, ...] = (),
    sql: str | None = None,
) -> object:
    model = ModelSpec(
        model_id="facts-model",
        target_name="facts",
        sql=sql or f"CREATE TABLE facts AS SELECT {value} AS value",
    )
    return graph.architect(
        project_id=project_id,
        objective="Build a verified facts warehouse",
        sources=sources,
        models=(model,),
        tests=(
            BuildTest(
                test_id="facts-row-count",
                kind=BuildTestKind.ROW_COUNT,
                target_name="facts",
                config={"min": minimum_rows},
                severity=WarehouseTestSeverity.ERROR,
            ),
        ),
        rollback_description="Restore the previous managed warehouse backup.",
        plan_id=plan_id,
    )


def _stage_test_publish(graph: WarehouseBuildGraph, plan: object, *, suffix: str) -> object:
    approval = graph.approve(plan, actor_id="reviewer")
    staged = graph.stage(plan, approval, idempotency_key=f"stage-{suffix}")
    assert staged.phase is BuildRunPhase.STAGED
    tested = graph.test(staged, plan, idempotency_key=f"test-{suffix}")
    assert tested.phase is BuildRunPhase.TESTED
    published = graph.publish(tested, plan, idempotency_key=f"publish-{suffix}")
    assert published.phase is BuildRunPhase.PUBLISHED
    return published


def test_warehouse_lifecycle_publishes_recovers_and_rolls_back(tmp_path: Path) -> None:
    project = BuildProject("warehouse-project", tmp_path / "warehouse")
    graph = WarehouseBuildGraph()
    graph.register_project(project)

    first_plan = _warehouse_plan(graph, project_id=project.project_id, plan_id="facts-one", value=1)
    first_published = _stage_test_publish(graph, first_plan, suffix="one")
    assert first_published.outcome is BuildOutcome.PUBLISHED

    second_plan = _warehouse_plan(graph, project_id=project.project_id, plan_id="facts-two", value=2)
    second_published = _stage_test_publish(graph, second_plan, suffix="two")

    # A fresh graph must recover stable metadata instead of relying on RAM state.
    recovered_graph = WarehouseBuildGraph()
    recovered_graph.register_project(project)
    recovered = recovered_graph.investigation_artifact(project.project_id)
    assert recovered.plan_id == second_plan.plan_id
    assert recovered.warehouse_path == second_published.artifact.warehouse_path
    assert dict(recovered.investigation_db_config()) == {
        "dialect": "duckdb",
        "file": recovered.warehouse_path,
    }

    rolled_back = graph.rollback(project.project_id, idempotency_key="rollback-one")
    connection = duckdb.connect(rolled_back.warehouse_path, read_only=True)
    try:
        assert connection.execute("SELECT value FROM facts").fetchall() == [(1,)]
    finally:
        connection.close()


def test_warehouse_rejects_stage_without_live_matching_approval(tmp_path: Path) -> None:
    project = BuildProject("approval-project", tmp_path / "warehouse")
    graph = WarehouseBuildGraph()
    graph.register_project(project)
    plan = _warehouse_plan(graph, project_id=project.project_id, plan_id="approval-plan")
    rejected = graph.reject(plan, actor_id="reviewer", reason="Needs owner approval")

    with pytest.raises(ApprovalRequiredError):
        graph.stage(plan, rejected, idempotency_key="unapproved-stage")


def test_warehouse_failed_error_test_blocks_publish(tmp_path: Path) -> None:
    project = BuildProject("failed-test-project", tmp_path / "warehouse")
    graph = WarehouseBuildGraph()
    graph.register_project(project)
    plan = _warehouse_plan(
        graph,
        project_id=project.project_id,
        plan_id="failing-plan",
        minimum_rows=2,
    )
    approval = graph.approve(plan, actor_id="reviewer")
    staged = graph.stage(plan, approval, idempotency_key="failed-stage")
    tested = graph.test(staged, plan, idempotency_key="failed-test")

    assert tested.phase is BuildRunPhase.FAILED
    assert tested.outcome is BuildOutcome.TEST_FAILED
    with pytest.raises(BuildStateError):
        graph.publish(tested, plan, idempotency_key="blocked-publish")


def test_warehouse_materializes_local_source_read_only(tmp_path: Path) -> None:
    source_path = tmp_path / "source.duckdb"
    connection = duckdb.connect(str(source_path))
    try:
        connection.execute("CREATE TABLE seed AS SELECT 7 AS value")
    finally:
        connection.close()

    project = BuildProject("source-project", tmp_path / "warehouse")
    graph = WarehouseBuildGraph()
    graph.register_project(project)
    source = SourceProfile(
        source_id="source-orders",
        source_kind="local_duckdb",
        location=str(source_path),
        fingerprint="source-v1",
    )
    plan = _warehouse_plan(
        graph,
        project_id=project.project_id,
        plan_id="source-plan",
        sources=(source,),
        sql=f"CREATE TABLE facts AS SELECT value FROM {source.sql_namespace}.seed",
    )
    approval = graph.approve(plan, actor_id="reviewer")
    staged = graph.stage(plan, approval, idempotency_key="source-stage")

    assert staged.phase is BuildRunPhase.STAGED
    connection = duckdb.connect(str(source_path), read_only=True)
    try:
        assert connection.execute("SELECT value FROM seed").fetchall() == [(7,)]
        assert connection.execute("SHOW TABLES").fetchall() == [("seed",)]
    finally:
        connection.close()


def _parent_grant() -> CapabilityGrant:
    return CapabilityGrant(
        project_id="worker-project",
        capabilities=frozenset({Capability.METADATA_READ, Capability.DATA_READ}),
        allowed_tools=frozenset({"catalog", "read-sql"}),
    )


def _manifest(parent_grant: CapabilityGrant) -> ToolManifest:
    return ToolManifest.derive(
        parent_grant=parent_grant,
        tools=(
            ToolSpec("catalog", Capability.METADATA_READ, ToolRisk.READ_ONLY),
        ),
    )


def _activation_evidence(role: WorkerRole) -> WorkerActivationEvidence:
    return WorkerActivationEvidence(
        role=role,
        suite_id="golden-local",
        sample_count=10,
        baseline_quality=0.70,
        candidate_quality=0.80,
        baseline_coverage=0.70,
        candidate_coverage=0.80,
        baseline_latency_ms=100.0,
        candidate_latency_ms=90.0,
        candidate_cost=0.01,
        cost_cap=0.02,
    )


def _assignment(
    parent_grant: CapabilityGrant,
    *,
    worker_id: str,
    role: WorkerRole,
    evidence: WorkerActivationEvidence | None = None,
    fallback: _RecordingFallback | None = None,
    budget: WorkerBudget | None = None,
) -> WorkerAssignment:
    return WorkerAssignment(
        worker_id=worker_id,
        role=role,
        brief=TaskBrief(
            task_id=f"task-{worker_id}",
            parent_run_id="parent-run",
            project_id=parent_grant.project_id,
            objective="Inspect the assigned concern",
        ),
        state=StateProjection(
            run_id="parent-run",
            revision=1,
            phase="execute",
            objective="Investigate a local warehouse",
        ),
        manifest=_manifest(parent_grant),
        budget=budget or WorkerBudget(2, 100, 1.0, 1),
        activation_evidence=evidence,
        serial_fallback=fallback,
    )


def test_worker_default_is_disabled_and_golden_evidence_enables_role(tmp_path: Path) -> None:
    parent_grant = _parent_grant()
    worker = _RecordingWorker(WorkerRole.SCHEMA_SCOUT)
    gateway = _gateway()
    try:
        pool = SpecialistWorkerPool((worker,))
        disabled = WorkerCoordinator(pool=pool, gateway=gateway)
        assignment = _assignment(parent_grant, worker_id="schema-disabled", role=worker.role)
        result = disabled.coordinate((assignment,), parent_grant=parent_grant, run_root=tmp_path)
        assert result.results[0].status is WorkerResultStatus.DISABLED
        assert result.results[0].failure_code == "role_disabled_by_policy"
        assert worker.calls == 0

        enabled = WorkerCoordinator(
            pool=pool,
            gateway=gateway,
            activation_policy=ActivationPolicy(enabled_roles=frozenset({worker.role})),
        )
        activated = _assignment(
            parent_grant,
            worker_id="schema-enabled",
            role=worker.role,
            evidence=_activation_evidence(worker.role),
        )
        result = enabled.coordinate((activated,), parent_grant=parent_grant, run_root=tmp_path)
        assert result.results[0].status is WorkerResultStatus.SUCCEEDED
        assert worker.calls == 1
    finally:
        gateway.close()


def test_worker_manifest_cannot_expand_parent_grant() -> None:
    parent_grant = CapabilityGrant(
        project_id="worker-project",
        capabilities=frozenset({Capability.METADATA_READ}),
        allowed_tools=frozenset({"catalog"}),
    )
    write_spec = ToolSpec("read-sql", Capability.DATA_READ, ToolRisk.READ_ONLY)

    with pytest.raises(PermissionError):
        ToolManifest.derive(parent_grant=parent_grant, tools=(write_spec,))


def test_worker_coordinator_merges_parallel_conflicts_deterministically(tmp_path: Path) -> None:
    parent_grant = _parent_grant()
    left = _RecordingWorker(
        WorkerRole.SCHEMA_SCOUT,
        observations=(
            WorkerObservation("fact", "net_revenue", "value is 10", conflict_key="metric"),
        ),
    )
    right = _RecordingWorker(
        WorkerRole.CLAIM_VERIFIER,
        observations=(
            WorkerObservation("fact", "net_revenue", "value is 12", conflict_key="metric"),
        ),
    )
    gateway = _gateway()
    try:
        coordinator = WorkerCoordinator(
            pool=SpecialistWorkerPool((left, right)),
            gateway=gateway,
            activation_policy=ActivationPolicy(enabled_roles=frozenset({left.role, right.role})),
            max_parallel_workers=2,
        )
        assignments = (
            _assignment(parent_grant, worker_id="schema", role=left.role, evidence=_activation_evidence(left.role)),
            _assignment(parent_grant, worker_id="claims", role=right.role, evidence=_activation_evidence(right.role)),
        )
        result = coordinator.coordinate(assignments, parent_grant=parent_grant, run_root=tmp_path)

        assert [item.status for item in result.results] == [
            WorkerResultStatus.SUCCEEDED,
            WorkerResultStatus.SUCCEEDED,
        ]
        assert len(result.observations) == 2
        assert len(result.conflicts) == 1
        assert result.conflicts[0].conflict_key == "metric"
    finally:
        gateway.close()


def test_worker_uses_fallback_and_enforces_worker_budget(tmp_path: Path) -> None:
    parent_grant = _parent_grant()
    fallback = _RecordingFallback(WorkerRole.SCHEMA_SCOUT)
    over_budget = _RecordingWorker(
        WorkerRole.CLAIM_VERIFIER,
        usage=WorkerUsage(turns=2, tokens=1),
    )
    gateway = _gateway()
    try:
        coordinator = WorkerCoordinator(
            pool=SpecialistWorkerPool((over_budget,)),
            gateway=gateway,
            activation_policy=ActivationPolicy(enabled_roles=frozenset({over_budget.role})),
        )
        fallback_assignment = _assignment(
            parent_grant,
            worker_id="fallback",
            role=WorkerRole.SCHEMA_SCOUT,
            fallback=fallback,
        )
        budget_assignment = _assignment(
            parent_grant,
            worker_id="over-budget",
            role=over_budget.role,
            evidence=_activation_evidence(over_budget.role),
            budget=WorkerBudget(1, 100, 1.0, 1),
        )
        result = coordinator.coordinate(
            (fallback_assignment, budget_assignment),
            parent_grant=parent_grant,
            run_root=tmp_path,
        )

        by_id = {item.worker_id: item for item in result.results}
        assert fallback.calls == 1
        assert by_id["fallback"].status is WorkerResultStatus.SUCCEEDED
        assert by_id["over-budget"].status is WorkerResultStatus.BUDGET_EXHAUSTED
        assert by_id["over-budget"].failure_code == "worker_budget_exhausted"
    finally:
        gateway.close()


def test_worker_parent_cancellation_prevents_dispatch(tmp_path: Path) -> None:
    parent_grant = _parent_grant()
    worker = _RecordingWorker(WorkerRole.SCHEMA_SCOUT)
    cancellation = threading.Event()
    cancellation.set()
    gateway = _gateway()
    try:
        coordinator = WorkerCoordinator(
            pool=SpecialistWorkerPool((worker,)),
            gateway=gateway,
            activation_policy=ActivationPolicy(enabled_roles=frozenset({worker.role})),
        )
        assignment = _assignment(
            parent_grant,
            worker_id="cancelled",
            role=worker.role,
            evidence=_activation_evidence(worker.role),
        )
        result = coordinator.coordinate(
            (assignment,),
            parent_grant=parent_grant,
            run_root=tmp_path,
            cancellation_token=cancellation,
        )

        assert result.results[0].status is WorkerResultStatus.CANCELLED
        assert result.results[0].failure_code == "parent_cancelled"
        assert worker.calls == 0
    finally:
        gateway.close()


def _service_config(gateway: ToolGateway, *, workers_enabled: bool = False) -> AgentHarnessServiceConfig:
    planner = StaticInvestigationPlanner(
        InvestigationProgram(
            plan=(),
            hypotheses=(),
            explore_actions=(),
            execute_actions=(),
            repair_actions=(),
            claims=(),
            response="",
            clarification=Clarification("Which period should be investigated?"),
        )
    )
    return AgentHarnessServiceConfig(
        gateway=gateway,
        grant=CapabilityGrant("service-project", frozenset()),
        planner=planner,
        journal=InMemoryRunJournal(),
        verifiers=VerifierRegistry(),
        verification_loop=BoundedVerificationLoop(max_rounds=1),
        workers_enabled=workers_enabled,
        worker_pool=SpecialistWorkerPool() if workers_enabled else None,
    )


def test_service_composes_default_graphs_and_requires_explicit_worker_opt_in() -> None:
    gateway = _gateway()
    try:
        service = AgentHarnessService(_service_config(gateway))
        assert isinstance(service.build_investigation_graph(), InvestigationGraph)
        assert isinstance(service.build_warehouse_graph(), WarehouseBuildGraph)
        with pytest.raises(HarnessServiceConfigurationError, match="workers are disabled"):
            service.build_worker_coordinator()

        enabled_service = AgentHarnessService(_service_config(gateway, workers_enabled=True))
        assert isinstance(enabled_service.build_worker_coordinator(), WorkerCoordinator)
    finally:
        gateway.close()
