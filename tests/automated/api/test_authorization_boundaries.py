from __future__ import annotations

from typing import Any


def _headers(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


def _login(harness, email: str, password: str) -> dict[str, Any]:
    response = harness.client.post(
        "/api/auth/login",
        json={"email": email, "password": password},
    )
    assert response.status_code == 200, response.text
    return response.json()


def _register_user(harness, email: str) -> dict[str, Any]:
    password = "Authorization-test-123456"
    code_response = harness.client.post(
        "/api/auth/send-email-code",
        json={"email": email},
    )
    assert code_response.status_code == 200, code_response.text

    response = harness.client.post(
        "/api/auth/register",
        json={
            "email": email,
            "password": password,
            "display_name": "Authorization Test User",
            "code": harness.sent_codes[email],
        },
    )
    assert response.status_code == 200, response.text
    return response.json()


def _create_session(harness, token: str, name: str) -> str:
    response = harness.client.post(
        "/api/sessions",
        headers=_headers(token),
        json={"name": name},
    )
    assert response.status_code == 200, response.text
    return str(response.json()["session_id"])


def _create_evidence_pack(
    harness,
    session_id: str,
    user_id: str,
    message_id: str,
) -> str:
    from src.services.evidence_pack import EvidencePack

    return EvidencePack.create(
        session_id=session_id,
        message_id=message_id,
        user_id=user_id,
        verified=True,
        execution_mode="db_query",
        tool_calls_log=[],
        artifacts={"charts": [], "tables": [], "downloads": []},
        model_version="test-model",
        database=harness.core.context_manager.db,
    )


def test_evidence_is_visible_only_to_its_session_owner(api_harness) -> None:
    admin = _login(api_harness, api_harness.admin_email, api_harness.admin_password)
    analyst = _register_user(api_harness, "evidence-analyst@opsmind.local")
    admin_token = admin["access_token"]
    analyst_token = analyst["access_token"]
    admin_session = _create_session(api_harness, admin_token, "Admin evidence")
    analyst_session = _create_session(api_harness, analyst_token, "Analyst evidence")
    admin_pack = _create_evidence_pack(
        api_harness,
        admin_session,
        admin["user"]["id"],
        "admin-message",
    )
    analyst_pack = _create_evidence_pack(
        api_harness,
        analyst_session,
        analyst["user"]["id"],
        "analyst-message",
    )

    own_list = api_harness.client.get(
        f"/api/sessions/{analyst_session}/evidence-packs",
        headers=_headers(analyst_token),
    )
    own_detail = api_harness.client.get(
        f"/api/evidence-packs/{analyst_pack}",
        headers=_headers(analyst_token),
    )
    cross_list = api_harness.client.get(
        f"/api/sessions/{admin_session}/evidence-packs",
        headers=_headers(analyst_token),
    )
    cross_detail = api_harness.client.get(
        f"/api/evidence-packs/{admin_pack}",
        headers=_headers(analyst_token),
    )

    assert own_list.status_code == 200
    assert {item["pack_id"] for item in own_list.json()["packs"]} == {analyst_pack}
    assert own_detail.status_code == 200
    assert own_detail.json()["pack_id"] == analyst_pack
    assert cross_list.status_code == 404
    assert cross_detail.status_code == 404


def test_chat_control_endpoints_reject_another_users_session(api_harness) -> None:
    admin = _login(api_harness, api_harness.admin_email, api_harness.admin_password)
    analyst = _register_user(api_harness, "chat-analyst@opsmind.local")
    admin_session = _create_session(
        api_harness,
        admin["access_token"],
        "Admin active chat",
    )
    analyst_headers = _headers(analyst["access_token"])

    stream = api_harness.client.post(
        "/api/chat/stream",
        headers=analyst_headers,
        json={"session_id": admin_session, "query": "读取管理员数据"},
    )
    stop = api_harness.client.post(
        "/api/chat/stop",
        headers=analyst_headers,
        json={"session_id": admin_session},
    )
    owner_stop = api_harness.client.post(
        "/api/chat/stop",
        headers=_headers(admin["access_token"]),
        json={"session_id": admin_session},
    )

    assert stream.status_code == 404
    assert stop.status_code == 404
    assert owner_stop.status_code == 200
    assert owner_stop.json() == {"ok": True, "cancel_signaled": False}
