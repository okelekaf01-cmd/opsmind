"""Week 3 HTTP 端点快速验证脚本（可直接运行）"""
import os, sys
os.chdir(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, '.')

import warnings
warnings.filterwarnings("ignore")
import logging
logging.disable(logging.CRITICAL)

from unittest.mock import MagicMock
from fastapi.testclient import TestClient
from src.api.main import app
from src.api.dependencies import get_current_admin_user, get_current_user
from src.api.deps import get_opsmind_core
from src.services.guardrails import update_policy
from src.utils.df_cache import store, evict
import pandas as pd

fake_user = {
    "id": "u1", "email": "a@b.com", "display_name": "A",
    "is_active": True, "is_admin": True, "auth_provider": "local",
    "created_at": "2026-01-01", "last_login_at": None,
}
mock_core = MagicMock()
mock_core.context_manager = MagicMock()
mock_core.context_manager.db = MagicMock()
mock_core.context_manager.db.get_session.return_value = {
    "session_id": "sess-001", "user_id": "u1", "db_config": None,
}
app.dependency_overrides[get_opsmind_core] = lambda: mock_core
app.dependency_overrides[get_current_user] = lambda: fake_user
app.dependency_overrides[get_current_admin_user] = lambda: fake_user

passed = 0
failed = 0

def check(name, cond, detail=""):
    global passed, failed
    if cond:
        print(f"  PASS  {name}")
        passed += 1
    else:
        print(f"  FAIL  {name}" + (f": {detail}" if detail else ""))
        failed += 1

with TestClient(app) as c:
    print("\n── Feature Flags API ────────────────────────────────")

    r = c.get("/api/settings/features")
    check("GET /settings/features → 200", r.status_code == 200)
    body = r.json()
    for flag in ["enable_drilldown", "enable_export", "enable_db_connect", "enable_explain_panel"]:
        check(f"  flag {flag} present", flag in body)

    r = c.patch("/api/settings/features", json={"enable_export": False})
    check("PATCH features enable_export=false → 200", r.status_code == 200)
    check("PATCH features returns updated value", r.json().get("enable_export") is False)
    c.patch("/api/settings/features", json={"enable_export": True})
    check("PATCH features restore → still works", c.get("/api/settings/features").json().get("enable_export") is True)

    update_policy({"features": {"enable_db_connect": False}})
    r = c.post("/api/db/test", json={"config": {"dialect": "sqlite", "file": ":memory:"}})
    check("db/test blocked when enable_db_connect=false → 403", r.status_code == 403, f"got {r.status_code}")
    update_policy({"features": {"enable_db_connect": True}})

    print("\n── Drilldown API ────────────────────────────────────")

    # 正常过滤
    sid = "test-drill-1"
    df = pd.DataFrame({
        "month": ["2024-01","2024-01","2024-02","2024-03"],
        "revenue": [100, 200, 150, 300],
    })
    store(sid, df)
    r = c.post("/api/drilldown", json={"session_id": sid, "filter_key": "month", "filter_value": "2024-01"})
    check("drilldown basic filter → 200", r.status_code == 200, r.text)
    if r.status_code == 200:
        body = r.json()
        check("drilldown returns correct total=2", body["total"] == 2, f"got {body.get('total')}")
        check("drilldown returns 2 rows", len(body["rows"]) == 2)
    evict(sid)

    # 无缓存
    r = c.post("/api/drilldown", json={"session_id": "no-such-xyz", "filter_key": "month", "filter_value": "x"})
    check("drilldown no-cache → 404", r.status_code == 404, f"got {r.status_code}")

    # 不存在的列
    sid2 = "test-drill-2"
    store(sid2, pd.DataFrame({"a": [1]}))
    r = c.post("/api/drilldown", json={"session_id": sid2, "filter_key": "nonexistent", "filter_value": "x"})
    check("drilldown invalid column → 422", r.status_code == 422, f"got {r.status_code}")
    evict(sid2)

    # 缺少 session_id
    r = c.post("/api/drilldown", json={"filter_key": "month", "filter_value": "x"})
    check("drilldown missing session_id → 422", r.status_code == 422, f"got {r.status_code}")

    # max_rows 截断
    sid3 = "test-drill-3"
    store(sid3, pd.DataFrame({"region": ["华东"] * 100, "v": range(100)}))
    r = c.post("/api/drilldown", json={"session_id": sid3, "filter_key": "region", "filter_value": "华东", "max_rows": 10})
    check("drilldown max_rows=10 → 200", r.status_code == 200)
    if r.status_code == 200:
        body = r.json()
        check("drilldown total=100 but rows=10", body["total"] == 100 and len(body["rows"]) == 10, str(body.get("total")))
        check("drilldown truncated=true", body["truncated"] is True)
    evict(sid3)

    # 数字类型强制转换
    sid4 = "test-drill-4"
    store(sid4, pd.DataFrame({"score": [90, 85, 90], "name": ["a","b","c"]}))
    r = c.post("/api/drilldown", json={"session_id": sid4, "filter_key": "score", "filter_value": "90"})
    check("drilldown numeric coercion '90'→int → 200", r.status_code == 200)
    if r.status_code == 200:
        check("drilldown coercion returns 2 rows", r.json()["total"] == 2, str(r.json().get("total")))
    evict(sid4)

    # Feature flag guard
    update_policy({"features": {"enable_drilldown": False}})
    r = c.post("/api/drilldown", json={"session_id": "any", "filter_key": "col", "filter_value": "v"})
    check("drilldown blocked when flag disabled → 403", r.status_code == 403, f"got {r.status_code}")
    update_policy({"features": {"enable_drilldown": True}})

app.dependency_overrides.clear()

print(f"\n{'='*52}")
print(f"  {passed} passed, {failed} failed")
print(f"{'='*52}")
sys.exit(0 if failed == 0 else 1)
