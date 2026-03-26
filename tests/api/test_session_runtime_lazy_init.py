from fastapi.testclient import TestClient

from src.api.main import app
import src.main_workflow as main_workflow


def test_session_routes_do_not_require_runtime_engines(monkeypatch, tmp_path):
    monkeypatch.setattr(main_workflow, "_core_instance", None)

    core = main_workflow.OpsMindCore(db_path=str(tmp_path / "opsmind.db"))
    monkeypatch.setattr(main_workflow, "_core_instance", core)

    app.dependency_overrides.clear()
    try:
        with TestClient(app) as client:
            login_resp = client.post(
                "/api/auth/login",
                json={"email": "admin@opsmind.local", "password": "admin123456"},
            )
            assert login_resp.status_code == 200
            token = login_resp.json()["access_token"]
            headers = {"Authorization": f"Bearer {token}"}

            status_resp = client.get("/api/status", headers=headers)
            assert status_resp.status_code == 200
            assert status_resp.json()["state"] == "idle"

            create_resp = client.post("/api/sessions", json={"name": "pytest会话"}, headers=headers)
            assert create_resp.status_code == 200
            body = create_resp.json()
            assert body["name"] == "pytest会话"
            assert body["session_id"]

            list_resp = client.get("/api/sessions", headers=headers)
            assert list_resp.status_code == 200
            sessions = list_resp.json()["sessions"]
            assert any(session["id"] == body["session_id"] for session in sessions)

        assert core.kb_engine is None
        assert core.data_engine is None
        assert core.db_engine is None
        assert core.agent is None
    finally:
        app.dependency_overrides.clear()
