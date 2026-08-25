from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pytest

from src.agent_harness.context import (
    ContextBlock,
    ContextCompiler,
    ContextLayer,
    ContextSnapshot,
    NodeKind,
)
from src.agent_harness.kernel import HarnessKernel
from src.agent_harness.persistence import (
    MigrationRequiredError,
    RunVersionManifest,
    SQLiteRunStore,
)
from src.agent_harness.protocol import ArtifactRef, BudgetLedger, NodeResult, Objective, RunPhase, StatePatch, TaskKind, TransitionProposal
from src.agent_harness.tools import (
    Capability,
    CapabilityGrant,
    ToolGateway,
    ToolObservation,
    ToolRegistry,
    ToolRequest,
    ToolRisk,
    ToolSpec,
    ToolStatus,
)
from src.agent_harness.verification import (
    BoundedVerificationLoop,
    ClaimCandidate,
    EvidencePresenceVerifier,
    EvidenceRef,
    SQLResultVerifier,
    VerificationContext,
    VerificationDecision,
    VerifierRegistry,
)


@dataclass
class _FakeTool:
    spec: ToolSpec
    calls: list[ToolRequest]
    payload: dict[str, Any]

    def execute(self, request: ToolRequest, *, cancellation_token: object = None) -> ToolObservation:
        self.calls.append(request)
        return ToolObservation.success(data=self.payload)


class _RepeatingEvidenceSupplier:
    def __init__(self, evidence: EvidenceRef) -> None:
        self.evidence = evidence
        self.rounds: list[int] = []

    def collect(self, report: object, round_number: int) -> tuple[EvidenceRef, ...]:
        self.rounds.append(round_number)
        return (self.evidence,)


def _request(
    *,
    run_id: str = "run-1",
    action_id: str = "action-1",
    args: dict[str, Any] | None = None,
    key: str = "idempotency-1",
) -> ToolRequest:
    return ToolRequest(
        project_id="project-1",
        run_id=run_id,
        action_id=action_id,
        tool_name="fake_read",
        args=args or {"query": "select 1"},
        idempotency_key=key,
    )


def _grant(*capabilities: Capability) -> CapabilityGrant:
    return CapabilityGrant(
        project_id="project-1",
        capabilities=frozenset(capabilities),
        allowed_tools=frozenset({"fake_read"}),
    )


def _gateway(*, max_output_bytes: int = 1024) -> tuple[ToolGateway, _FakeTool]:
    adapter = _FakeTool(
        spec=ToolSpec(
            name="fake_read",
            capability=Capability.DATA_READ,
            risk=ToolRisk.READ_ONLY,
            max_output_bytes=max_output_bytes,
        ),
        calls=[],
        payload={"result": "ok"},
    )
    return ToolGateway(ToolRegistry((adapter,))), adapter


def _started(run_id: str = "run-1"):
    return HarnessKernel().start(
        run_id=run_id,
        task_kind=TaskKind.INVESTIGATION,
        objective=Objective("Investigate net revenue"),
        budget=BudgetLedger(max_steps=4, max_model_calls=0, max_tool_calls=4),
    )


def _manifest(*, harness_version: str = "harness-v1") -> RunVersionManifest:
    return RunVersionManifest(
        state_schema=1,
        harness_version=harness_version,
        context_manifest_version="context-v1",
        tool_manifest_version="tools-v1",
    )


def _snapshot() -> ContextSnapshot:
    return ContextSnapshot(
        snapshot_id="snapshot-1",
        project_id="project-1",
        project_revision="project-v1",
        policy_version="policy-v1",
        tool_manifest_version="tools-v1",
        blocks=(
            ContextBlock(
                block_id="policy",
                layer=ContextLayer.STABLE_POLICY,
                content="Only execute approved read-only tools.",
                source="policy",
                version="v1",
                selection_reason="runtime policy",
            ),
        ),
    )


