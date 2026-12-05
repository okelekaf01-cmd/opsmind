from __future__ import annotations

import pytest

from src.agent_harness.claim_graph import ClaimGraph, ClaimKind, ClaimNode, ClaimState, EvidenceBinding


def evidence(key):
    return (EvidenceBinding(key, f"{key}/v1"),)


def graph():
    return ClaimGraph((
        ClaimNode("a", "Revenue fell", ClaimKind.FACT, evidence=evidence("sales"), state=ClaimState.VERIFIED),
        ClaimNode("b", "Churn rose", ClaimKind.FACT, evidence=evidence("churn"), state=ClaimState.VERIFIED),
        ClaimNode("c", "Churn explains the decline", ClaimKind.CONCLUSION, dependencies=("a", "b")),
        ClaimNode("d", "Recall may help", ClaimKind.HYPOTHESIS, dependencies=("c",)),
        ClaimNode("unrelated", "Inventory is stable", ClaimKind.FACT, evidence=evidence("stock"), state=ClaimState.VERIFIED),
    ))


def test_verified_parents_do_not_automatically_verify_a_causal_conclusion():
    value = graph()
    assert value.state("c") == ClaimState.HYPOTHESIS
    assert value.state("d") == ClaimState.HYPOTHESIS
    with pytest.raises(ValueError, match="own evidence"):
        value.with_verdict("c", ClaimState.VERIFIED)


def test_conditional_hypotheses_remain_visible_without_becoming_facts():
    value = graph().with_verdict("a", ClaimState.REJECTED)
    projection = value.project_report()
    assert {node.claim_id for node in projection.verified} == {"b", "unrelated"}
    assert {node.claim_id for node in projection.hypotheses} == {"c", "d"}
    assert {node.claim_id for node in projection.withheld} == {"a"}
    with pytest.raises(ValueError, match="dependencies"):
        value.with_verdict("c", ClaimState.VERIFIED, evidence=evidence("experiment"))


def test_rejected_fact_invalidates_all_previously_verified_descendants():
    value = graph().with_verdict("c", ClaimState.VERIFIED, evidence=evidence("experiment"))
    value = value.with_verdict("d", ClaimState.VERIFIED, evidence=evidence("trial"))
    rejected = value.with_verdict("a", ClaimState.REJECTED)
    assert rejected.affected("a") == {"c", "d"}
    assert rejected.state("c") == rejected.state("d") == ClaimState.STALE
    assert rejected.state("unrelated") == ClaimState.VERIFIED
    assert value.state("a") == ClaimState.VERIFIED  # the old snapshot is unchanged


def test_recovery_of_parent_does_not_resurrect_old_conclusions():
    value = graph().with_verdict("c", ClaimState.VERIFIED, evidence=evidence("experiment"))
    stale = value.with_verdict("a", ClaimState.REJECTED).with_verdict("a", ClaimState.VERIFIED, evidence=evidence("sales"))
    assert stale.state("c") == ClaimState.STALE
    assert stale.with_verdict("c", ClaimState.VERIFIED, evidence=evidence("new-experiment")).state("c") == ClaimState.VERIFIED


def test_evidence_version_change_requires_selective_reverification():
    value = graph().with_verdict("c", ClaimState.VERIFIED, evidence=evidence("experiment"))
    assert value.invalidate_evidence("sales", "sales/v1").state("a") == ClaimState.VERIFIED
    changed = value.invalidate_evidence("sales", "sales/v2")
    assert changed.state("a") == changed.state("c") == ClaimState.STALE
    assert changed.state("b") == changed.state("unrelated") == ClaimState.VERIFIED
    assert not any(node.claim_id in {"a", "c"} for node in changed.project_report().verified)


def test_old_evidence_cannot_restore_a_claim_after_source_version_changes():
    changed = graph().invalidate_evidence("sales", "sales/v2")
    with pytest.raises(ValueError, match="stale"):
        changed.with_verdict("a", ClaimState.VERIFIED, evidence=evidence("sales"))
    current = changed.with_verdict("a", ClaimState.VERIFIED, evidence=(EvidenceBinding("sales", "sales/v2"),))
    assert current.state("a") == ClaimState.VERIFIED
    removed = current.invalidate_evidence("sales", None)
    with pytest.raises(ValueError, match="stale"):
        removed.with_verdict("a", ClaimState.VERIFIED, evidence=(EvidenceBinding("sales", "sales/v2"),))


def test_statement_revision_keeps_old_snapshot_and_invalidates_descendants():
    value = graph().with_verdict("c", ClaimState.VERIFIED, evidence=evidence("experiment"))
    revised = value.revise("a", statement="Revenue rose")
    assert revised.nodes["a"].revision == 2
    assert revised.state("a") == ClaimState.HYPOTHESIS
    assert revised.state("c") == ClaimState.STALE
    assert value.nodes["a"].statement == "Revenue fell"


@pytest.mark.parametrize("nodes", [
    (ClaimNode("a", "A", ClaimKind.FACT, dependencies=("missing",)),),
    (ClaimNode("a", "A", ClaimKind.FACT, dependencies=("b",)), ClaimNode("b", "B", ClaimKind.FACT, dependencies=("a",))),
    (ClaimNode("a", "A", ClaimKind.FACT), ClaimNode("a", "Duplicate", ClaimKind.FACT)),
])
def test_invalid_dependency_graph_is_rejected(nodes):
    with pytest.raises(ValueError):
        ClaimGraph(nodes)


def test_verified_claim_cannot_be_constructed_without_its_own_evidence():
    with pytest.raises(ValueError, match="evidence"):
        ClaimNode("a", "Unsupported", ClaimKind.FACT, state=ClaimState.VERIFIED)


def test_imported_verified_conclusion_cannot_bypass_uncertain_prerequisites():
    with pytest.raises(ValueError, match="dependencies"):
        ClaimGraph((
            ClaimNode("a", "Uncertain input", ClaimKind.HYPOTHESIS),
            ClaimNode("b", "Claimed fact", ClaimKind.CONCLUSION, dependencies=("a",), evidence=evidence("proof"), state=ClaimState.VERIFIED),
        ))


def test_repeated_identical_verdict_does_not_invalidate_descendants():
    value = graph().with_verdict("c", ClaimState.VERIFIED, evidence=evidence("experiment"))
    assert value.with_verdict("a", ClaimState.VERIFIED, evidence=evidence("sales")) is value


def test_harness_publication_uses_the_claim_contract_and_requires_evidence():
    from src.agent_harness.verification import ClaimCandidate, EvidenceRef, VerificationDecision, VerificationReport

    report = VerificationReport(
        decision=VerificationDecision.PASS, findings=(), limitations=(),
        verified_claim_ids=("a",), rejected_claim_ids=(), evidence_fingerprints=("sales/v1",),
    )
    candidate = ClaimCandidate("a", "Revenue fell", "confirmed revenue", evidence=(EvidenceRef("sales", "sql", "sales/v1"),))
    assert report.to_harness_update((candidate,)).patch.append_claims[0].claim_id == "a"
    unsupported = ClaimCandidate("a", "Revenue fell", "unconfirmed revenue")
    with pytest.raises(ValueError, match="verification evidence"):
        report.to_harness_update((unsupported,))
