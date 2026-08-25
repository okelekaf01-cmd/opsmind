from __future__ import annotations

import os
import socket
from pathlib import Path

import pytest


def test_default_test_environment_is_isolated(isolated_test_root: Path) -> None:
    assert Path(os.environ["CHROMA_PERSIST_PATH"]).is_relative_to(isolated_test_root)
    assert Path(os.environ["OPSMIND_GROUNDING_METRICS_DB"]).is_relative_to(isolated_test_root)
    assert os.environ["DEEPSEEK_API_KEY"] == ""
    assert os.environ["EMBEDDING_API_KEY"] == ""
    assert os.environ["SANDBOX_ENABLED"] == "false"


def test_external_dns_is_blocked_by_default() -> None:
    with pytest.raises(RuntimeError, match="external network blocked"):
        socket.getaddrinfo("example.com", 443)

    assert socket.getaddrinfo("localhost", 8000)


def test_synthetic_csv_fixture_contains_no_business_data(synthetic_csv: Path) -> None:
    content = synthetic_csv.read_text(encoding="utf-8")
    assert "date,region,revenue" in content
    assert content.count("\n") == 4