def _candidate(*, evidence: tuple[EvidenceRef, ...] = (), key_number: bool = False) -> ClaimCandidate:
    return ClaimCandidate(
        claim_id="net-revenue",
        statement="Net revenue is 100.",
        definition="paid orders minus refunded amounts",
        evidence=evidence,
        key_number=key_number,
    )


def test_tool_gateway_denies_ungranted_capability_without_calling_adapter() -> None:
    gateway, adapter = _gateway()
    try:
        result = gateway.execute(_request(), grant=_grant(Capability.METADATA_READ))
    finally:
        gateway.close()

    assert result.status is ToolStatus.BLOCKED
    assert result.failure_code == "capability_denied"
    assert adapter.calls == []


def test_tool_gateway_idempotency_isolated_by_run_and_replays_within_run() -> None:
    gateway, adapter = _gateway()
    try:
        first = gateway.execute(_request(run_id="run-a"), grant=_grant(Capability.DATA_READ))
        replay = gateway.execute(
            _request(run_id="run-a", action_id="replay-action"),
            grant=_grant(Capability.DATA_READ),
        )
        other_run = gateway.execute(_request(run_id="run-b"), grant=_grant(Capability.DATA_READ))
    finally:
        gateway.close()

    assert first.status is ToolStatus.SUCCESS
    assert replay == first
    assert other_run.status is ToolStatus.SUCCESS
    assert [call.run_id for call in adapter.calls] == ["run-a", "run-b"]


def test_tool_gateway_rejects_conflicting_idempotency_key_without_second_effect() -> None:
    gateway, adapter = _gateway()
    try:
        gateway.execute(_request(args={"query": "select 1"}), grant=_grant(Capability.DATA_READ))
        conflict = gateway.execute(
            _request(action_id="changed-action", args={"query": "select 2"}),
            grant=_grant(Capability.DATA_READ),
        )
    finally:
        gateway.close()

    assert conflict.status is ToolStatus.BLOCKED
    assert conflict.failure_code == "idempotency_conflict"
    assert len(adapter.calls) == 1


def test_tool_gateway_bounds_large_adapter_output_before_returning_it() -> None:
    gateway, adapter = _gateway(max_output_bytes=96)
    adapter.payload = {"large": "x" * 1000}
    try:
        result = gateway.execute(_request(), grant=_grant(Capability.DATA_READ))
    finally:
        gateway.close()

    assert result.status is ToolStatus.SUCCESS
    assert result.data["truncated"] is True
    assert result.data["original_bytes"] > 96
    assert "large" not in result.data


def test_context_compiler_enforces_budgets_and_audits_large_artifacts_by_reference() -> None:
    artifact = ArtifactRef("artifact-1", "file:///project/large-result.json")
    snapshot = ContextSnapshot(
        snapshot_id="snapshot-artifact",
        project_id="project-1",
        project_revision="project-v1",
        policy_version="policy-v1",
        tool_manifest_version="tools-v1",
        blocks=(
            ContextBlock(
                block_id="artifact",
                layer=ContextLayer.ARTIFACT,
                content="large result " + ("x" * 2000),
                source="read_sql",
                version="result-v1",
                selection_reason="query output",
                artifact_ref=artifact,
            ),
        ),
    )
    compiled = ContextCompiler(snapshot, inline_artifact_token_limit=12).compile(
        state=_started().state,
        node=NodeKind.EXECUTE,
        token_budget=120,
        byte_budget=480,
    )

    artifact_entry = next(entry for entry in compiled.manifest if entry.block_id == "artifact")
    assert compiled.token_estimate <= compiled.token_budget
    assert compiled.byte_count <= compiled.byte_budget
    assert artifact_entry.disposition == "artifact_summary_with_ref"
    assert len(artifact_entry.content_sha256) == 64
    assert artifact.uri in compiled.content
    with pytest.raises(TypeError):
        compiled.metadata["project_id"] = "changed"  # type: ignore[index]


