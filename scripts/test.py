from __future__ import annotations

import argparse
import importlib.util
import ipaddress
import os
import subprocess
import sys
import time
import xml.etree.ElementTree as ET
from pathlib import Path
from urllib.parse import urlparse

import httpx

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts.testing.live_server import local_api_server
from scripts.testing.scenario import (
    ScenarioError,
    StepResult,
    load_scenario,
)
from scripts.testing.scenario import ScenarioRunner as HttpScenarioRunner

REPORTS = ROOT / ".test-results"
PYTEST_TEMP = REPORTS / "tmp"
PYTEST_CACHE = REPORTS / "pytest-cache"
SCENARIOS = ROOT / "tests" / "automated" / "scenarios"
GOLDEN_SUITE = ROOT / "tests" / "automated" / "evals" / "golden_investigation"

PYTEST_PROFILES = {
    "smoke": "smoke",
    "unit": "unit",
    "contract": "contract",
    "integration": "integration",
    "api": "api",
    "e2e": "e2e and not external",
    "fast": "not e2e and not external and not benchmark and not slow",
    "all": "not external and not benchmark",
    "benchmark": "benchmark",
    "external": "external",
}

DOCTOR_MODULES = {
    "fast": ("pytest", "httpx", "pytest_cov", "pytest_asyncio", "pytest_timeout"),
    "api": (
        "pytest",
        "httpx",
        "pytest_cov",
        "pytest_timeout",
        "fastapi",
        "chromadb",
        "duckdb",
        "pandas",
    ),
    "live": (
        "pytest",
        "httpx",
        "pytest_cov",
        "pytest_timeout",
        "fastapi",
        "uvicorn",
        "chromadb",
        "duckdb",
        "pandas",
    ),
}


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="OpsMind reusable test entrypoint",
    )
    subparsers = parser.add_subparsers(dest="command", required=True)

    doctor = subparsers.add_parser("doctor", help="check test prerequisites without running tests")
    doctor.add_argument("--profile", choices=sorted(DOCTOR_MODULES), default="fast")

    for profile in PYTEST_PROFILES:
        command = subparsers.add_parser(profile, help=f"run the {profile} pytest profile")
        if profile == "external":
            command.add_argument("--allow-external", action="store_true")
        command.add_argument("pytest_args", nargs=argparse.REMAINDER)

    coverage = subparsers.add_parser("coverage", help="run fast tests with branch coverage")
    coverage.add_argument("pytest_args", nargs=argparse.REMAINDER)

    golden = subparsers.add_parser("golden", help="run the versioned Golden Investigation eval")
    golden.add_argument("--suite", type=Path, default=GOLDEN_SUITE)
    golden.add_argument("--runner", choices=("fake", "legacy"), default="fake")
    golden.add_argument("--output", type=Path, default=REPORTS / "golden-eval.json")
    golden.add_argument("--model-preset", choices=("fast", "deep", "pro"), default="fast")
    golden.add_argument("--max-cases", type=int)
    golden.add_argument("--allow-external", action="store_true")

    scenarios = subparsers.add_parser("list-scenarios", help="list validated HTTP scenarios")
    scenarios.add_argument("--directory", type=Path, default=SCENARIOS)

    scenario = subparsers.add_parser("scenario", help="run a manual-equivalent HTTP scenario")
    scenario.add_argument("path", type=Path)
    scenario.add_argument("--base-url", default="http://127.0.0.1:8000")
    scenario.add_argument("--var", action="append", default=[], metavar="NAME=VALUE")
    scenario.add_argument("--timeout", type=float, default=30)
    scenario.add_argument("--allow-remote", action="store_true")
    scenario.add_argument("--start-server", action="store_true")

    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    if args.command == "doctor":
        return run_doctor(args.profile)
    if args.command == "list-scenarios":
        return list_scenarios(args.directory)
    if args.command == "scenario":
        return run_scenario(args)
    if args.command == "golden":
        return run_golden(args)
    if args.command == "coverage":
        return run_pytest_profile("fast", args.pytest_args, coverage=True)
    if args.command == "external" and not args.allow_external:
        print("external tests require --allow-external", file=sys.stderr)
        return 2
    return run_pytest_profile(
        args.command,
        args.pytest_args,
        allow_external=args.command == "external",
    )


