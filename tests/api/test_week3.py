"""Week 3 功能测试：Feature Flags / df_cache / 飞书推送 / Drilldown API"""
import pandas as pd
import pytest


# ── Feature Flags — 纯逻辑层 ───────────────────────────────────────────────────

class TestFeatureFlagsLogic:
    def test_all_flags_default_true(self):
        from src.services.guardrails import check_feature, get_policy
        features = get_policy().get("features", {})
        for flag in ["enable_explain_panel", "enable_export", "enable_db_connect", "enable_drilldown"]:
            assert flag in features, f"{flag} 缺失"
            assert check_feature(flag) is True

    def test_toggle_off_and_on(self):
        from src.services.guardrails import check_feature, update_policy
        update_policy({"features": {"enable_drilldown": False}})
        assert check_feature("enable_drilldown") is False
        update_policy({"features": {"enable_drilldown": True}})
        assert check_feature("enable_drilldown") is True

    def test_unknown_flag_defaults_true(self):
        from src.services.guardrails import check_feature
        assert check_feature("nonexistent_flag_xyz") is True


# ── Feature Flags — HTTP 层 ────────────────────────────────────────────────────

class TestFeatureFlagsAPI:
    def test_get_features(self, client, mock_core):
        resp = client.get("/api/settings/features")
        assert resp.status_code == 200
        body = resp.json()
        for flag in ["enable_drilldown", "enable_export", "enable_db_connect", "enable_explain_panel"]:
            assert flag in body

    def test_patch_features(self, client, mock_core):
        resp = client.patch("/api/settings/features", json={"enable_export": False})
        assert resp.status_code == 200
        assert resp.json().get("enable_export") is False
        client.patch("/api/settings/features", json={"enable_export": True})

    def test_db_connect_blocked_when_disabled(self, client, mock_core):
        from src.services.guardrails import update_policy
        update_policy({"features": {"enable_db_connect": False}})
        try:
            resp = client.post(
                "/api/db/test",
                json={"config": {"dialect": "sqlite", "file": ":memory:"}},
            )
            assert resp.status_code == 403
        finally:
            update_policy({"features": {"enable_db_connect": True}})


# ── df_cache ──────────────────────────────────────────────────────────────────

class TestDfCache:
    def test_store_load_evict(self):
        from src.utils.df_cache import store, load, evict
        df = pd.DataFrame({"a": [1, 2], "b": ["x", "y"]})
        store("test-s1", df)
        assert load("test-s1") is not None
        assert list(load("test-s1").columns) == ["a", "b"]
        evict("test-s1")
        assert load("test-s1") is None

    def test_miss_returns_none(self):
        from src.utils.df_cache import load
        assert load("sess-that-does-not-exist-xyz") is None

    def test_lru_eviction(self):
        import src.utils.df_cache as dfc
        original = dfc._MAX_SESSIONS
        dfc._MAX_SESSIONS = 3
        try:
            for i in range(5):
                dfc.store(f"lru-{i}", pd.DataFrame({"v": [i]}))
            assert dfc.load("lru-0") is None, "lru-0 应已被淘汰"
            assert dfc.load("lru-1") is None, "lru-1 应已被淘汰"
            assert dfc.load("lru-4") is not None
        finally:
            dfc._MAX_SESSIONS = original
            for i in range(5):
                dfc.evict(f"lru-{i}")

    def test_overwrite_same_session(self):
        from src.utils.df_cache import store, load, evict
        store("ow-s", pd.DataFrame({"v": [1]}))
        store("ow-s", pd.DataFrame({"v": [99, 100]}))
        assert len(load("ow-s")) == 2
        assert load("ow-s")["v"].iloc[0] == 99
        evict("ow-s")


# ── Drilldown API ─────────────────────────────────────────────────────────────

