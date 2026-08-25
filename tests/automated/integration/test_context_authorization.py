from __future__ import annotations

import pytest


def test_cached_session_context_does_not_bypass_owner_check(tmp_path) -> None:
    from src.services.context_manager import ContextManager

    manager = ContextManager(str(tmp_path / "context.sqlite3"))
    session_id = manager.create_session("Owner session", user_id="owner-user")

    context = manager.get_session_context(session_id, user_id="owner-user")
    assert context.user_id == "owner-user"

    with pytest.raises(ValueError, match="会话不存在"):
        manager.get_session_context(session_id, user_id="other-user")