def run_doctor(profile: str) -> int:
    checks: list[tuple[str, bool, str]] = []
    checks.append(("Python >= 3.10", sys.version_info >= (3, 10), sys.version.split()[0]))
    for module in DOCTOR_MODULES[profile]:
        available = importlib.util.find_spec(module) is not None
        checks.append((f"module {module}", available, "installed" if available else "missing"))
    checks.append(
        (
            "canonical test directory",
            (ROOT / "tests" / "automated").is_dir(),
            "tests/automated",
        )
    )
    pytest_config = (ROOT / "pytest.ini").read_text(encoding="utf-8")
    checks.append(
        (
            "isolated pytest discovery",
            "testpaths = tests/automated" in pytest_config,
            "pytest.ini",
        )
    )
    try:
        scenario_count = validate_scenarios(SCENARIOS)
    except ScenarioError as exc:
        checks.append(("HTTP scenarios", False, str(exc)))
    else:
        checks.append(("HTTP scenarios", scenario_count > 0, f"{scenario_count} valid"))

    for name, passed, detail in checks:
        print(f"[{'PASS' if passed else 'FAIL'}] {name}: {detail}")
    failed = [name for name, passed, _ in checks if not passed]
    if failed:
        print("Install or repair prerequisites before running this profile.", file=sys.stderr)
        return 1
    return 0


def run_golden(args: argparse.Namespace) -> int:
    if args.runner == "legacy" and not args.allow_external:
        print(
            "legacy Golden Eval requires --allow-external because it calls a real model",
            file=sys.stderr,
        )
        return 2
    if args.max_cases is not None and args.max_cases < 1:
        print("--max-cases must be a positive integer", file=sys.stderr)
        return 2

    from scripts.testing.golden_eval import GoldenEvalError, run_golden_eval

    try:
        report = run_golden_eval(
            suite_path=args.suite,
            runner_name=args.runner,
            output_path=args.output,
            allow_external=args.allow_external,
            model_preset=args.model_preset,
            max_cases=args.max_cases,
        )
    except GoldenEvalError as exc:
        print(f"[FAIL] Golden Eval: {exc}", file=sys.stderr)
        return 1

    summary = report.summary
    print(
        f"[{'PASS' if summary.failed == 0 else 'FAIL'}] Golden Eval "
        f"{summary.passed}/{summary.total} passed; "
        f"runner={report.runner}; pass_rate={summary.pass_rate:.1%}"
    )
    if summary.failure_counts:
        failures = ", ".join(
            f"{component}={count}"
            for component, count in sorted(summary.failure_counts.items())
            if count
        )
        if failures:
            print(f"Failures: {failures}")
    print(f"Report: {args.output.resolve()}")
    return 0 if summary.failed == 0 else 1


def run_pytest_profile(
    profile: str,
    pytest_args: list[str],
    *,
    coverage: bool = False,
    allow_external: bool = False,
) -> int:
    REPORTS.mkdir(parents=True, exist_ok=True)
    PYTEST_TEMP.mkdir(parents=True, exist_ok=True)
    PYTEST_CACHE.mkdir(parents=True, exist_ok=True)
    command = [
        sys.executable,
        "-m",
        "pytest",
        "-m",
        PYTEST_PROFILES[profile],
        "-q",
        "-o",
        f"cache_dir={PYTEST_CACHE}",
        f"--junitxml={REPORTS / f'junit-{profile}.xml'}",
    ]
    if coverage:
        command.extend(
            [
                "--cov=src",
                "--cov=scripts/testing",
                "--cov-branch",
                "--cov-report=term-missing",
                f"--cov-report=xml:{REPORTS / 'coverage.xml'}",
                f"--cov-report=html:{REPORTS / 'htmlcov'}",
            ]
        )
    passthrough = list(pytest_args)
    if passthrough[:1] == ["--"]:
        passthrough = passthrough[1:]
    command.extend(passthrough)

    env = os.environ.copy()
    test_temp = str(PYTEST_TEMP)
    env.update({"TEMP": test_temp, "TMP": test_temp, "TMPDIR": test_temp})
    if allow_external:
        env["OPSMIND_ALLOW_EXTERNAL_TESTS"] = "1"
    print("Running:", " ".join(_display_command(command)), flush=True)
    return subprocess.call(command, cwd=ROOT, env=env)


