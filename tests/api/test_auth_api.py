def test_login_success(client, mock_core):
    mock_core.login.return_value = {
        "access_token": "test-token",
        "token_type": "bearer",
        "user": {
            "id": "user-001",
            "email": "ann@example.com",
            "display_name": "Ann",
            "is_active": True,
            "is_admin": True,
            "auth_provider": "local",
            "created_at": "2026-03-22T09:00:00",
            "last_login_at": None,
        },
    }

    resp = client.post("/api/auth/login", json={"email": "ann@example.com", "password": "secret"})

    assert resp.status_code == 200
    assert resp.json()["access_token"] == "test-token"
    mock_core.login.assert_called_once_with("ann@example.com", "secret")


def test_login_invalid_credentials(client, mock_core):
    mock_core.login.side_effect = PermissionError("邮箱或密码错误")

    resp = client.post("/api/auth/login", json={"email": "ann@example.com", "password": "bad"})

    assert resp.status_code == 401


def test_get_current_user_profile(client):
    resp = client.get("/api/auth/me")

    assert resp.status_code == 200
    body = resp.json()
    assert body["id"] == "user-001"
    assert body["email"] == "ann@example.com"


def test_change_password(client, mock_core):
    resp = client.post(
        "/api/auth/change-password",
        json={"old_password": "old-secret", "new_password": "new-secret-123"},
    )

    assert resp.status_code == 200
    assert resp.json()["success"] is True
    mock_core.change_password.assert_called_once_with("user-001", "old-secret", "new-secret-123")
