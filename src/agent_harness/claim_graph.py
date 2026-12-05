"""Internal, immutable claim dependencies; separate from task execution DAGs.

Only a verifier supplies verdicts. Successful prerequisites never authorize a
new conclusion by themselves. Changes invalidate existing dependent verdicts
until those claims are explicitly verified again. No persistence or wire
protocol is defined here.
"""
from __future__ import annotations

from dataclasses import dataclass, replace
from enum import Enum
from types import MappingProxyType
from typing import Mapping


class ClaimKind(str, Enum):
    FACT = "FACT"
    HYPOTHESIS = "HYPOTHESIS"
    CONCLUSION = "CONCLUSION"


class ClaimState(str, Enum):
    VERIFIED = "VERIFIED"
    HYPOTHESIS = "HYPOTHESIS"
    REJECTED = "REJECTED"
    STALE = "STALE"


@dataclass(frozen=True)
class EvidenceBinding:
    reference: str
    fingerprint: str

    def __post_init__(self) -> None:
        if not self.reference.strip() or not self.fingerprint.strip():
            raise ValueError("evidence reference and fingerprint are required")


@dataclass(frozen=True)
class ClaimNode:
    claim_id: str
    statement: str
    kind: ClaimKind
    dependencies: tuple[str, ...] = ()
    evidence: tuple[EvidenceBinding, ...] = ()
    state: ClaimState = ClaimState.HYPOTHESIS
    revision: int = 1

    def __post_init__(self) -> None:
        if not self.claim_id.strip() or not self.statement.strip():
            raise ValueError("claim id and statement are required")
        if not isinstance(self.kind, ClaimKind) or not isinstance(self.state, ClaimState):
            raise TypeError("claim kind and state must be typed values")
        if type(self.dependencies) is not tuple or any(not isinstance(dep, str) or not dep.strip() for dep in self.dependencies):
            raise TypeError("dependencies must be a tuple of claim ids")
        if len(set(self.dependencies)) != len(self.dependencies):
            raise ValueError("duplicate claim dependencies")
        if type(self.evidence) is not tuple or any(not isinstance(item, EvidenceBinding) for item in self.evidence):
            raise TypeError("evidence must be a tuple of bindings")
        if len({item.reference for item in self.evidence}) != len(self.evidence):
            raise ValueError("duplicate evidence references")
        if type(self.revision) is not int or self.revision < 1:
            raise ValueError("claim revision must be a positive integer")
        if self.state is ClaimState.VERIFIED and not self.evidence:
            raise ValueError("verified claims require their own verification evidence")


@dataclass(frozen=True)
class ReportProjection:
    verified: tuple[ClaimNode, ...]
    hypotheses: tuple[ClaimNode, ...]
    withheld: tuple[ClaimNode, ...]


