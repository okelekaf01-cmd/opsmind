# 编写 OpsMind 自动化测试

这里是 OpsMind 唯一默认收集的可信测试区。完整运行器说明见根目录 [`TESTING.md`](../../TESTING.md)，Agent 约束见 [`AGENTS.md`](AGENTS.md)。

## 1. 先选层级

| 要验证的行为 | 放置目录 | 推荐入口 |
| --- | --- | --- |
| 纯函数、规则、转换 | `unit/` | `python scripts/test.py unit` |
| 多个实现共享同一接口 | `contracts/` | `python scripts/test.py contract` |
| SQLite、DuckDB、DataSpace、Repository 协作 | `integration/` | `python scripts/test.py integration` |
| FastAPI、鉴权、SSE、错误码 | `api/` | `python scripts/test.py api` |
| 可连接本地服务的手测流程 | `scenarios/` | `python scripts/test.py scenario ...` |
| 浏览器完整旅程 | `e2e/` | `python scripts/test.py e2e` |
| 真实模型或远程资源 | 对应目录 + `external` marker | `python scripts/test.py external --allow-external` |

不要为了覆盖率把同一行为复制到多层。Unit 负责分支细节，Integration 负责组件协作，API/Scenario 负责公开协议。

## 2. 新功能测试流程

1. 写出一句公开行为，例如“用户只能读取自己的 Evidence”。
2. 列出成功、授权失败、输入边界、外部依赖失败和资源清理路径。
3. 选择最低但足够真实的层级。
4. 复用本目录 `conftest.py` 的合成 fixture。
5. 先运行目标文件或 profile，再运行 `fast`。
6. 修改生产代码时运行 `coverage`，检查关键分支而不只看总百分比。
7. 新增公开 HTTP 旅程时，同时增加或更新 scenario。

## 3. Pytest 模板

可从 [`templates/feature_unit.example.py`](templates/feature_unit.example.py) 开始。最小形式：

```python
from __future__ import annotations


def test_feature_describes_observable_behavior() -> None:
    actual = public_function("input")

    assert actual == "expected"
```

目录会自动添加 marker。只有跨目录或特殊属性才手工标记：

```python
import pytest


@pytest.mark.slow
def test_large_local_dataset_path() -> None:
    ...
```

集成测试优先使用真实本地组件：

```python
def test_query_reads_synthetic_warehouse(temp_duckdb) -> None:
    rows = temp_duckdb.execute(
        "SELECT region, SUM(revenue) FROM sales GROUP BY region ORDER BY region"
    ).fetchall()

    assert rows == [("north", 225), ("south", 150)]
```

API 测试复用 `api_harness`，它运行真实 FastAPI、Core 和临时 SQLite，仅替换验证码邮件网络边界：

```python
def test_authenticated_user_can_list_sessions(api_harness) -> None:
    login = api_harness.client.post(
        "/api/auth/login",
        json={
            "email": api_harness.admin_email,
            "password": api_harness.admin_password,
        },
    )
    token = login.json()["access_token"]

    response = api_harness.client.get(
        "/api/sessions",
        headers={"Authorization": f"Bearer {token}"},
    )

    assert response.status_code == 200
```

## 4. HTTP 场景模板

可复制 [`templates/http_scenario.example.json`](templates/http_scenario.example.json) 到 `scenarios/<feature>.json`。场景支持：

- `${variable}` 变量替换。
- `json.*`、`header.*`、`sse.<event>.*` 捕获。
- `status`、`json_contains`、`json_paths`、header、body、耗时和 SSE 顺序断言。
- multipart `files` 上传。
- 主流程失败后仍执行 `cleanup`。

验证和运行：

```powershell
python scripts/test.py list-scenarios
python scripts/test.py scenario tests/automated/scenarios/health.json --start-server
```

## 5. 常用命令

```powershell
# 环境完整性
python scripts/test.py doctor --profile fast
python scripts/test.py doctor --profile live

# 目标层和快速门禁
python scripts/test.py unit
python scripts/test.py fast

# 指定测试或透传 pytest 参数
python scripts/test.py fast -- tests/automated/unit/test_example.py -x -vv

# 报告
python scripts/test.py coverage
```

测试和场景产物只写入 `.test-results/`、`.test-artifacts/` 或系统临时目录，不要写入 `data/`。

## 6. 提交前检查

- 测试名描述公开行为和失败原因。
- 没有真实网络、业务数据、密钥或个人路径。
- 没有依赖执行顺序、当前时间或随机外部状态。
- 资源在 teardown/cleanup 中释放。
- 目标 profile 和 `fast` 通过。
- 修改业务代码时已查看 coverage 的缺失分支。
- 多租户资源同时覆盖 owner 成功和 cross-user 404，不能只写单向拒绝测试。
- 新增 fixture、命令或稳定约定时同步更新本 README 或根 `TESTING.md`。
