from __future__ import annotations

import ipaddress
import os
import socket
import tempfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import pytest


_MISSING = object()
_temp_directory: tempfile.TemporaryDirectory[str] | None = None
_original_environment: dict[str, str | object] = {}


@dataclass(slots=True)
class ApiHarness:
    client: Any
    core: Any
    admin_email: str
    admin_password: str = field(repr=False)
    sent_codes: dict[str, str] = field(default_factory=dict, repr=False)


def pytest_configure(config: pytest.Config) -> None:
    global _temp_directory
    if _temp_directory is not None:
        return

    _temp_directory = tempfile.TemporaryDirectory(
        prefix="opsmind-tests-",
        ignore_cleanup_errors=True,
    )
    root = Path(_temp_directory.name)
    environment = {
        "OPSMIND_TESTING": "1",
        "APP_ENV": "test",
        "CHROMA_PERSIST_PATH": str(root / "chroma"),
        "OPSMIND_GROUNDING_METRICS_DB": str(root / "grounding.sqlite3"),
        "SANDBOX_SESSIONS_PATH": str(root / "sandbox-sessions"),
        "SANDBOX_JOBS_PATH": str(root / "sandbox-jobs"),
        "SANDBOX_ENABLED": "false",
        "SANDBOX_MODE": "off",
        "ANONYMIZED_TELEMETRY": "FALSE",
        "SECRET_KEY": "test-only-secret-key-not-for-production-0123456789abcdef",
    }
    if os.getenv("OPSMIND_ALLOW_EXTERNAL_TESTS") != "1":
        environment.update({"DEEPSEEK_API_KEY": "", "EMBEDDING_API_KEY": ""})

    for key, value in environment.items():
        _original_environment[key] = os.environ.get(key, _MISSING)
        os.environ[key] = value
    setattr(config, "_opsmind_test_root", root)


def pytest_unconfigure(config: pytest.Config) -> None:
    global _temp_directory
    for key, original in _original_environment.items():
        if original is _MISSING:
            os.environ.pop(key, None)
        else:
            os.environ[key] = str(original)
    _original_environment.clear()
    if _temp_directory is not None:
        _temp_directory.cleanup()
        _temp_directory = None


def pytest_collection_modifyitems(items: list[pytest.Item]) -> None:
    markers_by_directory = {
        "smoke": "smoke",
        "unit": "unit",
        "contracts": "contract",
        "integration": "integration",
        "api": "api",
        "e2e": "e2e",
    }
    for item in items:
        path_parts = set(Path(str(item.path)).parts)
        for directory, marker in markers_by_directory.items():
            if directory in path_parts and item.get_closest_marker(marker) is None:
                item.add_marker(getattr(pytest.mark, marker))


def pytest_runtest_setup(item: pytest.Item) -> None:
    if item.get_closest_marker("external") and os.getenv("OPSMIND_ALLOW_EXTERNAL_TESTS") != "1":
        pytest.skip("external test requires: python scripts/test.py external --allow-external")


@pytest.fixture(autouse=True)
def no_external_network(request: pytest.FixtureRequest, monkeypatch: pytest.MonkeyPatch) -> None:
    if request.node.get_closest_marker("external"):
        return

    real_connect = socket.socket.connect
    real_connect_ex = socket.socket.connect_ex
    real_getaddrinfo = socket.getaddrinfo

    def guarded_connect(instance: socket.socket, address: Any) -> Any:
        _require_loopback_address(address)
        return real_connect(instance, address)

    def guarded_connect_ex(instance: socket.socket, address: Any) -> Any:
        _require_loopback_address(address)
        return real_connect_ex(instance, address)

    def guarded_getaddrinfo(host: Any, *args: Any, **kwargs: Any) -> Any:
        if host is not None:
            _require_loopback_host(host)
        return real_getaddrinfo(host, *args, **kwargs)

    monkeypatch.setattr(socket.socket, "connect", guarded_connect)
    monkeypatch.setattr(socket.socket, "connect_ex", guarded_connect_ex)
    monkeypatch.setattr(socket, "getaddrinfo", guarded_getaddrinfo)


def _require_loopback_address(address: Any) -> None:
    if isinstance(address, str):
        return
    if not isinstance(address, tuple) or not address:
        raise RuntimeError(f"test network blocked unsupported address: {address!r}")
    _require_loopback_host(address[0])


def _require_loopback_host(host: Any) -> None:
    value = host.decode() if isinstance(host, bytes) else str(host)
    if value.lower() == "localhost":
        return
    try:
        if ipaddress.ip_address(value).is_loopback:
            return
    except ValueError:
        pass
    raise RuntimeError(
        f"external network blocked during tests: {value}; mark the test external and use --allow-external"
    )


@pytest.fixture(scope="session")
def isolated_test_root(pytestconfig: pytest.Config) -> Path:
    return getattr(pytestconfig, "_opsmind_test_root")


@pytest.fixture
def synthetic_csv(tmp_path: Path) -> Path:
    path = tmp_path / "sales.csv"
    path.write_text(
        "date,region,revenue\n"
        "2026-01-01,north,100\n"
        "2026-01-02,south,150\n"
        "2026-01-03,north,125\n",
        encoding="utf-8",
    )
    return path


@pytest.fixture
def temp_chat_db(tmp_path: Path):
    from src.utils.database import ChatDatabase

    return ChatDatabase(str(tmp_path / "opsmind.sqlite3"))


@pytest.fixture
def temp_duckdb(tmp_path: Path):
    duckdb = pytest.importorskip("duckdb")
    connection = duckdb.connect(str(tmp_path / "warehouse.duckdb"))
    connection.execute("CREATE TABLE sales(date DATE, region VARCHAR, revenue INTEGER)")
    connection.execute(
        "INSERT INTO sales VALUES "
        "('2026-01-01', 'north', 100), "
        "('2026-01-02', 'south', 150), "
        "('2026-01-03', 'north', 125)"
    )
    try:
        yield connection
    finally:
        connection.close()


@pytest.fixture
def api_harness(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    admin_email = "test-admin@opsmind.local"
    admin_password = "Test-only-admin-123456"
    sent_codes: dict[str, str] = {}
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("ADMIN_EMAIL", admin_email)
    monkeypatch.setenv("ADMIN_PASSWORD", admin_password)

    # Chroma disables telemetry under pytest, but older posthog APIs can still emit errors.
    import posthog
    monkeypatch.setattr(posthog, "capture", lambda *args, **kwargs: None)

    # Importing the API first preserves its Windows Chroma native-library warmup order.
    from fastapi.testclient import TestClient
    from src.api.deps import get_opsmind_core
    from src.api.main import app
    from src import main_workflow

    def capture_verification_code(email: str, code: str) -> None:
        sent_codes[email] = code

    monkeypatch.setattr(main_workflow, "send_verification_code", capture_verification_code)
    monkeypatch.setattr(main_workflow.OpsMindCore, "_warm_system_docs_kb", lambda self: None)
    core = main_workflow.OpsMindCore(
        charts_path=str(tmp_path / "charts"),
        db_path=str(tmp_path / "opsmind.sqlite3"),
    )

    previous_overrides = dict(app.dependency_overrides)
    app.dependency_overrides[get_opsmind_core] = lambda: core
    try:
        with TestClient(app) as client:
            yield ApiHarness(
                client=client,
                core=core,
                admin_email=admin_email,
                admin_password=admin_password,
                sent_codes=sent_codes,
            )
    finally:
        app.dependency_overrides.clear()
        app.dependency_overrides.update(previous_overrides)
