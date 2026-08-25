# OpsMind Automated Test Guide

本文件适用于 `tests/automated/` 及其所有子目录。根目录 `AGENTS.md` 仍然有效；冲突时遵循根规则定义的优先级。

## 1. 开始前

1. 阅读根目录 `TESTING.md` 和本目录 `README.md`。
2. 确认被验证的是公开行为，而不是私有方法或内部调用顺序。
3. 搜索是否已有相同契约、fixture 或 HTTP 场景，优先扩展而不是复制。
4. 使用项目 Conda 环境 `opmind`，不要另建 venv。
5. 明确测试层级、目标失败模式、外部依赖替代方式和最小验证命令。

## 2. 分层位置

- `smoke/`：安装、导入、健康检查等最小可用性。
- `unit/`：纯函数、确定性规则和测试平台自测。
- `contracts/`：跨实现复用的稳定公开契约。
- `integration/`：真实项目组件配合临时 SQLite、DuckDB 和文件系统。
- `api/`：FastAPI 路由、鉴权、SSE 和错误协议。
- `e2e/`：少量完整用户旅程。
- `scenarios/`：可由 `scripts/test.py scenario` 执行的声明式 HTTP 手测脚本。

目录会自动映射 pytest marker，不要为了通过筛选随意叠加错误 marker。`external`、`benchmark`、`slow` 仍需显式标记。

## 3. 强制约束

- 默认测试必须离线、确定、可重复，不读取仓库 `.env`。
- 禁止真实 LLM、生产数据库、远程 Sandbox、飞书和互联网调用。
- 需要外部依赖时使用 `external`，且只能通过 `python scripts/test.py external --allow-external` 运行。
- 数据必须使用合成 fixture；不得提交真实 CSV、Token、连接串、个人路径或生成报告。
- 使用 `tmp_path`、`isolated_test_root`、`temp_chat_db`、`temp_duckdb`、`synthetic_csv`。
- 优先运行真实 Repository、Router、SQL guard 和 Adapter，只替代真正的网络边界。
- 不用大量 `MagicMock` 锁死内部调用顺序；如果公开行为难以测试，应先提出更深的模块边界。
- 所有创建的 Session、文件、数据库记录和进程必须在 fixture teardown 或 scenario `cleanup` 中释放。
- 不得把历史 `tests/` 目录重新加入默认发现；迁移必须逐文件审计。

## 4. HTTP 场景规则

- 场景文件放在 `scenarios/`，文件名使用 `lower_snake_case.json`。
- 每个场景必须有明确 `name`、独立步骤和必要 cleanup。
- 敏感或环境相关值只能通过 `required_variables` 和 `--var` 注入。
- 先断言状态和稳定业务字段，再捕获后续步骤需要的值。
- SSE 断言检查语义事件顺序和关键 payload，不锁死无关状态文本。
- 远程地址必须显式 `--allow-remote`；涉及真实外部服务时仍应归入 external 流程。

## 5. 完成标准

代码或测试变更完成前至少执行：

```powershell
python scripts/test.py <target-profile>
python scripts/test.py fast
```

修改 `src/` 时还应执行：

```powershell
python scripts/test.py coverage
```

修改 HTTP 场景时执行目标场景；能本地隔离启动时优先使用 `--start-server`。最终报告目标测试、fast、coverage/场景结果，说明剩余未验证项，不得用手测代替失败的自动化门禁。

