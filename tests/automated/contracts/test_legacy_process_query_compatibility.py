from __future__ import annotations

import inspect
import threading

from src.main_workflow import OpsMindCore


def test_process_query_keeps_positional_contract_and_delegates_one_way() -> None:
    expected_parameters = [
        "self",
        "query",
        "session_id",
        "status_callback",
        "user_id",
        "model_preset",
        "cancel_event",
    ]
    assert list(inspect.signature(OpsMindCore.process_query).parameters) == expected_parameters

    core = object.__new__(OpsMindCore)
    calls = []
    cancel_event = threading.Event()

    def legacy(
        query,
        session_id=None,
        status_callback=None,
        user_id=None,
        model_preset="fast",
        cancel_event=None,
    ):
        calls.append(
            (
                query,
                session_id,
                status_callback,
                user_id,
                model_preset,
                cancel_event,
            )
        )
        return {"status": "success", "response": "legacy result"}

    core._process_query_legacy = legacy
    callback = lambda event, data: None

    result = core.process_query(
        "question",
        "session-1",
        callback,
        "user-1",
        "deep",
        cancel_event,
    )

    assert result == {"status": "success", "response": "legacy result"}
    assert calls == [
        (
            "question",
            "session-1",
            callback,
            "user-1",
            "deep",
            cancel_event,
        )
    ]
