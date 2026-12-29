"""One identical, synthetic collaboration task for offline and opt-in PLAN runs."""

import asyncio
import os

import pytest

from src.agent_harness.planning_model import configured_planning_model
from src.runtime.query_runtime import QueryOutcome
from tests.automated.integration.test_analyst_workspace import analyst
from tests.automated.integration.test_chat_collaboration import (
    collab, execute, query_plan, request as make_request,
)


@pytest.mark.parametrize("provider", [
    "fixture",
    pytest.param("plan", marks=pytest.mark.external),
])
def test_channel_totals(collab, provider):
    work, _, project, user, session, set_model, _ = collab
    if provider == "plan":
        if not all(os.environ.get(key) for key in ("DEEPSEEK_API_KEY", "DEEPSEEK_API_BASE")):
            pytest.fail("Set an explicit PLAN endpoint and key in the test environment")
        work.model_factory = configured_planning_model
    else:
        set_model(query_plan())

    query = make_request(
        collab,
        text="按 channel 汇总所有订单的 amount，返回 channel 和 revenue 两列。请执行查询，只给表格。",
    )
    result = asyncio.run(execute(collab, query))
    assert result.outcome == QueryOutcome.SUCCEEDED
    cards = [block for block in result.response_blocks if block.get("result_id")]
    assert len(cards) == 1
    snapshot = work.result(project, user, cards[0]["result_id"], rows=True)
    assert sorted((row["channel"], float(row["revenue"])) for row in snapshot["rows"]) == [
        ("ads", 5), ("web", 30),
    ]
    assert len(work.store.conversation(project, user, session)["turns"]) == 1
