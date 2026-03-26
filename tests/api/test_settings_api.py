def test_get_workbench_settings(client, mock_core):
    resp = client.get("/api/settings/workbench")

    assert resp.status_code == 200
    assert resp.json()["theme"] == "dark"
    mock_core.get_workbench_settings.assert_called_once_with("user-001")


def test_update_workbench_settings(client, mock_core):
    resp = client.patch(
        "/api/settings/workbench",
        json={
            "theme": "light",
            "default_home": "knowledge",
            "context_auto_compress_threshold": 30,
        },
    )

    assert resp.status_code == 200
    mock_core.update_workbench_settings.assert_called_once_with(
        "user-001",
        {
            "theme": "light",
            "default_home": "knowledge",
            "context_auto_compress_threshold": 30,
        },
    )


def test_get_admin_settings(client, mock_core):
    resp = client.get("/api/settings/admin")

    assert resp.status_code == 200
    assert resp.json()["charts_path"] == "./data/exports/charts"
    mock_core.get_admin_settings.assert_called_once_with()


def test_update_admin_settings(client, mock_core):
    resp = client.patch(
        "/api/settings/admin",
        json={
            "charts_path": "./data/exports/custom",
            "context_summary_refresh_interval": 12,
        },
    )

    assert resp.status_code == 200
    mock_core.update_admin_settings.assert_called_once_with(
        "user-001",
        {
            "charts_path": "./data/exports/custom",
            "context_summary_refresh_interval": 12,
        },
    )
