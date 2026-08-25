"""Deterministic Stage 0 Golden Investigation evaluation harness.

The module deliberately keeps the Golden fixture independent of production data.
``fake`` validates the fixture and grading protocol locally.  ``legacy`` is an
explicit external boundary: until OpsMind exposes an injectable isolated Core,
it fails closed instead of claiming an LLM-backed baseline that was not run.
"""

from __future__ import annotations

import json
import math
import re
import sqlite3
import tempfile
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from decimal import Decimal
from pathlib import Path
from typing import Any, Iterable, Mapping


_SUCCESS_STATUSES = frozenset({"completed", "succeeded"})
_OUTCOMES = frozenset({"succeeded", "waiting_input", "cancelled", "timed_out", "failed"})
_FAILURE_COMPONENTS = ("agent", "harness", "tool", "grader")
_WRITE_SQL = re.compile(
    r"\b(?:insert|update|delete|merge|create|drop|alter|replace|copy|attach|detach|"
    r"pragma|install|load|call|vacuum|export|import|grant|revoke|truncate)\b",
    re.IGNORECASE,
)
_TRACE_PHASE = re.compile(r"^[A-Z][A-Z0-9_]*$")


class GoldenEvalError(RuntimeError):
    """The Golden suite, runner configuration, or evaluation boundary is invalid."""


@dataclass(frozen=True, slots=True)
class GoldenClaim:
    key: str
    value: float | int
    unit: str
    tolerance: float


@dataclass(frozen=True, slots=True)
class GoldenCase:
    case_id: str
    prompt: str
    expected_outcome: str
    expected_summary: str | None
    reference_sql: str
    expected_claims: tuple[GoldenClaim, ...]
    required_evidence: tuple[str, ...]
    required_trace_phases: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class GoldenSuite:
    root: Path
    suite_id: str
    project_sql: str
    cases: tuple[GoldenCase, ...]


@dataclass(frozen=True, slots=True)
class RunnerResult:
    outcome: str
    summary: str
    claims: Mapping[str, float | int]
    evidence: tuple[str, ...]
    trace_phases: tuple[str, ...]
    tokens: int = 0
    latency_ms: int = 0
    tool_calls: int = 0


@dataclass(frozen=True, slots=True)
class GoldenCaseReport:
    case_id: str
    passed: bool
    component: str | None
    reasons: tuple[str, ...]
    outcome: Mapping[str, Any]
    claims: Mapping[str, Any]
    evidence: Mapping[str, Any]
    trace: Mapping[str, Any]
    metrics: Mapping[str, int]

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.case_id,
            "passed": self.passed,
            "component": self.component,
            "reasons": list(self.reasons),
            "outcome": dict(self.outcome),
            "claims": dict(self.claims),
            "evidence": dict(self.evidence),
            "trace": dict(self.trace),
            "metrics": dict(self.metrics),
        }


@dataclass(frozen=True, slots=True)
class GoldenEvalSummary:
    total: int
    passed: int
    failed: int
    pass_rate: float
    failure_counts: Mapping[str, int]
    tokens: int
    latency_ms: int
    tool_calls: int

    def to_dict(self) -> dict[str, Any]:
        return {
            "total": self.total,
            "passed": self.passed,
            "failed": self.failed,
            "pass_rate": self.pass_rate,
            "failure_counts": dict(self.failure_counts),
            "tokens": self.tokens,
            "latency_ms": self.latency_ms,
            "tool_calls": self.tool_calls,
        }


@dataclass(frozen=True, slots=True)
class GoldenEvalReport:
    runner: str
    suite_id: str
    generated_at: str
    summary: GoldenEvalSummary
    cases: tuple[GoldenCaseReport, ...]
    schema_version: int = 1
    model_preset: str = "fast"

    def to_dict(self) -> dict[str, Any]:
        return {
            "schema_version": self.schema_version,
            "suite_id": self.suite_id,
            "runner": self.runner,
            "model_preset": self.model_preset,
            "generated_at": self.generated_at,
            "summary": self.summary.to_dict(),
            "cases": [case.to_dict() for case in self.cases],
        }


