from __future__ import annotations

import json
from pathlib import Path

import pytest

from scripts.testing.golden_eval import GoldenEvalError, load_suite, run_golden_eval


COMMITTED_SUITE = (
    Path(__file__).resolve().parents[1] / "evals" / "golden_investigation"
)


def _write_suite(
    root: Path,
    *,
    expected_value: float = 80.0,
    required_evidence: list[str] | None = None,
    required_trace_phases: list[str] | None = None,
    reference_sql: str | None = None,
) -> Path:
    root.mkdir()
    (root / "project.sql").write_text(
        "CREATE TABLE orders(gross_amount DOUBLE);\n"
        "INSERT INTO orders VALUES (100.0), (-20.0);\n",
        encoding="utf-8",
    )
    cases = [
        {
            "id": "net-revenue",
            "prompt": "What is net revenue?",
            "expected_outcome": "succeeded",
            "reference_sql": reference_sql
            or (
                "SELECT 'net_revenue' AS claim_key, "
                "SUM(gross_amount) AS claim_value FROM orders"
            ),
            "expected_claims": [
                {
                    "key": "net_revenue",
                    "value": expected_value,
                    "unit": "CNY",
                    "tolerance": 0.001,
                }
            ],
            "required_evidence": required_evidence or ["sql_result"],
            "required_trace_phases": required_trace_phases
            or ["ORIENT", "EXECUTE", "VERIFY", "COMPLETED"],
        }
    ]
    (root / "cases.json").write_text(
        json.dumps(cases, ensure_ascii=True, indent=2),
        encoding="utf-8",
    )
    return root


def test_committed_fake_suite_runs_all_ten_cases_and_writes_versioned_report(
    tmp_path: Path,
) -> None:
    output = tmp_path / "golden.json"

    report = run_golden_eval(
        suite_path=COMMITTED_SUITE,
        runner_name="fake",
        output_path=output,
    )

    assert report.summary.total == 10
    assert report.summary.passed == 10
    assert report.summary.failed == 0
    payload = json.loads(output.read_text(encoding="utf-8"))
    assert payload["schema_version"] == 1
    assert payload["runner"] == "fake"
    assert payload["summary"]["failure_counts"] == {
        "agent": 0,
        "grader": 0,
        "harness": 0,
        "tool": 0,
    }


def test_claim_mismatch_is_attributed_to_agent(tmp_path: Path) -> None:
    suite = _write_suite(tmp_path / "suite", expected_value=81.0)

    report = run_golden_eval(
        suite_path=suite,
        runner_name="fake",
        output_path=tmp_path / "report.json",
    )

    assert report.summary.failed == 1
    assert report.summary.failure_counts["agent"] == 1


def test_missing_ordered_trace_phase_is_attributed_to_harness(tmp_path: Path) -> None:
    suite = _write_suite(
        tmp_path / "suite",
        required_trace_phases=["ORIENT", "REPLAN", "COMPLETED"],
    )

    report = run_golden_eval(
        suite_path=suite,
        runner_name="fake",
        output_path=tmp_path / "report.json",
    )

    assert report.summary.failure_counts["harness"] == 1


def test_missing_evidence_is_attributed_to_tool(tmp_path: Path) -> None:
    suite = _write_suite(
        tmp_path / "suite",
        required_evidence=["sql_result", "artifact"],
    )

    report = run_golden_eval(
        suite_path=suite,
        runner_name="fake",
        output_path=tmp_path / "report.json",
    )

    assert report.summary.failure_counts["tool"] == 1


def test_mutating_reference_sql_is_rejected_as_invalid_golden_spec(tmp_path: Path) -> None:
    suite = _write_suite(
        tmp_path / "suite",
        reference_sql="DELETE FROM orders",
    )

    with pytest.raises(GoldenEvalError, match="read-only"):
        load_suite(suite)


def test_legacy_runner_requires_external_opt_in(tmp_path: Path) -> None:
    suite = _write_suite(tmp_path / "suite")

    with pytest.raises(GoldenEvalError, match="allow-external"):
        run_golden_eval(
            suite_path=suite,
            runner_name="legacy",
            output_path=tmp_path / "report.json",
        )