def test_sqlite_run_store_persists_updates_interrupts_and_resumes(tmp_path: Path) -> None:
    initial = _started("durable-run")
    planned = HarnessKernel().apply(
        initial.state,
        NodeResult(StatePatch(), TransitionProposal(RunPhase.PLAN)),
    )
    store_path = tmp_path / "harness.sqlite3"
    with SQLiteRunStore(store_path) as store:
        created = store.create_run(initial, version_manifest=_manifest(), context_snapshot=_snapshot())
        committed = store.append_update(created.revision, planned, context_snapshot=_snapshot())
        interrupted = store.interrupt(
            committed.run_id,
            reason="Need the accounting cutoff date.",
            expected_revision=committed.revision,
            context_snapshot=_snapshot(),
        )
        resumed = store.resume(
            committed.run_id,
            expected_manifest=_manifest(),
            expected_revision=committed.revision,
        )

        assert store.snapshot(committed.run_id) == committed
        assert [event.sequence for event in store.events(committed.run_id)] == [1, 2, 3, 4]
        assert interrupted.reason == "interrupt"
        assert resumed.revision == committed.revision
        assert resumed.context_snapshot == _snapshot()


def test_sqlite_run_store_rejects_manifest_mismatch_on_resume(tmp_path: Path) -> None:
    initial = _started("manifest-run")
    with SQLiteRunStore(tmp_path / "harness.sqlite3") as store:
        store.create_run(initial, version_manifest=_manifest())
        store.interrupt(initial.state.run_id, reason="Need input")

        assert store.manifest_status(initial.state.run_id, _manifest(harness_version="harness-v2")) == "migration_required"
        with pytest.raises(MigrationRequiredError):
            store.resume(
                initial.state.run_id,
                expected_manifest=_manifest(harness_version="harness-v2"),
            )


def test_verifier_requires_independent_evidence_for_key_numbers() -> None:
    primary = EvidenceRef("primary", "sql", "primary-fingerprint")
    report = VerifierRegistry((EvidencePresenceVerifier(),)).verify(
        (_candidate(evidence=(primary,), key_number=True),),
        VerificationContext(),
    )

    assert report.decision is VerificationDecision.NEEDS_MORE_EVIDENCE
    assert report.independent_evidence_missing is True
    assert any(finding.code == "independent_evidence_required" for finding in report.findings)


def test_verifier_rejects_claim_without_any_evidence() -> None:
    report = VerifierRegistry((EvidencePresenceVerifier(),)).verify(
        (_candidate(),),
        VerificationContext(),
    )

    assert report.decision is VerificationDecision.NEEDS_MORE_EVIDENCE
    assert any(finding.code == "evidence_missing" for finding in report.findings)


def test_sql_result_verifier_requires_expected_shape_and_non_null_values() -> None:
    evidence = EvidenceRef("sql-result", "sql", "sql-fingerprint", independent=True)
    report = VerifierRegistry(
        (
            EvidencePresenceVerifier(),
            SQLResultVerifier(required_columns=("claim_key", "claim_value"), non_null_columns=("claim_value",)),
        )
    ).verify(
        (_candidate(evidence=(evidence,), key_number=True),),
        VerificationContext(sql_rows=({"claim_key": "net_revenue"},)),
    )

    assert report.decision is VerificationDecision.REPLAN
    assert {finding.code for finding in report.findings} >= {"required_column_missing", "unexpected_null"}


def test_bounded_verification_loop_stops_when_supplier_repeats_existing_evidence() -> None:
    evidence = EvidenceRef("existing", "sql", "existing-fingerprint")
    supplier = _RepeatingEvidenceSupplier(evidence)
    report = BoundedVerificationLoop(max_rounds=3).run(
        registry=VerifierRegistry((EvidencePresenceVerifier(),)),
        candidates=(_candidate(key_number=True),),
        context=VerificationContext(evidence=(evidence,)),
        evidence_supplier=supplier,  # type: ignore[arg-type]
    )

    assert report.decision is VerificationDecision.NEEDS_MORE_EVIDENCE
    assert any(finding.code == "no_new_evidence" for finding in report.findings)
    assert supplier.rounds == [1]
