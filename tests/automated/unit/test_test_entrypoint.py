from __future__ import annotations

from pathlib import Path

from scripts.test import (
    GOLDEN_SUITE,
    PYTEST_CACHE,
    PYTEST_TEMP,
    SCENARIOS,
    build_parser,
    is_loopback_url,
    main,
    run_pytest_profile,
    validate_scenarios,
)


def test_all_committed_scenarios_are_valid() -> None:
    assert validate_scenarios(SCENARIOS) >= 2


def test_remote_targets_require_explicit_opt_in() -> None:
    assert is_loopback_url("http://127.0.0.1:8000") is True
    assert is_loopback_url("http://localhost:8000") is True
    assert is_loopback_url("https://example.com") is False


def test_reports_directory_is_outside_source_tree() -> None:
    from scripts.test import REPORTS, ROOT

    assert REPORTS == Path(ROOT) / ".test-results"


def test_pytest_profile_uses_repository_local_temp_and_cache(monkeypatch) -> None:
    captured: dict[str, object] = {}

    def fake_call(command, *, cwd, env):
        captured.update(command=command, cwd=cwd, env=env)
        return 0

    monkeypatch.setattr("scripts.test.subprocess.call", fake_call)

    assert run_pytest_profile("fast", []) == 0
    env = captured["env"]
    command = captured["command"]
    assert isinstance(env, dict)
    assert isinstance(command, list)
    assert env["TEMP"] == env["TMP"] == env["TMPDIR"] == str(PYTEST_TEMP)
    assert f"cache_dir={PYTEST_CACHE}" in command


def test_golden_eval_defaults_to_committed_fake_suite() -> None:
    args = build_parser().parse_args(["golden"])

    assert args.runner == "fake"
    assert args.suite == GOLDEN_SUITE
    assert args.output.parent.name == ".test-results"


def test_legacy_golden_eval_requires_explicit_external_opt_in(capsys) -> None:
    assert main(["golden", "--runner", "legacy"]) == 2

    assert "requires --allow-external" in capsys.readouterr().err


def test_golden_eval_rejects_non_positive_case_limit(capsys) -> None:
    assert main(["golden", "--max-cases", "0"]) == 2

    assert "positive integer" in capsys.readouterr().err
