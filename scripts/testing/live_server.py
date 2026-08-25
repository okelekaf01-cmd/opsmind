from __future__ import annotations

import os
import socket
import subprocess
import sys
import time
from contextlib import contextmanager
from dataclasses import dataclass, field
from pathlib import Path
from typing import Iterator
from uuid import uuid4

import httpx


@dataclass(frozen=True, slots=True)
class RunningServer:
    base_url: str
    log_path: Path
    workdir: Path
    variables: dict[str, str] = field(repr=False)


def _available_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as server:
        server.bind(("127.0.0.1", 0))
        return int(server.getsockname()[1])


@contextmanager
def local_api_server(repo_root: Path, *, startup_timeout: float = 90) -> Iterator[RunningServer]:
    artifacts_root = repo_root / ".test-artifacts"
    artifacts_root.mkdir(parents=True, exist_ok=True)
    workdir = artifacts_root / f"live-{uuid4().hex[:12]}"
    workdir.mkdir(parents=True)
    data_dir = workdir / "data"
    data_dir.mkdir()
    log_path = workdir / "server.log"
    port = _available_port()
    base_url = f"http://127.0.0.1:{port}"

    admin_email = "test-admin@opsmind.local"
    admin_password = "Test-only-admin-123456"
    env = os.environ.copy()
    python_path = env.get("PYTHONPATH", "")
    env.update(
        {
            "PYTHONPATH": str(repo_root) + (os.pathsep + python_path if python_path else ""),
            "APP_ENV": "test",
            "ADMIN_EMAIL": admin_email,
            "ADMIN_PASSWORD": admin_password,
            "SECRET_KEY": "test-only-secret-key-not-for-production-0123456789abcdef",
            "CHROMA_PERSIST_PATH": str(data_dir / "chroma"),
            "OPSMIND_GROUNDING_METRICS_DB": str(data_dir / "grounding.sqlite3"),
            "SANDBOX_ENABLED": "false",
            "SANDBOX_MODE": "off",
            "ANONYMIZED_TELEMETRY": "FALSE",
            "DEEPSEEK_API_KEY": "",
            "EMBEDDING_API_KEY": "",
        }
    )
    creationflags = subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0

    with log_path.open("w", encoding="utf-8") as log_file:
        process = subprocess.Popen(
            [
                sys.executable,
                "-m",
                "uvicorn",
                "src.api.main:app",
                "--host",
                "127.0.0.1",
                "--port",
                str(port),
                "--log-level",
                "warning",
            ],
            cwd=workdir,
            env=env,
            stdout=log_file,
            stderr=subprocess.STDOUT,
            creationflags=creationflags,
        )
        try:
            _wait_until_ready(process, base_url, log_path, startup_timeout)
            yield RunningServer(
                base_url=base_url,
                log_path=log_path,
                workdir=workdir,
                variables={"email": admin_email, "password": admin_password},
            )
        finally:
            _stop_process(process)


def _wait_until_ready(
    process: subprocess.Popen,
    base_url: str,
    log_path: Path,
    timeout: float,
) -> None:
    deadline = time.monotonic() + timeout
    with httpx.Client(timeout=1) as client:
        while time.monotonic() < deadline:
            if process.poll() is not None:
                raise RuntimeError(
                    f"local API exited with code {process.returncode}: {_log_tail(log_path)}"
                )
            try:
                response = client.get(f"{base_url}/api/health")
                if response.status_code == 200:
                    return
            except httpx.HTTPError:
                pass
            time.sleep(0.25)
    raise RuntimeError(f"local API did not become healthy within {timeout}s: {_log_tail(log_path)}")


def _stop_process(process: subprocess.Popen) -> None:
    if process.poll() is not None:
        return
    process.terminate()
    try:
        process.wait(timeout=10)
    except subprocess.TimeoutExpired:
        process.kill()
        process.wait(timeout=5)


def _log_tail(path: Path, max_chars: int = 2000) -> str:
    try:
        return path.read_text(encoding="utf-8", errors="replace")[-max_chars:]
    except OSError:
        return "<server log unavailable>"