class TestDrilldownAPI:
    def _seed(self, sid: str):
        from src.utils.df_cache import store
        df = pd.DataFrame({
            "month":   ["2024-01", "2024-01", "2024-02", "2024-03"],
            "region":  ["华东",   "华南",   "华东",   "华北"],
            "revenue": [100, 200, 150, 300],
        })
        store(sid, df)

    def test_basic_filter(self, client, mock_core):
        from src.utils.df_cache import evict
        sid = "drill-basic"
        self._seed(sid)
        try:
            resp = client.post("/api/drilldown", json={
                "session_id": sid,
                "filter_key": "month",
                "filter_value": "2024-01",
            })
            assert resp.status_code == 200, resp.text
            body = resp.json()
            assert body["total"] == 2
            assert body["filter_key"] == "month"
            assert len(body["rows"]) == 2
        finally:
            evict(sid)

    def test_no_cache_returns_404(self, client, mock_core):
        resp = client.post("/api/drilldown", json={
            "session_id": "sess-no-cache-xyz",
            "filter_key": "month",
            "filter_value": "2024-01",
        })
        assert resp.status_code == 404

    def test_invalid_column_returns_422(self, client, mock_core):
        from src.utils.df_cache import evict
        sid = "drill-badcol"
        self._seed(sid)
        try:
            resp = client.post("/api/drilldown", json={
                "session_id": sid,
                "filter_key": "nonexistent_col",
                "filter_value": "x",
            })
            assert resp.status_code == 422
        finally:
            evict(sid)

    def test_missing_session_id_returns_422(self, client, mock_core):
        resp = client.post("/api/drilldown", json={
            "filter_key": "month",
            "filter_value": "2024-01",
        })
        assert resp.status_code == 422

    def test_missing_filter_key_returns_422(self, client, mock_core):
        resp = client.post("/api/drilldown", json={
            "session_id": "any",
        })
        assert resp.status_code == 422

    def test_numeric_type_coercion(self, client, mock_core):
        from src.utils.df_cache import store, evict
        sid = "drill-numeric"
        df = pd.DataFrame({"score": [90, 85, 90, 70], "name": ["a", "b", "c", "d"]})
        store(sid, df)
        try:
            # 传字符串 "90"，应自动转换为 int 匹配
            resp = client.post("/api/drilldown", json={
                "session_id": sid,
                "filter_key": "score",
                "filter_value": "90",
            })
            assert resp.status_code == 200
            assert resp.json()["total"] == 2
        finally:
            evict(sid)

    def test_max_rows_limits_returned_rows(self, client, mock_core):
        from src.utils.df_cache import store, evict
        sid = "drill-maxrows"
        df = pd.DataFrame({"region": ["华东"] * 100, "v": range(100)})
        store(sid, df)
        try:
            resp = client.post("/api/drilldown", json={
                "session_id": sid,
                "filter_key": "region",
                "filter_value": "华东",
                "max_rows": 10,
            })
            body = resp.json()
            assert resp.status_code == 200
            assert body["total"] == 100
            assert len(body["rows"]) == 10
            assert body["truncated"] is True
        finally:
            evict(sid)

    def test_drilldown_blocked_when_flag_disabled(self, client, mock_core):
        from src.services.guardrails import update_policy
        update_policy({"features": {"enable_drilldown": False}})
        try:
            resp = client.post("/api/drilldown", json={
                "session_id": "any",
                "filter_key": "col",
                "filter_value": "v",
            })
            assert resp.status_code == 403
        finally:
            update_policy({"features": {"enable_drilldown": True}})


# ── 飞书推送 mock ─────────────────────────────────────────────────────────────

class TestFeishuPusherMock:
    def test_push_file_mock(self, tmp_path):
        import src.services.feishu_pusher as fp_mod
        fp_mod._APP_ID = ""
        fp_mod._APP_SECRET = ""
        from src.services.feishu_pusher import FeishuPusher
        f = tmp_path / "test.xlsx"
        f.write_bytes(b"fake")
        result = FeishuPusher().push_file(str(f), "oc_test")
        assert result["success"] and result["mock"]
        assert "message_id" in result

    def test_push_bitable_mock(self):
        import src.services.feishu_pusher as fp_mod
        fp_mod._APP_ID = ""
        fp_mod._APP_SECRET = ""
        from src.services.feishu_pusher import FeishuPusher
        result = FeishuPusher().push_bitable("测试表", [{"a": 1}, {"a": 2}])
        assert result["success"] and result["mock"]
        assert result["rows_written"] == 2

    def test_push_bitable_empty(self):
        import src.services.feishu_pusher as fp_mod
        fp_mod._APP_ID = ""
        fp_mod._APP_SECRET = ""
        from src.services.feishu_pusher import FeishuPusher
        result = FeishuPusher().push_bitable("空表", [])
        assert result["rows_written"] == 0
