from __future__ import annotations

import ast
from pathlib import Path

import pytest


PROJECT_ROOT = Path(__file__).resolve().parents[3]
RUNTIME_ADAPTERS = [
    "src/api/routers/chat.py",
    "src/api/routers/mcp.py",
    "src/api/routers/feishu_bot.py",
    "tests/benchmarks/bird_eval.py",
    "tests/benchmarks/quick_eval.py",
    "tests/benchmarks/sql_only_eval.py",
]


@pytest.mark.parametrize("relative_path", RUNTIME_ADAPTERS)
def test_runtime_adapters_do_not_bypass_query_runtime(relative_path: str) -> None:
    path = PROJECT_ROOT / relative_path
    tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    bypasses = [
        node.lineno
        for node in ast.walk(tree)
        if isinstance(node, ast.Call)
        and isinstance(node.func, ast.Attribute)
        and node.func.attr == "process_query"
    ]

    assert bypasses == [], f"{relative_path} bypasses QueryRuntime at lines {bypasses}"