class ClaimGraph:
    def __init__(self, nodes: tuple[ClaimNode, ...], *, evidence_versions: Mapping[str, str | None] | None = None) -> None:
        by_id = {node.claim_id: node for node in nodes}
        if len(by_id) != len(nodes):
            raise ValueError("claim ids must be unique")
        dependents: dict[str, set[str]] = {key: set() for key in by_id}
        for node in nodes:
            for parent in node.dependencies:
                if parent not in by_id:
                    raise ValueError("claim dependency does not exist")
                dependents[parent].add(node.claim_id)
        visiting: set[str] = set()
        visited: set[str] = set()

        def visit(key: str) -> None:
            if key in visiting:
                raise ValueError("claim graph must be acyclic")
            if key in visited:
                return
            visiting.add(key)
            for parent in by_id[key].dependencies:
                visit(parent)
            visiting.remove(key)
            visited.add(key)

        for key in by_id:
            visit(key)
        self.nodes: Mapping[str, ClaimNode] = MappingProxyType(by_id)
        self._dependents = {key: frozenset(value) for key, value in dependents.items()}
        versions = dict(evidence_versions or {})
        for node in nodes:
            for binding in node.evidence:
                versions.setdefault(binding.reference, binding.fingerprint)
                if node.state is ClaimState.VERIFIED and versions[binding.reference] != binding.fingerprint:
                    raise ValueError("verified evidence fingerprint is stale")
        self._evidence_versions = MappingProxyType(versions)
        for node in nodes:
            if node.state is ClaimState.VERIFIED and any(self.state(parent) is not ClaimState.VERIFIED for parent in node.dependencies):
                raise ValueError("verified claim dependencies must also be verified")

    def state(self, claim_id: str) -> ClaimState:
        states: dict[str, ClaimState] = {}

        def resolve(key: str) -> ClaimState:
            if key in states:
                return states[key]
            node = self.nodes[key]
            result = node.state
            if result not in {ClaimState.REJECTED, ClaimState.STALE}:
                parents = tuple(resolve(parent) for parent in node.dependencies)
                if any(parent in {ClaimState.REJECTED, ClaimState.STALE} for parent in parents):
                    result = ClaimState.STALE if result is ClaimState.VERIFIED else ClaimState.HYPOTHESIS
                elif any(parent is ClaimState.HYPOTHESIS for parent in parents):
                    result = ClaimState.HYPOTHESIS
            states[key] = result
            return result

        return resolve(claim_id)

    def affected(self, claim_id: str) -> frozenset[str]:
        """Return all descendants for selective re-verification."""
        if claim_id not in self.nodes:
            raise KeyError(claim_id)
        pending = list(self._dependents[claim_id])
        found: set[str] = set()
        while pending:
            key = pending.pop()
            if key not in found:
                found.add(key)
                pending.extend(self._dependents[key])
        return frozenset(found)

    def with_verdict(self, claim_id: str, state: ClaimState, *, evidence: tuple[EvidenceBinding, ...] = ()) -> ClaimGraph:
        """Apply a trusted verifier result, never a model's self-declaration."""
        node = self.nodes[claim_id]
        if state is ClaimState.VERIFIED:
            if any(self.state(parent) is not ClaimState.VERIFIED for parent in node.dependencies):
                raise ValueError("dependencies must be verified before verifying a conclusion")
            if not evidence:
                raise ValueError("an independent verdict needs its own evidence")
            if any(binding.reference in self._evidence_versions and self._evidence_versions[binding.reference] != binding.fingerprint for binding in evidence):
                raise ValueError("evidence fingerprint is stale; obtain current evidence")
        replacement = replace(node, state=state, evidence=evidence)
        if replacement == node:
            return self
        return self._replace_and_invalidate(claim_id, replacement)

    def revise(self, claim_id: str, *, statement: str) -> ClaimGraph:
        node = self.nodes[claim_id]
        return self._replace_and_invalidate(claim_id, replace(
            node, statement=statement, revision=node.revision + 1,
            state=ClaimState.HYPOTHESIS, evidence=(),
        ))

    def invalidate_evidence(self, reference: str, current_fingerprint: str | None) -> ClaimGraph:
        """Reject old evidence bindings when a source version changes or disappears."""
        roots = {node.claim_id for node in self.nodes.values() if any(item.reference == reference and item.fingerprint != current_fingerprint for item in node.evidence)}
        affected = roots | set().union(*(self.affected(key) for key in roots))
        versions = {**self._evidence_versions, reference: current_fingerprint}
        nodes = tuple(
            replace(node, state=ClaimState.STALE) if key in roots or (key in affected and node.state is ClaimState.VERIFIED) else node
            for key, node in self.nodes.items()
        )
        return ClaimGraph(nodes, evidence_versions=versions)

    def project_report(self) -> ReportProjection:
        verified, hypotheses, withheld = [], [], []
        for node in self.nodes.values():
            effective = replace(node, state=self.state(node.claim_id))
            if effective.state is ClaimState.VERIFIED:
                verified.append(effective)
            elif effective.state is ClaimState.HYPOTHESIS:
                hypotheses.append(effective)
            else:
                withheld.append(effective)
        return ReportProjection(tuple(verified), tuple(hypotheses), tuple(withheld))

    def _replace_and_invalidate(self, claim_id: str, replacement: ClaimNode) -> ClaimGraph:
        affected = self.affected(claim_id)
        nodes = tuple(
            replacement if key == claim_id else
            replace(node, state=ClaimState.STALE) if key in affected and node.state is ClaimState.VERIFIED else node
            for key, node in self.nodes.items()
        )
        return ClaimGraph(nodes, evidence_versions=self._evidence_versions)
