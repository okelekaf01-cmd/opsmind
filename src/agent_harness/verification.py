"""Deterministic-first verification contracts for Investigation Graph nodes.

This module intentionally has no Runtime, database, or model dependency.  An
Investigation Graph can construct candidates and a :class:`VerificationContext`
at its ``VERIFY`` node, run the registry, then map the report to existing
Harness claims and failures.  Model evaluation is an explicitly bounded,
optional last resort; it can never waive the independent-evidence requirement.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field, replace
from decimal import Decimal, InvalidOperation
from enum import Enum
from numbers import Real
from types import MappingProxyType
from typing import Any, Protocol, runtime_checkable

from .protocol import Claim, RunFailure, RunPhase, StatePatch
from .claim_graph import ClaimGraph, ClaimKind, ClaimNode, ClaimState, EvidenceBinding


class VerificationDecision(str, Enum):
    """The only outcomes a Verification node may communicate to its graph."""

    PASS = "pass"
    PASS_WITH_LIMITATIONS = "pass_with_limitations"
    NEEDS_MORE_EVIDENCE = "needs_more_evidence"
    REPLAN = "replan"
    WAITING_INPUT = "waiting_input"
    REJECT = "reject"


class RiskLevel(str, Enum):
    """Claim risk drives the independent-evidence policy."""

    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"
    CRITICAL = "critical"


class FindingSeverity(str, Enum):
    """Severity is preserved separately from the graph transition decision."""

    INFO = "info"
    WARNING = "warning"
    ERROR = "error"
    CRITICAL = "critical"


class AggregateOperation(str, Enum):
    COUNT = "count"
    SUM = "sum"
    MIN = "min"
    MAX = "max"
    AVG = "avg"


def _require_text(value: object, field_name: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{field_name} must be a non-empty string")
    return value


def _freeze_mapping(value: Mapping[str, Any], field_name: str) -> Mapping[str, Any]:
    if not isinstance(value, Mapping):
        raise TypeError(f"{field_name} must be a mapping")
    return MappingProxyType(dict(value))


def _require_tuple(value: object, item_type: type, field_name: str) -> tuple[Any, ...]:
    if type(value) is not tuple:
        raise TypeError(f"{field_name} must be a tuple")
    if any(not isinstance(item, item_type) for item in value):
        raise TypeError(f"{field_name} must contain only {item_type.__name__}")
    return value


@dataclass(frozen=True, slots=True)
class EvidenceRef:
    """A stable reference to evidence without embedding its potentially large payload."""

    evidence_id: str
    kind: str
    fingerprint: str
    independent: bool = False
    uri: str | None = None
    metadata: Mapping[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        _require_text(self.evidence_id, "evidence.evidence_id")
        _require_text(self.kind, "evidence.kind")
        _require_text(self.fingerprint, "evidence.fingerprint")
        if type(self.independent) is not bool:
            raise TypeError("evidence.independent must be bool")
        if self.uri is not None:
            _require_text(self.uri, "evidence.uri")
        object.__setattr__(self, "metadata", _freeze_mapping(self.metadata, "evidence.metadata"))


@dataclass(frozen=True, slots=True)
class ClaimCandidate:
    """A proposed claim and the declared metric/business definition behind it."""

    claim_id: str
    statement: str
    definition: str
    evidence: tuple[EvidenceRef, ...] = ()
    confidence: float = 0.0
    risk_level: RiskLevel = RiskLevel.MEDIUM
    key_number: bool = False

    def __post_init__(self) -> None:
        _require_text(self.claim_id, "claim.claim_id")
        _require_text(self.statement, "claim.statement")
        _require_text(self.definition, "claim.definition")
        _require_tuple(self.evidence, EvidenceRef, "claim.evidence")
        if not isinstance(self.confidence, Real) or isinstance(self.confidence, bool):
            raise TypeError("claim.confidence must be a number")
        if not 0.0 <= float(self.confidence) <= 1.0:
            raise ValueError("claim.confidence must be between 0 and 1")
        if not isinstance(self.risk_level, RiskLevel):
            raise TypeError("claim.risk_level must be RiskLevel")
        if type(self.key_number) is not bool:
            raise TypeError("claim.key_number must be bool")
        fingerprints = tuple(ref.fingerprint for ref in self.evidence)
        if len(fingerprints) != len(set(fingerprints)):
            raise ValueError("claim.evidence fingerprints must be unique")

    @property
    def requires_independent_evidence(self) -> bool:
        return self.key_number or self.risk_level in {RiskLevel.HIGH, RiskLevel.CRITICAL}


@dataclass(frozen=True, slots=True)
class VerificationLimitation:
    """A user-visible, structured limitation that must survive synthesis."""

    code: str
    message: str
    evidence_ids: tuple[str, ...] = ()
    details: Mapping[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        _require_text(self.code, "limitation.code")
        _require_text(self.message, "limitation.message")
        if type(self.evidence_ids) is not tuple or any(
            not isinstance(value, str) or not value.strip() for value in self.evidence_ids
        ):
            raise TypeError("limitation.evidence_ids must be a tuple of non-empty strings")
        object.__setattr__(self, "details", _freeze_mapping(self.details, "limitation.details"))


@dataclass(frozen=True, slots=True)
class VerificationFinding:
    """A verifier observation with an optional graph-level recommendation."""

    verifier: str
    code: str
    message: str
    severity: FindingSeverity = FindingSeverity.INFO
    decision: VerificationDecision | None = None
    claim_id: str | None = None
    evidence: tuple[EvidenceRef, ...] = ()
    limitations: tuple[VerificationLimitation, ...] = ()
    details: Mapping[str, Any] = field(default_factory=dict)
    requires_model_evaluation: bool = False

    def __post_init__(self) -> None:
        _require_text(self.verifier, "finding.verifier")
        _require_text(self.code, "finding.code")
        _require_text(self.message, "finding.message")
        if not isinstance(self.severity, FindingSeverity):
            raise TypeError("finding.severity must be FindingSeverity")
        if self.decision is not None and not isinstance(self.decision, VerificationDecision):
            raise TypeError("finding.decision must be VerificationDecision or None")
        if self.claim_id is not None:
            _require_text(self.claim_id, "finding.claim_id")
        _require_tuple(self.evidence, EvidenceRef, "finding.evidence")
        _require_tuple(self.limitations, VerificationLimitation, "finding.limitations")
        if type(self.requires_model_evaluation) is not bool:
            raise TypeError("finding.requires_model_evaluation must be bool")
        object.__setattr__(self, "details", _freeze_mapping(self.details, "finding.details"))


@dataclass(frozen=True, slots=True)
class DataQualityCheck:
    """Normalized outcome of a deterministic data-quality rule."""

    check_id: str
    passed: bool
    message: str
    severity: FindingSeverity = FindingSeverity.ERROR
    claim_ids: tuple[str, ...] = ()
    limitation: VerificationLimitation | None = None

    def __post_init__(self) -> None:
        _require_text(self.check_id, "data_quality.check_id")
        _require_text(self.message, "data_quality.message")
        if type(self.passed) is not bool:
            raise TypeError("data_quality.passed must be bool")
        if not isinstance(self.severity, FindingSeverity):
            raise TypeError("data_quality.severity must be FindingSeverity")
        if type(self.claim_ids) is not tuple or any(
            not isinstance(value, str) or not value.strip() for value in self.claim_ids
        ):
            raise TypeError("data_quality.claim_ids must be a tuple of non-empty strings")
        if self.limitation is not None and not isinstance(self.limitation, VerificationLimitation):
            raise TypeError("data_quality.limitation must be VerificationLimitation or None")


@dataclass(frozen=True, slots=True)
class AggregateCheck:
    """A deterministic aggregate assertion against a structured SQL result."""

    column: str
    operation: AggregateOperation
    expected: Real
    tolerance: float = 0.0

    def __post_init__(self) -> None:
        _require_text(self.column, "aggregate.column")
        if not isinstance(self.operation, AggregateOperation):
            raise TypeError("aggregate.operation must be AggregateOperation")
        if not isinstance(self.expected, Real) or isinstance(self.expected, bool):
            raise TypeError("aggregate.expected must be a number")
        if not isinstance(self.tolerance, Real) or isinstance(self.tolerance, bool):
            raise TypeError("aggregate.tolerance must be a number")
        if float(self.tolerance) < 0:
            raise ValueError("aggregate.tolerance must be non-negative")


@dataclass(frozen=True, slots=True)
class IndependentSQLResult:
    """The result of a separately authored SQL check supplied at the boundary."""

    matched: bool
    message: str
    evidence: EvidenceRef | None = None

    def __post_init__(self) -> None:
        if type(self.matched) is not bool:
            raise TypeError("independent_sql.matched must be bool")
        _require_text(self.message, "independent_sql.message")
        if self.evidence is not None and not isinstance(self.evidence, EvidenceRef):
            raise TypeError("independent_sql.evidence must be EvidenceRef or None")


class IndependentSQLCallback(Protocol):
    """Execute an independently authored check without exposing SQL execution details here."""

    def __call__(self, candidate: ClaimCandidate) -> IndependentSQLResult:
        ...


@dataclass(frozen=True, slots=True)
class VerificationContext:
    """Immutable inputs shared by deterministic verifiers in one VERIFY node."""

    evidence: tuple[EvidenceRef, ...] = ()
    sql_rows: tuple[Mapping[str, Any], ...] | None = None
    expected_outcome: str | None = None
    actual_outcome: str | None = None
    data_quality_checks: tuple[DataQualityCheck, ...] = ()

    def __post_init__(self) -> None:
        _require_tuple(self.evidence, EvidenceRef, "context.evidence")
        fingerprints = tuple(ref.fingerprint for ref in self.evidence)
        if len(fingerprints) != len(set(fingerprints)):
            raise ValueError("context.evidence fingerprints must be unique")
        if self.sql_rows is not None:
            if type(self.sql_rows) is not tuple or any(
                not isinstance(row, Mapping) for row in self.sql_rows
            ):
                raise TypeError("context.sql_rows must be a tuple of mappings or None")
            object.__setattr__(
                self,
                "sql_rows",
                tuple(MappingProxyType(dict(row)) for row in self.sql_rows),
            )
        if self.expected_outcome is not None:
            _require_text(self.expected_outcome, "context.expected_outcome")
        if self.actual_outcome is not None:
            _require_text(self.actual_outcome, "context.actual_outcome")
        _require_tuple(self.data_quality_checks, DataQualityCheck, "context.data_quality_checks")

    def with_evidence(self, additional: Sequence[EvidenceRef]) -> VerificationContext:
        """Return a new context only when supplied evidence has new fingerprints."""
        added = tuple(additional)
        if any(not isinstance(ref, EvidenceRef) for ref in added):
            raise TypeError("additional evidence must contain only EvidenceRef")
        known = {ref.fingerprint for ref in self.evidence}
        unique = tuple(ref for ref in added if ref.fingerprint not in known)
        return replace(self, evidence=self.evidence + unique)


@runtime_checkable
class Verifier(Protocol):
    """A deterministic verifier with no side effects beyond injected callbacks."""

    @property
    def name(self) -> str:
        ...

    def verify(
        self,
        candidate: ClaimCandidate,
        context: VerificationContext,
    ) -> tuple[VerificationFinding, ...]:
        ...


class EvidencePresenceVerifier:
    """Require at least one declared evidence reference for every candidate claim."""

    name = "evidence_presence"

    def verify(
        self,
        candidate: ClaimCandidate,
        context: VerificationContext,
    ) -> tuple[VerificationFinding, ...]:
        if candidate.evidence or context.evidence:
            return ()
        return (
            VerificationFinding(
                verifier=self.name,
                code="evidence_missing",
                message="Claim has no evidence reference",
                severity=FindingSeverity.ERROR,
                decision=VerificationDecision.NEEDS_MORE_EVIDENCE,
                claim_id=candidate.claim_id,
                limitations=(
                    VerificationLimitation(
                        code="evidence_missing",
                        message="The claim cannot be verified until evidence is recorded.",
                    ),
                ),
            ),
        )


class SQLResultVerifier:
    """Validate row shape, nullability, aggregates, and an optional independent SQL check."""

    name = "sql_result"

    def __init__(
        self,
        *,
        expected_row_count: int | None = None,
        required_columns: tuple[str, ...] = (),
        non_null_columns: tuple[str, ...] = (),
        aggregate_checks: tuple[AggregateCheck, ...] = (),
        independent_sql: IndependentSQLCallback | None = None,
    ) -> None:
        if expected_row_count is not None and (
            type(expected_row_count) is not int or expected_row_count < 0
        ):
            raise ValueError("expected_row_count must be a non-negative integer or None")
        self._expected_row_count = expected_row_count
        self._required_columns = self._validate_columns(required_columns, "required_columns")
        self._non_null_columns = self._validate_columns(non_null_columns, "non_null_columns")
        self._aggregate_checks = _require_tuple(
            aggregate_checks,
            AggregateCheck,
            "aggregate_checks",
        )
        if independent_sql is not None and not callable(independent_sql):
            raise TypeError("independent_sql must be callable or None")
        self._independent_sql = independent_sql

    def verify(
        self,
        candidate: ClaimCandidate,
        context: VerificationContext,
    ) -> tuple[VerificationFinding, ...]:
        findings: list[VerificationFinding] = []
        rows = context.sql_rows
        if rows is None:
            if self._requires_rows():
                findings.append(
                    self._finding(
                        candidate,
                        "sql_rows_missing",
                        "Structured SQL rows are required for this verification.",
                        VerificationDecision.NEEDS_MORE_EVIDENCE,
                    )
                )
        else:
            findings.extend(self._verify_rows(candidate, rows))
        if self._independent_sql is not None:
            findings.extend(self._verify_independent_sql(candidate))
        return tuple(findings)

    def _requires_rows(self) -> bool:
        return any(
            (
                self._expected_row_count is not None,
                bool(self._required_columns),
                bool(self._non_null_columns),
                bool(self._aggregate_checks),
            )
        )

    def _verify_rows(
        self,
        candidate: ClaimCandidate,
        rows: tuple[Mapping[str, Any], ...],
    ) -> list[VerificationFinding]:
        findings: list[VerificationFinding] = []
        if self._expected_row_count is not None and len(rows) != self._expected_row_count:
            findings.append(
                self._finding(
                    candidate,
                    "unexpected_row_count",
                    f"Expected {self._expected_row_count} SQL rows, received {len(rows)}.",
                    VerificationDecision.REPLAN,
                )
            )
        available_columns = set().union(*(row.keys() for row in rows)) if rows else set()
        for column in self._required_columns:
            if column not in available_columns:
                findings.append(
                    self._finding(
                        candidate,
                        "required_column_missing",
                        f"Required SQL column {column!r} is missing.",
                        VerificationDecision.NEEDS_MORE_EVIDENCE,
                        details={"column": column},
                    )
                )
        for column in self._non_null_columns:
            null_count = sum(row.get(column) is None for row in rows)
            if null_count:
                findings.append(
                    self._finding(
                        candidate,
                        "unexpected_null",
                        f"SQL column {column!r} contains {null_count} null value(s).",
                        VerificationDecision.REPLAN,
                        details={"column": column, "null_count": null_count},
                    )
                )
        for check in self._aggregate_checks:
            findings.extend(self._verify_aggregate(candidate, rows, check))
        return findings

    def _verify_aggregate(
        self,
        candidate: ClaimCandidate,
        rows: tuple[Mapping[str, Any], ...],
        check: AggregateCheck,
    ) -> tuple[VerificationFinding, ...]:
        try:
            actual = self._aggregate(rows, check)
        except (KeyError, TypeError, ValueError) as error:
            return (
                self._finding(
                    candidate,
                    "aggregate_unavailable",
                    f"Cannot compute {check.operation.value} for {check.column!r}: {error}",
                    VerificationDecision.NEEDS_MORE_EVIDENCE,
                    details={"column": check.column, "operation": check.operation.value},
                ),
            )
        if abs(float(actual) - float(check.expected)) <= float(check.tolerance):
            return ()
        return (
            self._finding(
                candidate,
                "aggregate_mismatch",
                (
                    f"{check.operation.value}({check.column}) expected {check.expected!r}, "
                    f"received {actual!r}."
                ),
                VerificationDecision.REPLAN,
                details={
                    "column": check.column,
                    "operation": check.operation.value,
                    "expected": check.expected,
                    "actual": actual,
                    "tolerance": check.tolerance,
                },
            ),
        )

    @staticmethod
    def _aggregate(rows: tuple[Mapping[str, Any], ...], check: AggregateCheck) -> Real:
        if check.operation is AggregateOperation.COUNT:
            return len(rows)
        values: list[float] = []
        for row in rows:
            if check.column not in row:
                raise KeyError("column is missing")
            value = row[check.column]
            if not isinstance(value, Real) or isinstance(value, bool):
                raise TypeError("aggregate values must be numbers")
            values.append(float(value))
        if not values:
            raise ValueError("aggregate requires at least one row")
        if check.operation is AggregateOperation.SUM:
            return sum(values)
        if check.operation is AggregateOperation.MIN:
            return min(values)
        if check.operation is AggregateOperation.MAX:
            return max(values)
        if check.operation is AggregateOperation.AVG:
            return sum(values) / len(values)
        raise ValueError(f"unsupported aggregate operation: {check.operation.value}")

    def _verify_independent_sql(
        self,
        candidate: ClaimCandidate,
    ) -> tuple[VerificationFinding, ...]:
        assert self._independent_sql is not None
        try:
            result = self._independent_sql(candidate)
        except Exception as error:  # Boundary code must translate injected callback failures.
            return (
                self._finding(
                    candidate,
                    "independent_sql_failed",
                    f"Independent SQL check failed: {type(error).__name__}: {error}",
                    VerificationDecision.NEEDS_MORE_EVIDENCE,
                ),
            )
        if not isinstance(result, IndependentSQLResult):
            raise TypeError("independent_sql must return IndependentSQLResult")
        evidence = () if result.evidence is None else (result.evidence,)
        if result.matched:
            if result.evidence is None or not result.evidence.independent:
                return (
                    self._finding(
                        candidate,
                        "independent_sql_evidence_invalid",
                        "A matched independent SQL check must return independent evidence.",
                        VerificationDecision.NEEDS_MORE_EVIDENCE,
                        evidence=evidence,
                    ),
                )
            return (
                VerificationFinding(
                    verifier=self.name,
                    code="independent_sql_matched",
                    message=result.message,
                    claim_id=candidate.claim_id,
                    evidence=evidence,
                ),
            )
        return (
            self._finding(
                candidate,
                "independent_sql_mismatch",
                result.message,
                VerificationDecision.REPLAN,
                evidence=evidence,
            ),
        )

    def _finding(
        self,
        candidate: ClaimCandidate,
        code: str,
        message: str,
        decision: VerificationDecision,
        *,
        details: Mapping[str, Any] | None = None,
        evidence: tuple[EvidenceRef, ...] = (),
    ) -> VerificationFinding:
        return VerificationFinding(
            verifier=self.name,
            code=code,
            message=message,
            severity=FindingSeverity.ERROR,
            decision=decision,
            claim_id=candidate.claim_id,
            evidence=evidence,
            limitations=(
                VerificationLimitation(
                    code=code,
                    message=message,
                    evidence_ids=tuple(ref.evidence_id for ref in evidence),
                    details={} if details is None else details,
                ),
            ),
            details={} if details is None else details,
        )

    @staticmethod
    def _validate_columns(values: tuple[str, ...], field_name: str) -> tuple[str, ...]:
        if type(values) is not tuple or any(not isinstance(value, str) or not value.strip() for value in values):
            raise TypeError(f"{field_name} must be a tuple of non-empty strings")
        if len(values) != len(set(values)):
            raise ValueError(f"{field_name} must not contain duplicates")
        return values


class DataQualityVerifier:
    """Turn upstream quality-rule results into graph decisions and limitations."""

    name = "data_quality"

    def verify(
        self,
        candidate: ClaimCandidate,
        context: VerificationContext,
    ) -> tuple[VerificationFinding, ...]:
        findings: list[VerificationFinding] = []
        for check in context.data_quality_checks:
            if check.claim_ids and candidate.claim_id not in check.claim_ids:
                continue
            if check.passed:
                continue
            decision = (
                VerificationDecision.REPLAN
                if check.severity in {FindingSeverity.ERROR, FindingSeverity.CRITICAL}
                else VerificationDecision.PASS_WITH_LIMITATIONS
            )
            limitation = check.limitation or VerificationLimitation(
                code=f"data_quality_{check.check_id}",
                message=check.message,
            )
            findings.append(
                VerificationFinding(
                    verifier=self.name,
                    code=f"data_quality_{check.check_id}",
                    message=check.message,
                    severity=check.severity,
                    decision=decision,
                    claim_id=candidate.claim_id,
                    limitations=(limitation,),
                )
            )
        return tuple(findings)


class OutcomeVerifier:
    """Ensure a graph-level outcome still matches an explicitly declared expectation."""

    name = "outcome"

    def verify(
        self,
        candidate: ClaimCandidate,
        context: VerificationContext,
    ) -> tuple[VerificationFinding, ...]:
        if context.expected_outcome is None or context.actual_outcome is None:
            return ()
        if context.expected_outcome == context.actual_outcome:
            return ()
        return (
            VerificationFinding(
                verifier=self.name,
                code="outcome_mismatch",
                message=(
                    f"Expected outcome {context.expected_outcome!r}, "
                    f"received {context.actual_outcome!r}."
                ),
                severity=FindingSeverity.CRITICAL,
                decision=VerificationDecision.REJECT,
                claim_id=candidate.claim_id,
            ),
        )


@dataclass(frozen=True, slots=True)
class HarnessVerificationUpdate:
    """The narrow bridge from verification output to the existing Harness protocol."""

    decision: VerificationDecision
    patch: StatePatch
    target_phase: RunPhase | None
    requires_interaction: bool = False


@dataclass(frozen=True, slots=True)
class VerificationReport:
    """Immutable report consumed by the Investigation Graph and synthesis layer."""

    decision: VerificationDecision
    findings: tuple[VerificationFinding, ...]
    limitations: tuple[VerificationLimitation, ...]
    verified_claim_ids: tuple[str, ...]
    rejected_claim_ids: tuple[str, ...]
    evidence_fingerprints: tuple[str, ...]
    independent_evidence_missing: bool = False
    model_evaluation_required: bool = False

    def __post_init__(self) -> None:
        if not isinstance(self.decision, VerificationDecision):
            raise TypeError("report.decision must be VerificationDecision")
        _require_tuple(self.findings, VerificationFinding, "report.findings")
        _require_tuple(self.limitations, VerificationLimitation, "report.limitations")
        for values, field_name in (
            (self.verified_claim_ids, "report.verified_claim_ids"),
            (self.rejected_claim_ids, "report.rejected_claim_ids"),
            (self.evidence_fingerprints, "report.evidence_fingerprints"),
        ):
            if type(values) is not tuple or any(not isinstance(value, str) or not value.strip() for value in values):
                raise TypeError(f"{field_name} must be a tuple of non-empty strings")
            if len(values) != len(set(values)):
                raise ValueError(f"{field_name} must not contain duplicates")
        if type(self.independent_evidence_missing) is not bool:
            raise TypeError("report.independent_evidence_missing must be bool")
        if type(self.model_evaluation_required) is not bool:
            raise TypeError("report.model_evaluation_required must be bool")

    def to_harness_update(
        self,
        candidates: Sequence[ClaimCandidate],
    ) -> HarnessVerificationUpdate:
        """Map verified candidates and blocking findings to existing Claim/Failure values."""
        by_id = {candidate.claim_id: candidate for candidate in candidates}
        if len(by_id) != len(tuple(candidates)):
            raise ValueError("candidates must have unique claim_id values")
        verified = ()
        if self.decision in {
            VerificationDecision.PASS,
            VerificationDecision.PASS_WITH_LIMITATIONS,
        }:
            # Existing inputs contain result-backed leaf claims. Keep the
            # wire protocol unchanged while routing their publication through
            # the same internal contract used for dependent conclusions.
            graph = ClaimGraph(tuple(
                ClaimNode(
                    claim_id=claim_id,
                    statement=by_id[claim_id].statement,
                    kind=ClaimKind.FACT,
                    evidence=tuple(EvidenceBinding(ref.evidence_id, ref.fingerprint) for ref in by_id[claim_id].evidence),
                    state=ClaimState.VERIFIED,
                )
                for claim_id in self.verified_claim_ids
                if claim_id in by_id
            ))
            verified = tuple(Claim(node.claim_id, node.statement) for node in graph.project_report().verified)
        failures = tuple(
            RunFailure(
                code=f"verification.{finding.code}",
                message=finding.message,
            )
            for finding in self.findings
            if finding.decision
            in {
                VerificationDecision.NEEDS_MORE_EVIDENCE,
                VerificationDecision.REPLAN,
                VerificationDecision.REJECT,
                VerificationDecision.WAITING_INPUT,
            }
        )
        targets = {
            VerificationDecision.PASS: RunPhase.SYNTHESIZE,
            VerificationDecision.PASS_WITH_LIMITATIONS: RunPhase.SYNTHESIZE,
            VerificationDecision.NEEDS_MORE_EVIDENCE: RunPhase.PLAN,
            VerificationDecision.REPLAN: RunPhase.PLAN,
            VerificationDecision.REJECT: RunPhase.FAILED,
        }
        return HarnessVerificationUpdate(
            decision=self.decision,
            patch=StatePatch(append_claims=verified, append_failures=failures),
            target_phase=targets.get(self.decision),
            requires_interaction=self.decision is VerificationDecision.WAITING_INPUT,
        )

    def with_additional_finding(
        self,
        finding: VerificationFinding,
        *,
        decision: VerificationDecision | None = None,
    ) -> VerificationReport:
        """Return a conservative report augmented by a loop-control observation."""
        if not isinstance(finding, VerificationFinding):
            raise TypeError("finding must be VerificationFinding")
        return replace(
            self,
            decision=self.decision if decision is None else decision,
            findings=self.findings + (finding,),
            limitations=self.limitations + finding.limitations,
        )


class VerifierRegistry:
    """Ordered registry that combines deterministic verifier findings conservatively."""

    def __init__(self, verifiers: Sequence[Verifier] = ()) -> None:
        self._verifiers: dict[str, Verifier] = {}
        for verifier in verifiers:
            self.register(verifier)

    def register(self, verifier: Verifier) -> None:
        if not isinstance(verifier, Verifier):
            raise TypeError("verifier must satisfy Verifier")
        name = verifier.name
        _require_text(name, "verifier.name")
        if name in self._verifiers:
            raise ValueError(f"verifier already registered: {name}")
        self._verifiers[name] = verifier

    @property
    def names(self) -> tuple[str, ...]:
        return tuple(self._verifiers)

    def verify(
        self,
        candidates: Sequence[ClaimCandidate],
        context: VerificationContext,
    ) -> VerificationReport:
        candidate_items = tuple(candidates)
        if any(not isinstance(candidate, ClaimCandidate) for candidate in candidate_items):
            raise TypeError("candidates must contain only ClaimCandidate")
        if not isinstance(context, VerificationContext):
            raise TypeError("context must be VerificationContext")
        claim_ids = tuple(candidate.claim_id for candidate in candidate_items)
        if len(claim_ids) != len(set(claim_ids)):
            raise ValueError("candidate claim_id values must be unique")
        findings: list[VerificationFinding] = []
        for candidate in candidate_items:
            for verifier in self._verifiers.values():
                verdicts = verifier.verify(candidate, context)
                if type(verdicts) is not tuple or any(
                    not isinstance(finding, VerificationFinding) for finding in verdicts
                ):
                    raise TypeError(f"verifier {verifier.name!r} must return a tuple of VerificationFinding")
                findings.extend(verdicts)
        return self._report(candidate_items, context, tuple(findings))

    @staticmethod
    def _report(
        candidates: tuple[ClaimCandidate, ...],
        context: VerificationContext,
        findings: tuple[VerificationFinding, ...],
    ) -> VerificationReport:
        if not candidates:
            no_claims = VerificationFinding(
                verifier="verification_registry",
                code="no_claim_candidates",
                message="Verification requires at least one claim candidate.",
                severity=FindingSeverity.ERROR,
                decision=VerificationDecision.NEEDS_MORE_EVIDENCE,
            )
            findings = findings + (no_claims,)

        evidence_by_claim: dict[str, tuple[EvidenceRef, ...]] = {}
        for candidate in candidates:
            from_findings = tuple(
                ref
                for finding in findings
                if finding.claim_id in {None, candidate.claim_id}
                for ref in finding.evidence
            )
            evidence_by_claim[candidate.claim_id] = candidate.evidence + context.evidence + from_findings

        policy_findings: list[VerificationFinding] = []
        for candidate in candidates:
            if not candidate.requires_independent_evidence:
                continue
            if any(ref.independent for ref in evidence_by_claim[candidate.claim_id]):
                continue
            policy_findings.append(
                VerificationFinding(
                    verifier="verification_registry",
                    code="independent_evidence_required",
                    message=(
                        "Key-number or high-risk claim requires at least one independent "
                        "evidence reference."
                    ),
                    severity=FindingSeverity.CRITICAL,
                    decision=VerificationDecision.NEEDS_MORE_EVIDENCE,
                    claim_id=candidate.claim_id,
                    limitations=(
                        VerificationLimitation(
                            code="independent_evidence_required",
                            message="The claim cannot enter verified output without independent evidence.",
                        ),
                    ),
                )
            )
        findings = findings + tuple(policy_findings)
        independent_missing = bool(policy_findings)

        decisions = tuple(finding.decision for finding in findings if finding.decision is not None)
        model_required = any(finding.requires_model_evaluation for finding in findings)
        decision = VerifierRegistry._select_decision(decisions, model_required)
        limitations = tuple(
            limitation for finding in findings for limitation in finding.limitations
        )
        if decision is VerificationDecision.PASS and limitations:
            decision = VerificationDecision.PASS_WITH_LIMITATIONS

        rejected = {
            finding.claim_id
            for finding in findings
            if finding.claim_id is not None
            and finding.decision in {VerificationDecision.REJECT, VerificationDecision.REPLAN}
        }
        unresolved = {
            finding.claim_id
            for finding in findings
            if finding.claim_id is not None
            and finding.decision
            in {
                VerificationDecision.NEEDS_MORE_EVIDENCE,
                VerificationDecision.WAITING_INPUT,
                VerificationDecision.REJECT,
                VerificationDecision.REPLAN,
            }
        }
        verified = tuple(
            candidate.claim_id
            for candidate in candidates
            if candidate.claim_id not in unresolved
            and not any(
                finding.claim_id == candidate.claim_id
                and finding.severity in {FindingSeverity.ERROR, FindingSeverity.CRITICAL}
                for finding in findings
            )
        )
        fingerprints = tuple(
            dict.fromkeys(
                ref.fingerprint
                for refs in evidence_by_claim.values()
                for ref in refs
            )
        )
        return VerificationReport(
            decision=decision,
            findings=findings,
            limitations=limitations,
            verified_claim_ids=verified,
            rejected_claim_ids=tuple(sorted(rejected)),
            evidence_fingerprints=fingerprints,
            independent_evidence_missing=independent_missing,
            model_evaluation_required=model_required,
        )

    @staticmethod
    def _select_decision(
        decisions: tuple[VerificationDecision, ...],
        model_required: bool,
    ) -> VerificationDecision:
        precedence = (
            VerificationDecision.REJECT,
            VerificationDecision.WAITING_INPUT,
            VerificationDecision.REPLAN,
            VerificationDecision.NEEDS_MORE_EVIDENCE,
            VerificationDecision.PASS_WITH_LIMITATIONS,
        )
        for candidate in precedence:
            if candidate in decisions:
                return candidate
        if model_required:
            return VerificationDecision.NEEDS_MORE_EVIDENCE
        return VerificationDecision.PASS


@dataclass(frozen=True, slots=True)
class ModelEvaluation:
    """Bounded model output. It is a supplement, never an evidence substitute."""

    decision: VerificationDecision
    message: str
    findings: tuple[VerificationFinding, ...] = ()
    limitations: tuple[VerificationLimitation, ...] = ()
    tokens_used: int = 0
    cost: Decimal = Decimal("0")

    def __post_init__(self) -> None:
        if not isinstance(self.decision, VerificationDecision):
            raise TypeError("model_evaluation.decision must be VerificationDecision")
        _require_text(self.message, "model_evaluation.message")
        _require_tuple(self.findings, VerificationFinding, "model_evaluation.findings")
        _require_tuple(self.limitations, VerificationLimitation, "model_evaluation.limitations")
        if type(self.tokens_used) is not int or self.tokens_used < 0:
            raise ValueError("model_evaluation.tokens_used must be a non-negative integer")
        if not isinstance(self.cost, Decimal) or self.cost < 0:
            raise ValueError("model_evaluation.cost must be a non-negative Decimal")


@runtime_checkable
class ModelEvaluator(Protocol):
    """Optional boundary for a narrowly scoped, criteria-driven evaluator model."""

    def evaluate(
        self,
        candidates: tuple[ClaimCandidate, ...],
        context: VerificationContext,
        report: VerificationReport,
        criteria: tuple[str, ...],
    ) -> ModelEvaluation:
        ...


@runtime_checkable
class EvidenceSupplier(Protocol):
    """Request fresh evidence after a deterministic NEEDS_MORE_EVIDENCE result."""

    def collect(
        self,
        report: VerificationReport,
        round_number: int,
    ) -> tuple[EvidenceRef, ...]:
        ...


class BoundedVerificationLoop:
    """A bounded evidence loop that cannot become an unproductive self-critique loop."""

    def __init__(
        self,
        *,
        max_rounds: int = 3,
        max_tokens: int = 4_000,
        max_cost: Decimal = Decimal("1.00"),
    ) -> None:
        if type(max_rounds) is not int or max_rounds <= 0:
            raise ValueError("max_rounds must be a positive integer")
        if type(max_tokens) is not int or max_tokens < 0:
            raise ValueError("max_tokens must be a non-negative integer")
        if not isinstance(max_cost, Decimal) or max_cost < 0:
            raise ValueError("max_cost must be a non-negative Decimal")
        self._max_rounds = max_rounds
        self._max_tokens = max_tokens
        self._max_cost = max_cost

    def run(
        self,
        *,
        registry: VerifierRegistry,
        candidates: Sequence[ClaimCandidate],
        context: VerificationContext,
        evidence_supplier: EvidenceSupplier | None = None,
        model_evaluator: ModelEvaluator | None = None,
        criteria: tuple[str, ...] = (),
    ) -> VerificationReport:
        """Verify until a terminal decision, a bounded budget, or no new evidence remains."""
        if not isinstance(registry, VerifierRegistry):
            raise TypeError("registry must be VerifierRegistry")
        if not isinstance(context, VerificationContext):
            raise TypeError("context must be VerificationContext")
        candidate_items = tuple(candidates)
        if type(criteria) is not tuple or any(
            not isinstance(value, str) or not value.strip() for value in criteria
        ):
            raise TypeError("criteria must be a tuple of non-empty strings")
        if evidence_supplier is not None and not isinstance(evidence_supplier, EvidenceSupplier):
            raise TypeError("evidence_supplier must satisfy EvidenceSupplier")
        if model_evaluator is not None and not isinstance(model_evaluator, ModelEvaluator):
            raise TypeError("model_evaluator must satisfy ModelEvaluator")

        current_context = context
        known_fingerprints = {ref.fingerprint for ref in context.evidence}
        tokens_used = 0
        cost_used = Decimal("0")
        for round_number in range(1, self._max_rounds + 1):
            report = registry.verify(candidate_items, current_context)
            if report.decision is not VerificationDecision.NEEDS_MORE_EVIDENCE:
                return report
            if self._may_evaluate_with_model(report, candidate_items, criteria, model_evaluator):
                assert model_evaluator is not None
                evaluation = model_evaluator.evaluate(
                    candidate_items,
                    current_context,
                    report,
                    criteria,
                )
                if not isinstance(evaluation, ModelEvaluation):
                    raise TypeError("model_evaluator must return ModelEvaluation")
                if (
                    tokens_used + evaluation.tokens_used > self._max_tokens
                    or cost_used + evaluation.cost > self._max_cost
                ):
                    return self._budget_report(report)
                return self._apply_model_evaluation(report, evaluation)
            if evidence_supplier is None:
                return report
            supplied = evidence_supplier.collect(report, round_number)
            if type(supplied) is not tuple or any(not isinstance(ref, EvidenceRef) for ref in supplied):
                raise TypeError("evidence_supplier must return a tuple of EvidenceRef")
            fresh = tuple(ref for ref in supplied if ref.fingerprint not in known_fingerprints)
            if not fresh:
                return report.with_additional_finding(
                    VerificationFinding(
                        verifier="bounded_verification_loop",
                        code="no_new_evidence",
                        message="Evidence collection produced no new evidence fingerprint.",
                        severity=FindingSeverity.WARNING,
                        decision=VerificationDecision.NEEDS_MORE_EVIDENCE,
                        limitations=(
                            VerificationLimitation(
                                code="no_new_evidence",
                                message="Verification stopped because repeating evidence cannot increase confidence.",
                            ),
                        ),
                    )
                )
            known_fingerprints.update(ref.fingerprint for ref in fresh)
            current_context = current_context.with_evidence(fresh)
        return self._budget_report(registry.verify(candidate_items, current_context))

    @staticmethod
    def _may_evaluate_with_model(
        report: VerificationReport,
        candidates: tuple[ClaimCandidate, ...],
        criteria: tuple[str, ...],
        model_evaluator: ModelEvaluator | None,
    ) -> bool:
        # Models are allowed only for explicitly requested criteria on high-risk work,
        # and never when the deterministic gate found missing independent evidence.
        return (
            model_evaluator is not None
            and bool(criteria)
            and report.model_evaluation_required
            and not report.independent_evidence_missing
            and any(candidate.risk_level in {RiskLevel.HIGH, RiskLevel.CRITICAL} for candidate in candidates)
        )

    @staticmethod
    def _apply_model_evaluation(
        report: VerificationReport,
        evaluation: ModelEvaluation,
    ) -> VerificationReport:
        if report.independent_evidence_missing and evaluation.decision in {
            VerificationDecision.PASS,
            VerificationDecision.PASS_WITH_LIMITATIONS,
        }:
            raise ValueError("model evaluation cannot waive independent evidence")
        model_finding = VerificationFinding(
            verifier="model_evaluator",
            code="model_evaluation",
            message=evaluation.message,
            severity=FindingSeverity.INFO,
            decision=evaluation.decision,
            limitations=evaluation.limitations,
        )
        return replace(
            report,
            decision=evaluation.decision,
            findings=report.findings + (model_finding,) + evaluation.findings,
            limitations=report.limitations + evaluation.limitations,
            model_evaluation_required=False,
        )

    def _budget_report(self, report: VerificationReport) -> VerificationReport:
        return report.with_additional_finding(
            VerificationFinding(
                verifier="bounded_verification_loop",
                code="verification_budget_exhausted",
                message=(
                    "Verification stopped after reaching the configured round, token, or cost budget."
                ),
                severity=FindingSeverity.WARNING,
                decision=VerificationDecision.NEEDS_MORE_EVIDENCE,
                limitations=(
                    VerificationLimitation(
                        code="verification_budget_exhausted",
                        message="Additional evidence may change this result, but the verification budget is exhausted.",
                    ),
                ),
                details={
                    "max_rounds": self._max_rounds,
                    "max_tokens": self._max_tokens,
                    "max_cost": str(self._max_cost),
                },
            )
        )


__all__ = [
    "AggregateCheck",
    "AggregateOperation",
    "BoundedVerificationLoop",
    "ClaimCandidate",
    "DataQualityCheck",
    "DataQualityVerifier",
    "EvidencePresenceVerifier",
    "EvidenceRef",
    "EvidenceSupplier",
    "FindingSeverity",
    "HarnessVerificationUpdate",
    "IndependentSQLCallback",
    "IndependentSQLResult",
    "ModelEvaluation",
    "ModelEvaluator",
    "OutcomeVerifier",
    "RiskLevel",
    "SQLResultVerifier",
    "VerificationContext",
    "VerificationDecision",
    "VerificationFinding",
    "VerificationLimitation",
    "VerificationReport",
    "Verifier",
    "VerifierRegistry",
]
