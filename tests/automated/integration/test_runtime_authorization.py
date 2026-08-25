from __future__ import annotations

import pytest

from src.runtime import (
    DatabaseSessionAuthorizer,
    Principal,
    QueryAuthorizationError,
)


def test_runtime_authorizer_returns_owned_active_session_snapshot(temp_chat_db) -> None:
    session_id = temp_chat_db.create_session("Owned runtime", user_id="owner")
    authorizer = DatabaseSessionAuthorizer(temp_chat_db)

    snapshot = authorizer(Principal(subject="owner"), session_id)

    assert snapshot.session_id == session_id
    assert snapshot.owner_id == "owner"
    assert snapshot.data["title"] == "Owned runtime"

    with pytest.raises(QueryAuthorizationError):
        authorizer(Principal(subject="other-user"), session_id)

    assert temp_chat_db.delete_session(session_id, user_id="owner")
    with pytest.raises(QueryAuthorizationError):
        authorizer(Principal(subject="owner"), session_id)