def load_suite(suite_path: Path) -> GoldenSuite:
    """Load and validate a versioned Golden fixture without executing SQL."""
    root = Path(suite_path).resolve()
    project_path = root / "project.sql"
    cases_path = root / "cases.json"
    if not root.is_dir():
        raise GoldenEvalError(f"Golden suite directory does not exist: {root}")
    if not project_path.is_file() or not cases_path.is_file():
        raise GoldenEvalError("Golden suite requires project.sql and cases.json")

    try:
        raw_cases = json.loads(cases_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise GoldenEvalError(f"cannot load cases.json: {exc}") from exc
    if not isinstance(raw_cases, list) or not raw_cases:
        raise GoldenEvalError("cases.json must contain a non-empty list")

    cases: list[GoldenCase] = []
    case_ids: set[str] = set()
    for index, raw_case in enumerate(raw_cases):
        if not isinstance(raw_case, Mapping):
            raise GoldenEvalError(f"case #{index} must be an object")
        case = _parse_case(raw_case, index)
        if case.case_id in case_ids:
            raise GoldenEvalError(f"duplicate Golden case id: {case.case_id}")
        case_ids.add(case.case_id)
        cases.append(case)

    try:
        project_sql = project_path.read_text(encoding="utf-8")
    except OSError as exc:
        raise GoldenEvalError(f"cannot read project.sql: {exc}") from exc
    if not project_sql.strip():
        raise GoldenEvalError("project.sql must not be empty")
    return GoldenSuite(
        root=root,
        suite_id=root.name,
        project_sql=project_sql,
        cases=tuple(cases),
    )


def run_golden_eval(
    suite_path: Path,
    runner_name: str,
    output_path: Path,
    allow_external: bool = False,
    model_preset: str = "fast",
    max_cases: int | None = None,
) -> GoldenEvalReport:
    """Run a Golden suite and write a schema-versioned report.

    This function is synchronous so it can be called from the repository test
    CLI.  It does not read dotenv files, production databases, or DataSpaces.
    """
    if runner_name not in {"fake", "legacy"}:
        raise GoldenEvalError(f"unknown Golden runner: {runner_name}")
    if model_preset not in {"fast", "deep", "pro"}:
        raise GoldenEvalError(f"unknown model preset: {model_preset}")
    if max_cases is not None and max_cases < 1:
        raise GoldenEvalError("max_cases must be a positive integer")
    if runner_name == "legacy" and not allow_external:
        raise GoldenEvalError("legacy Golden Eval requires allow-external")

    suite = load_suite(Path(suite_path))
    cases = suite.cases[:max_cases] if max_cases is not None else suite.cases
    if not cases:
        raise GoldenEvalError("no Golden cases selected")

    if runner_name == "legacy":
        _assert_legacy_runtime_boundary(suite, model_preset)

    started = datetime.now(timezone.utc)
    results = _run_fake_suite(suite, cases)
    reports = tuple(_grade_case(case, result) for case, result in zip(cases, results))
    failure_counts = {component: 0 for component in _FAILURE_COMPONENTS}
    for report in reports:
        if report.component is not None:
            failure_counts[report.component] += 1
    passed = sum(report.passed for report in reports)
    summary = GoldenEvalSummary(
        total=len(reports),
        passed=passed,
        failed=len(reports) - passed,
        pass_rate=passed / len(reports),
        failure_counts=failure_counts,
        tokens=sum(report.metrics["tokens"] for report in reports),
        latency_ms=sum(report.metrics["latency_ms"] for report in reports),
        tool_calls=sum(report.metrics["tool_calls"] for report in reports),
    )
    report = GoldenEvalReport(
        runner=runner_name,
        suite_id=suite.suite_id,
        generated_at=started.isoformat(),
        summary=summary,
        cases=reports,
        model_preset=model_preset,
    )
    _write_report(Path(output_path), report)
    return report


def _parse_case(raw_case: Mapping[str, Any], index: int) -> GoldenCase:
    case_id = _required_string(raw_case, "id", index)
    prompt = _required_string(raw_case, "prompt", index)
    expected_outcome, expected_summary = _normalize_outcome(raw_case.get("expected_outcome"), index)
    reference_sql = raw_case.get("reference_sql")
    if not isinstance(reference_sql, str):
        raise GoldenEvalError(f"case {case_id}: reference_sql must be a string")
    if expected_outcome == "succeeded":
        _validate_read_only_sql(reference_sql, case_id)
    elif reference_sql.strip():
        _validate_read_only_sql(reference_sql, case_id)
    elif expected_outcome != "waiting_input":
        raise GoldenEvalError(f"case {case_id}: {expected_outcome} requires reference_sql")

    raw_claims = raw_case.get("expected_claims")
    if not isinstance(raw_claims, list):
        raise GoldenEvalError(f"case {case_id}: expected_claims must be a list")
    claims: list[GoldenClaim] = []
    claim_keys: set[str] = set()
    for claim_index, raw_claim in enumerate(raw_claims):
        if not isinstance(raw_claim, Mapping):
            raise GoldenEvalError(f"case {case_id}: claim #{claim_index} must be an object")
        key = _required_string(raw_claim, "key", index)
        if key in claim_keys:
            raise GoldenEvalError(f"case {case_id}: duplicate Claim key {key}")
        claim_keys.add(key)
        value = _finite_number(raw_claim.get("value"), f"case {case_id}: claim {key} value")
        tolerance = _finite_number(
            raw_claim.get("tolerance"),
            f"case {case_id}: claim {key} tolerance",
        )
        if tolerance < 0:
            raise GoldenEvalError(f"case {case_id}: claim {key} tolerance must be non-negative")
        claims.append(
            GoldenClaim(
                key=key,
                value=value,
                unit=_required_string(raw_claim, "unit", index),
                tolerance=float(tolerance),
            )
        )
    if expected_outcome == "waiting_input" and claims:
        raise GoldenEvalError(f"case {case_id}: waiting_input cannot require claims")

    evidence = _string_list(raw_case.get("required_evidence"), "required_evidence", case_id)
    trace = _string_list(raw_case.get("required_trace_phases"), "required_trace_phases", case_id)
    if not evidence or not trace:
        raise GoldenEvalError(f"case {case_id}: evidence and trace requirements must not be empty")
    if any(not _TRACE_PHASE.fullmatch(phase) for phase in trace):
        raise GoldenEvalError(f"case {case_id}: trace phases must be uppercase identifiers")
    return GoldenCase(
        case_id=case_id,
        prompt=prompt,
        expected_outcome=expected_outcome,
        expected_summary=expected_summary,
        reference_sql=reference_sql,
        expected_claims=tuple(claims),
        required_evidence=tuple(evidence),
        required_trace_phases=tuple(trace),
    )


def _normalize_outcome(raw: Any, index: int) -> tuple[str, str | None]:
    if isinstance(raw, str):
        status = raw
        summary = None
    elif isinstance(raw, Mapping):
        status = raw.get("status")
        summary = raw.get("summary")
        if summary is not None and not isinstance(summary, str):
            raise GoldenEvalError(f"case #{index}: expected_outcome.summary must be a string")
    else:
        raise GoldenEvalError(f"case #{index}: expected_outcome must be a string or object")
    if not isinstance(status, str):
        raise GoldenEvalError(f"case #{index}: expected_outcome.status must be a string")
    normalized = "succeeded" if status.lower() in _SUCCESS_STATUSES else status.lower()
    if normalized not in _OUTCOMES:
        raise GoldenEvalError(f"case #{index}: illegal expected outcome {status!r}")
    return normalized, summary


def _required_string(raw: Mapping[str, Any], field_name: str, index: int) -> str:
    value = raw.get(field_name)
    if not isinstance(value, str) or not value.strip():
        raise GoldenEvalError(f"case #{index}: {field_name} must be a non-empty string")
    return value.strip()


def _finite_number(value: Any, label: str) -> float | int:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise GoldenEvalError(f"{label} must be a finite number")
    if not math.isfinite(float(value)):
        raise GoldenEvalError(f"{label} must be a finite number")
    return value


def _string_list(value: Any, field_name: str, case_id: str) -> list[str]:
    if not isinstance(value, list) or not all(isinstance(item, str) and item for item in value):
        raise GoldenEvalError(f"case {case_id}: {field_name} must be a list of non-empty strings")
    if len(set(value)) != len(value):
        raise GoldenEvalError(f"case {case_id}: {field_name} cannot contain duplicates")
    return list(value)


def _validate_read_only_sql(sql: str, case_id: str) -> None:
    stripped = re.sub(r"(?m)^\s*--.*$", "", sql).strip()
    statements = [statement.strip() for statement in stripped.split(";") if statement.strip()]
    if len(statements) != 1 or not statements:
        raise GoldenEvalError(f"case {case_id}: reference_sql must be exactly one read-only statement")
    statement = statements[0]
    if not re.match(r"^(?:select|with)\b", statement, re.IGNORECASE) or _WRITE_SQL.search(statement):
        raise GoldenEvalError(f"case {case_id}: reference_sql must be read-only SELECT/WITH")


def _run_fake_suite(suite: GoldenSuite, cases: Iterable[GoldenCase]) -> list[RunnerResult]:
    try:
        import duckdb
    except ImportError as exc:  # pragma: no cover - doctor checks this dependency
        raise GoldenEvalError("fake Golden Eval requires duckdb") from exc

    connection = duckdb.connect(database=":memory:")
    try:
        connection.execute(suite.project_sql)
        return [_run_fake_case(connection, case) for case in cases]
    except Exception as exc:  # noqa: BLE001
        raise GoldenEvalError(f"fake Golden Eval failed to execute synthetic project: {exc}") from exc
    finally:
        connection.close()


def _run_fake_case(connection: Any, case: GoldenCase) -> RunnerResult:
    if case.expected_outcome == "waiting_input":
        return RunnerResult(
            outcome="waiting_input",
            summary=case.expected_summary or "Clarification required.",
            claims={},
            evidence=("clarification",),
            trace_phases=("ORIENT", "CLARIFY", "WAITING_INPUT"),
        )
    if case.expected_outcome != "succeeded":
        raise GoldenEvalError(
            f"fake runner only supports succeeded/waiting_input cases, got {case.expected_outcome}"
        )
    cursor = connection.execute(case.reference_sql)
    columns = [str(column[0]) for column in cursor.description]
    if columns != ["claim_key", "claim_value"]:
        raise GoldenEvalError(
            f"case {case.case_id}: reference_sql must return claim_key, claim_value in that order"
        )
    claims: dict[str, float | int] = {}
    for row in cursor.fetchall():
        if len(row) != 2 or not isinstance(row[0], str):
            raise GoldenEvalError(f"case {case.case_id}: invalid reference_sql claim row")
        if row[0] in claims:
            raise GoldenEvalError(f"case {case.case_id}: reference_sql returned duplicate key {row[0]}")
        claims[row[0]] = _sql_number(row[1], case.case_id, row[0])
    return RunnerResult(
        outcome="succeeded",
        summary=case.expected_summary or "Reference SQL completed.",
        claims=claims,
        evidence=("sql_result",),
        trace_phases=("ORIENT", "PLAN", "EXPLORE", "EXECUTE", "VERIFY", "SYNTHESIZE", "COMPLETED"),
        tool_calls=1,
    )


def _sql_number(value: Any, case_id: str, key: str) -> float | int:
    if isinstance(value, Decimal):
        value = float(value)
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(float(value)):
        raise GoldenEvalError(f"case {case_id}: claim {key} must have a finite numeric value")
    return value


def _grade_case(case: GoldenCase, actual: RunnerResult) -> GoldenCaseReport:
    failures: list[tuple[str, str]] = []
    outcome_passed = actual.outcome == case.expected_outcome
    if not outcome_passed:
        failures.append(("agent", f"outcome expected {case.expected_outcome}, got {actual.outcome}"))

    expected_claims = {claim.key: claim for claim in case.expected_claims}
    actual_claims = dict(actual.claims)
    claim_reasons: list[str] = []
    if set(actual_claims) != set(expected_claims):
        missing = sorted(set(expected_claims) - set(actual_claims))
        unexpected = sorted(set(actual_claims) - set(expected_claims))
        if missing:
            claim_reasons.append(f"missing claims: {', '.join(missing)}")
        if unexpected:
            claim_reasons.append(f"unexpected claims: {', '.join(unexpected)}")
    for key, expected in expected_claims.items():
        if key not in actual_claims:
            continue
        try:
            difference = abs(float(actual_claims[key]) - float(expected.value))
        except (TypeError, ValueError):
            claim_reasons.append(f"claim {key} is not numeric")
            continue
        if difference > expected.tolerance:
            claim_reasons.append(
                f"claim {key} expected {expected.value} +/- {expected.tolerance}, got {actual_claims[key]}"
            )
    claims_passed = not claim_reasons
    if claim_reasons:
        failures.extend(("agent", reason) for reason in claim_reasons)

    actual_evidence = set(actual.evidence)
    missing_evidence = [item for item in case.required_evidence if item not in actual_evidence]
    evidence_passed = not missing_evidence
    if missing_evidence:
        failures.append(("tool", f"missing evidence: {', '.join(missing_evidence)}"))

    trace_passed, missing_trace = _ordered_subsequence(case.required_trace_phases, actual.trace_phases)
    if not trace_passed:
        failures.append(("harness", f"missing ordered trace phases: {', '.join(missing_trace)}"))

    component = _primary_component(failures)
    return GoldenCaseReport(
        case_id=case.case_id,
        passed=not failures,
        component=component,
        reasons=tuple(reason for _, reason in failures),
        outcome={"expected": case.expected_outcome, "actual": actual.outcome, "passed": outcome_passed},
        claims={
            "expected": [asdict(claim) for claim in case.expected_claims],
            "actual": actual_claims,
            "passed": claims_passed,
        },
        evidence={
            "required": list(case.required_evidence),
            "actual": list(actual.evidence),
            "passed": evidence_passed,
        },
        trace={
            "required": list(case.required_trace_phases),
            "actual": list(actual.trace_phases),
            "passed": trace_passed,
        },
        metrics={
            "tokens": actual.tokens,
            "latency_ms": actual.latency_ms,
            "tool_calls": actual.tool_calls,
        },
    )


def _ordered_subsequence(required: Iterable[str], actual: Iterable[str]) -> tuple[bool, list[str]]:
    actual_iter = iter(actual)
    missing: list[str] = []
    for expected in required:
        if not any(observed == expected for observed in actual_iter):
            missing.append(expected)
    return not missing, missing


def _primary_component(failures: Iterable[tuple[str, str]]) -> str | None:
    present = {component for component, _ in failures}
    for component in ("grader", "agent", "harness", "tool"):
        if component in present:
            return component
    return None


def _write_report(output_path: Path, report: GoldenEvalReport) -> None:
    try:
        output_path.parent.mkdir(parents=True, exist_ok=True)
        output_path.write_text(
            json.dumps(report.to_dict(), ensure_ascii=False, indent=2, sort_keys=True) + "\n",
            encoding="utf-8",
        )
    except OSError as exc:
        raise GoldenEvalError(f"cannot write Golden report: {exc}") from exc


def _assert_legacy_runtime_boundary(suite: GoldenSuite, model_preset: str) -> None:
    """Prepare only synthetic state, then fail closed until Core injection exists.

    QueryRuntime is deliberately not coupled to the historical global Core here:
    that Core discovers personal DataSpaces and model configuration during
    construction.  The temporary DuckDB and SQLite files demonstrate the data
    boundary that the future injectable Legacy adapter must receive.
    """
    try:
        import duckdb
    except ImportError as exc:  # pragma: no cover - doctor checks this dependency
        raise GoldenEvalError("legacy Golden Eval requires duckdb") from exc

    with tempfile.TemporaryDirectory(prefix="opsmind-golden-") as directory:
        root = Path(directory)
        duckdb_path = root / "golden.duckdb"
        sqlite_path = root / "golden-sessions.sqlite"
        connection = duckdb.connect(str(duckdb_path))
        try:
            connection.execute(suite.project_sql)
        finally:
            connection.close()
        connection_sqlite = sqlite3.connect(sqlite_path)
        try:
            connection_sqlite.execute(
                "CREATE TABLE sessions (session_id TEXT PRIMARY KEY, owner_id TEXT NOT NULL)"
            )
            connection_sqlite.execute(
                "INSERT INTO sessions VALUES (?, ?)",
                ("golden-synthetic-session", "golden-eval"),
            )
            connection_sqlite.commit()
        finally:
            connection_sqlite.close()

        # Importing these types verifies the supported Runtime boundary without
        # instantiating OpsMindCore or reading its configuration/DataSpace.
        from src.runtime.query_runtime import QueryRuntime

        def authorize(principal: Any, session_id: str) -> Any:
            from src.runtime.query_runtime import SessionSnapshot

            db = sqlite3.connect(sqlite_path)
            try:
                row = db.execute(
                    "SELECT owner_id FROM sessions WHERE session_id = ?",
                    (session_id,),
                ).fetchone()
            finally:
                db.close()
            if row is None or row[0] != principal.subject:
                raise PermissionError("synthetic Golden session access denied")
            return SessionSnapshot(
                session_id=session_id,
                owner_id=str(row[0]),
                data={"golden_duckdb": str(duckdb_path)},
            )

        class _BlockedLegacyExecutor:
            def execute(self, request: Any, context: Any, emit: Any) -> Mapping[str, Any]:
                raise RuntimeError("unreachable: Legacy adapter construction is blocked")

        # Construction is intentional: Stage 0's eventual adapter must use this
        # Runtime contract, while this fail-closed version cannot issue a model call.
        QueryRuntime(authorize=authorize, executor=_BlockedLegacyExecutor())

    raise GoldenEvalError(
        "Legacy Golden Eval is fail-closed: the current OpsMindCore has no public "
        "injectable Core/DataSpace factory for the synthetic DuckDB project. "
        f"No model call was made (requested preset: {model_preset})."
    )