def list_scenarios(directory: Path) -> int:
    try:
        paths = sorted(directory.glob("*.json"))
        if not paths:
            raise ScenarioError(f"no scenarios found in {directory}")
        for path in paths:
            scenario = load_scenario(path)
            print(f"{path.name}: {scenario.name} - {scenario.description}")
    except ScenarioError as exc:
        print(f"[FAIL] {exc}", file=sys.stderr)
        return 1
    return 0


def validate_scenarios(directory: Path) -> int:
    paths = sorted(directory.glob("*.json"))
    if not paths:
        raise ScenarioError(f"no scenarios found in {directory}")
    for path in paths:
        load_scenario(path)
    return len(paths)


def run_scenario(args: argparse.Namespace) -> int:
    scenario = load_scenario(args.path)
    variables = parse_variables(args.var)

    if args.start_server:
        try:
            with local_api_server(ROOT) as server:
                defaults = dict(server.variables)
                defaults.update(variables)
                print(f"Local API: {server.base_url}")
                code = _run_scenario_against(
                    scenario,
                    server.base_url,
                    defaults,
                    timeout=args.timeout,
                    allow_remote=False,
                )
                print(f"Server log: {server.log_path}")
                return code
        except (RuntimeError, OSError) as exc:
            print(f"[FAIL] local API startup failed: {exc}", file=sys.stderr)
            return 1

    return _run_scenario_against(
        scenario,
        args.base_url,
        variables,
        timeout=args.timeout,
        allow_remote=args.allow_remote,
    )


def _run_scenario_against(
    scenario,
    base_url: str,
    variables: dict[str, str],
    *,
    timeout: float,
    allow_remote: bool,
) -> int:
    if not allow_remote and not is_loopback_url(base_url):
        print("remote scenario targets require --allow-remote", file=sys.stderr)
        return 2

    started = time.perf_counter()
    error: str | None = None
    try:
        with httpx.Client(base_url=base_url, timeout=timeout) as client:
            runner = HttpScenarioRunner(client)
            result = runner.run(scenario, variables=variables, on_step=print_step)
        print(f"[PASS] {result.name}: {len(result.steps)} steps in {result.duration_ms:.1f}ms")
    except (ScenarioError, httpx.HTTPError) as exc:
        error = str(exc)
        print(f"[FAIL] {scenario.name}: {error}", file=sys.stderr)

    duration = time.perf_counter() - started
    report = write_scenario_junit(scenario.name, duration, error)
    print(f"JUnit: {report}")
    return 1 if error else 0


def print_step(result: StepResult) -> None:
    phase = "CLEANUP" if result.cleanup else "PASS"
    print(
        f"[{phase}] {result.name}: {result.method} {result.path} "
        f"-> {result.status_code} ({result.duration_ms:.1f}ms)"
    )


def parse_variables(items: list[str]) -> dict[str, str]:
    variables: dict[str, str] = {}
    for item in items:
        name, separator, value = item.partition("=")
        if not separator or not name.strip():
            raise SystemExit(f"invalid --var value {item!r}; expected NAME=VALUE")
        variables[name.strip()] = value
    return variables


def is_loopback_url(url: str) -> bool:
    hostname = urlparse(url).hostname
    if hostname is None:
        return False
    if hostname.lower() == "localhost":
        return True
    try:
        return ipaddress.ip_address(hostname).is_loopback
    except ValueError:
        return False


def write_scenario_junit(name: str, duration: float, error: str | None) -> Path:
    REPORTS.mkdir(parents=True, exist_ok=True)
    safe_name = re_safe_filename(name)
    report = REPORTS / f"scenario-{safe_name}.xml"
    suite = ET.Element(
        "testsuite",
        name="opsmind.http-scenario",
        tests="1",
        failures="1" if error else "0",
        time=f"{duration:.6f}",
    )
    case = ET.SubElement(suite, "testcase", name=name, classname="http.scenario", time=f"{duration:.6f}")
    if error:
        failure = ET.SubElement(case, "failure", message=error)
        failure.text = error
    ET.ElementTree(suite).write(report, encoding="utf-8", xml_declaration=True)
    return report


def re_safe_filename(value: str) -> str:
    return "".join(character if character.isalnum() or character in "-_" else "-" for character in value)


def _display_command(command: list[str]) -> list[str]:
    return [f'"{part}"' if " " in part else part for part in command]


if __name__ == "__main__":
    raise SystemExit(main())
