from __future__ import annotations

from typing import Any


def _login(harness, email: str, password: str) -> dict[str, Any]:
    response = harness.client.post(
        "/api/auth/login",
        json={"email": email, "password": password},
    )
    assert response.status_code == 200, response.text
    return response.json()


def _headers(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


def _create_session(harness, token: str, name: str) -> str:
    response = harness.client.post(
        "/api/sessions",
        headers=_headers(token),
        json={"name": name},
    )
    assert response.status_code == 200, response.text
    return str(response.json()["session_id"])


def test_admin_can_login_and_complete_session_lifecycle(api_harness) -> None:
    login = _login(api_harness, api_harness.admin_email, api_harness.admin_password)
    token = login["access_token"]
    assert login["token_type"] == "bearer"
    assert login["user"]["email"] == api_harness.admin_email
    assert login["user"]["is_admin"] is True

    me = api_harness.client.get("/api/auth/me", headers=_headers(token))
    assert me.status_code == 200
    assert me.json()["email"] == api_harness.admin_email

    session_id = _create_session(api_harness, token, "API integration session")
    listed = api_harness.client.get("/api/sessions", headers=_headers(token))
    assert listed.status_code == 200
    assert any(item["id"] == session_id for item in listed.json()["sessions"])

    messages = api_harness.client.get(
        f"/api/sessions/{session_id}/messages",
        headers=_headers(token),
    )
    assert messages.status_code == 200
    assert messages.json() == {"session_id": session_id, "messages": []}

    deleted = api_harness.client.delete(
        f"/api/sessions/{session_id}",
        headers=_headers(token),
    )
    assert deleted.status_code == 200
    assert deleted.json() == {"success": True}

    missing = api_harness.client.get(
        f"/api/sessions/{session_id}/messages",
        headers=_headers(token),
    )
    assert missing.status_code == 404

    rename_deleted = api_harness.client.patch(
        f"/api/sessions/{session_id}",
        headers=_headers(token),
        json={"name": "Deleted session"},
    )
    delete_again = api_harness.client.delete(
        f"/api/sessions/{session_id}",
        headers=_headers(token),
    )
    assert rename_deleted.status_code == 404
    assert delete_again.status_code == 404


def test_authentication_failures_do_not_create_authenticated_access(api_harness) -> None:
    wrong_password = api_harness.client.post(
        "/api/auth/login",
        json={"email": api_harness.admin_email, "password": "wrong-password"},
    )
    assert wrong_password.status_code == 401
    assert wrong_password.json()["detail"] == "邮箱或密码错误"

    missing_token = api_harness.client.get("/api/sessions")
    assert missing_token.status_code == 401

    invalid_token = api_harness.client.get(
        "/api/auth/me",
        headers=_headers("invalid-token"),
    )
    assert invalid_token.status_code == 401


def test_registered_users_cannot_read_each_others_sessions(api_harness) -> None:
    admin_login = _login(api_harness, api_harness.admin_email, api_harness.admin_password)
    admin_token = admin_login["access_token"]
    admin_session = _create_session(api_harness, admin_token, "Admin private session")

    user_email = "analyst@opsmind.local"
    user_password = "Analyst-test-123456"
    code_response = api_harness.client.post(
        "/api/auth/send-email-code",
        json={"email": user_email},
    )
    assert code_response.status_code == 200
    assert code_response.json() == {"success": True}

    registration = api_harness.client.post(
        "/api/auth/register",
        json={
            "email": user_email,
            "password": user_password,
            "display_name": "Test Analyst",
            "code": api_harness.sent_codes[user_email],
        },
    )
    assert registration.status_code == 200, registration.text
    user_token = registration.json()["access_token"]
    user_session = _create_session(api_harness, user_token, "User private session")

    user_reads_admin = api_harness.client.get(
        f"/api/sessions/{admin_session}/messages",
        headers=_headers(user_token),
    )
    admin_reads_user = api_harness.client.get(
        f"/api/sessions/{user_session}/messages",
        headers=_headers(admin_token),
    )
    assert user_reads_admin.status_code == 404
    assert admin_reads_user.status_code == 404

    admin_sessions = api_harness.client.get("/api/sessions", headers=_headers(admin_token)).json()
    user_sessions = api_harness.client.get("/api/sessions", headers=_headers(user_token)).json()
    admin_session_ids = {item["id"] for item in admin_sessions["sessions"]}
    user_session_ids = {item["id"] for item in user_sessions["sessions"]}
    assert admin_session in admin_session_ids
    assert user_session not in admin_session_ids
    assert user_session in user_session_ids
    assert admin_session not in user_session_ids

    assert api_harness.client.delete(
        f"/api/sessions/{admin_session}", headers=_headers(admin_token)
    ).status_code == 200
    assert api_harness.client.delete(
        f"/api/sessions/{user_session}", headers=_headers(user_token)
    ).status_code == 200
