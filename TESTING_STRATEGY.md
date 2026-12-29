# OpsMind Automated Testing Strategy

> 状态：P0 测试平台骨架已实施，P0.4 关键业务链路迁移中  
> 原始设计日期：2026-07-15；last_verified：2026-10-10（配置与入口静态核对）
> 最近运行基线：2026-11-03 fast/coverage 各 401 passed，statement + branch 综合覆盖率 40.0%；桌面 Node 10 passed、前端 Node 7 passed；Web/桌面前端构建和 SQLite/DuckDB + HTTP/SSE + Web/Electron 隔离旅程通过。模型均使用替身，不代表真实模型能力或完整宿主/安装器验收。
> 当前门禁入口见 [TESTING.md](TESTING.md)。原 P0 建设顺序作为历史记录保留，不能据此重复实施 Runtime 或测试平台；前端自动化、外部模型与完整业务覆盖仍有缺口。

## 1. 目标

OpsMind 的测试体系不是追求一个好看的全仓库覆盖率，而是确保：

1. 同一业务契约在 Web、CLI、MCP、飞书和评测调用中保持一致。
2. Agent、SQL、Evidence、授权、取消和并发的关键失败路径可自动验证。
3. PR 测试默认离线、可重复、可在干净环境运行。
4. 真实模型、远程数据库、浏览器和 benchmark 与快速门禁分离。
5. 覆盖率采用逐步提高的 ratchet，不允许新代码降低关键模块覆盖率。

官方依据：

- pytest 推荐将测试与应用代码分离，并通过稳定的测试发现和 import 模式运行。
- coverage.py 支持分支覆盖率，可发现“代码行执行了但条件另一侧从未验证”的问题。
- GitHub Actions 官方 Python 流程支持固定 Python 版本、pytest、pytest-cov、JUnit 和 coverage artifact。

参考：

- https://docs.pytest.org/en/stable/explanation/goodpractices.html
- https://coverage.readthedocs.io/en/latest/branch.html
- https://coverage.readthedocs.io/en/latest/config.html
- https://docs.github.com/en/actions/tutorials/build-and-test-code/python

## 2. 当前基线

- `tests/` 下约有 70 个历史 Python 文件，尚未完成逐个迁移和公开审计。
- `tests/automated/` 是唯一默认收集区；`--confcutdir` 阻止加载历史根 conftest。
- 已建立 pytest marker、严格配置、60 秒默认 timeout 和 branch coverage 配置。
- `requirements-test.txt` 是测试依赖入口，`requirements-dev.txt` 在其上增加开发工具。
- `scripts/test.py` 提供 doctor、分层 pytest、coverage 和声明式 HTTP 场景入口。
- 自动测试默认使用临时目录、合成 fixture，并阻断非 loopback 网络。
- `health.json` 和 `local_session_lifecycle.json` 提供真实 HTTP 手测等价样板。
- 固定收入历史基线（2026-10-10）：fast/coverage 各 276 passed，statement + branch 综合覆盖率 34.3%；覆盖认证/Session/Evidence 授权、Runtime、Harness 和固定收入等关键合同，不代表完整业务或真实模型能力。
- 前端没有 test、lint、typecheck script。
- 历史测试仍混合单元、集成、脚本、真实模型评测、canary、E2E 和生成报告，不能视为当前门禁。
- 部分测试直接调用私有方法或大量 patch 内部实现，重构时容易产生无意义失败。

结论：可复用测试平台入口已经建立，但业务测试覆盖仍处于迁移起点，不能把平台自测数量当作产品质量覆盖。

## 3. 测试分层

### 3.1 Unit

适用：纯算法和确定性规则。

- Router 规则与能力分类。
- SQL RequestGuard、Validator、Repair 规则。
- ResultSanity、Grounding 规则。
- RelationGraph、Quality Profile。
- 结果格式化和数据转换纯函数。

要求：毫秒级、无磁盘或仅使用 `tmp_path`、无网络、无真实模型。

### 3.2 Contract

适用：稳定模块边界，是 Runtime P0 核心。

- `QueryRuntime.start/cancel/result/events`。
- Session 授权和同 Session single-flight。
- 事件序号、唯一终态、取消和超时。
- CHAT/RAG/SCHEMA/MIXED/ReAct 结果兼容。
- SSE Adapter、未来 CLI/MCP Adapter 对同一 Runtime 结果的等价投影。
- SQL Provider 和 Sandbox Provider contract。

同一套 contract 应能运行在 Fake Executor、Legacy Executor 和未来 Query Executor 上。

### 3.3 Integration

适用：多个真实模块协作，但外部依赖可本地替代。

- 临时 SQLite 保存用户、Session、消息、Evidence。
- 临时 DuckDB 执行 schema、SQL、安全检查、导出和 lineage。
- 临时目录覆盖 DataSpace、KB artifact 和 Sandbox workspace。
- Fake Model 只替代 LLM 网络边界，Core、Router、Agent tool dispatch、Repository 尽量走真实实现。
- 本地 owned Sandbox HTTP Adapter 可保留少量集成测试。

禁止为了方便逐层 mock 内部函数；代码可控时优先显式注入依赖。

### 3.4 API

通过 FastAPI TestClient/httpx 验证：

- 登录和 Session 所有权。
- `/chat/stream` SSE 事件顺序与 payload。
- `/chat/stop` 授权、取消和资源释放。
- DataSpace 上传、导入、状态、失败清理。
- Evidence 按用户隔离。
- MCP/飞书 Adapter 只验证传输映射，不复制核心业务断言。

### 3.5 End-to-End

只保留少量高价值路径：

- 创建项目或 Session。
- 导入合成数据。
- 提问并收到流式结果。
- 查看表格、图表和 Evidence。
- 停止一次长任务。

E2E 不负责覆盖全部业务分支。浏览器测试失败时应保留截图、trace 和服务日志。

### 3.6 External / Benchmark

- 真实 LLM。
- 真实远程数据库。
- 云 Sandbox。
- BIRD、自定义题集和性能/成本评测。

这些测试必须显式 marker，默认 PR 不运行；通过手动、nightly 或 release gate 执行。

## 4. 目标目录与 Marker

当前可信结构：

```text
tests/
  automated/
    smoke/
    unit/
    contracts/
    integration/
    api/
    e2e/
    scenarios/
    conftest.py
```

Marker：

- `unit`
- `contract`
- `integration`
- `api`
- `e2e`
- `external`
- `benchmark`
- `slow`

目录调整属于 Level 2。实施时先审计现有 70 个文件并分类为：保留、重写、归档、生成物、敏感/不可公开；不能直接取消 `tests/` ignore 后一次性提交所有内容。

## 5. 标准测试命令

统一入口已经落地，正式门禁命令为：

```powershell
# PR 快速门禁：无网络、无真实模型
python scripts/test.py fast

# Runtime 契约
python scripts/test.py contract

# 本地集成
python scripts/test.py integration

# API/SSE
python scripts/test.py api

# 覆盖率
python scripts/test.py coverage

# 外部评测：必须显式触发
python scripts/test.py external --allow-external
```

## 6. 覆盖率策略

### 6.1 不直接设置全仓库 90%

当前基线未知，直接设置高阈值会产生两种坏结果：大量低价值测试，或通过 exclude/pragma 伪造覆盖率。

正确顺序：

1. 首先测量可重复的离线基线。
2. 新增 Runtime、授权、SQL 安全和 Evidence 代码必须随测试进入。
3. 覆盖率阈值只升不降。
4. 关键模块单独查看分支覆盖率和未覆盖行。

### 6.2 建议门槛

- Phase 1：建立基线，CI 不因历史低覆盖失败，但报告必须生成。
- Phase 2：PR 快速集合全局覆盖率不低于基线。
- Phase 3：`query_runtime`、授权、SQL 安全、Evidence 达到约 85% 分支覆盖。
- Phase 4：稳定离线测试集合达到 70% 以上综合覆盖，再逐步提高。

覆盖率不能代替以下断言：跨用户隔离、并发状态不串、SQL 只读、Evidence 可追踪、取消不影响其他 Run。

## 7. Fixture 与替代依赖

推荐共享 Fixture：

- `temp_chat_db`：临时 SQLite。
- `temp_duckdb`：包含小型合成 schema 和数据。
- `temp_dataspace`：临时 DataSpace/KB 目录。
- `fake_model`：可脚本化 token、tool call、错误和超时。
- `runtime_factory`：同一 Contract 对不同 Executor 执行。
- `authenticated_client`：真实 FastAPI 依赖覆盖后的 TestClient。
- `no_external_network`：默认阻止未显式标记测试访问互联网。

Mock 原则：

- mock LLM、远程 DB、云 Sandbox、飞书等真正外部边界。
- 不 mock Runtime 内部 handler 之间的调用顺序。
- 不用 `object.__new__` 绕过复杂构造器作为长期测试方案；这通常说明模块边界需要深化。
- 使用参数化覆盖不同执行路径，避免复制大量相似测试。

## 8. CI 分层

### Pull Request

1. Backend fast：unit + contract + integration + api，禁止外部网络。
2. Frontend static：typecheck、lint；前端测试框架落地后加入 component tests。
3. Build smoke：FastAPI import/health、Next.js build。
4. 生成 JUnit 和 coverage XML artifact，即使失败也保留报告。

### Main / Nightly

- 完整离线测试。
- Playwright E2E。
- Docker Sandbox smoke。
- 可选真实模型 canary，限制题数、成本和超时。

### Release

- 安装与启动 smoke。
- 数据迁移/兼容性测试。
- 公开 benchmark 固定数据、模型、参数和计算方法。

本地项目环境使用 Conda `opmind`（Python 3.10）；CI 使用 GitHub Actions `setup-python` 固定 Python 3.10。首轮只跑一个已验证版本，稳定后再增加矩阵，避免一开始把依赖兼容问题与测试体系建设混在一起。

## 9. 原 P0 建设顺序（历史规划）

### P0.1：测试资产审计与版本化

- 审计 `tests/` 中的密钥、真实数据、生成报告和过期脚本。
- 用精确 ignore 替换整体 `tests/` ignore。
- 保留现有文件，先分类，不做大规模删除。
- 对齐 `requirements-dev.txt` 与实际支持的 pytest 版本。

### P0.2：测试运行器与配置

- 增加 pytest marker、testpaths、严格 marker 和合理 timeout。
- 增加 coverage branch、source、omit、report 配置。
- 增加离线网络防护和临时数据 Fixture。
- 确保干净环境一个命令可运行。

### P0.3：可复用测试接口与手测等价场景

- 统一 `scripts/test.py` profile、退出码和 JUnit/coverage 产物。
- 建立声明式 HTTP 场景：变量、捕获、JSON/SSE 断言、multipart 和 cleanup。
- 支持连接本地服务或脚本启动隔离 FastAPI 服务。
- 测试平台自身必须有离线自测。

### P0.4：迁移关键真实链路

- 认证、Session、Evidence、Runtime、SQL 安全及收入分析等合同已有门禁；历史 DataSpace 等资产仍需按风险逐批审计，不从本旧计划推断尚无 Runtime 测试。
- FastAPI -> Core -> SQLite/DuckDB -> Result 使用本地替代依赖。
- SSE Adapter parity。
- SQL 安全和 Evidence message ID；Evidence 权限已由 owner/cross-user API 测试覆盖。
- DataSpace 完整生命周期及失败清理。

### P0.5：CI 与覆盖率基线

- GitHub Actions 跑 PR 快速门禁。
- 上传 JUnit/coverage artifact。
- 记录首次稳定基线，再启用 ratchet。

### P1：Runtime Contract、前端与真实外部链路

- Query Runtime Fake/Legacy Contract Test 已落地，后续 Adapter 持续复用。
- 引入前端 unit/component test script。
- 固化少量 Playwright E2E。
- nightly 真实模型和 benchmark。

## 10. 原 P0 验收标准（后续变更仍应保持）

1. 干净 clone 可以通过单一命令安装开发依赖并运行 PR 快速测试。
2. 所有测试和必要合成 Fixture 被 Git 跟踪，生成报告和敏感数据被精确忽略。
3. 快速测试不访问互联网、不依赖个人路径，目标执行时间低于 5 分钟。
4. 声明式 HTTP 场景能复现健康、认证和 Session 生命周期，并总是执行 cleanup。
5. CI 生成 JUnit 和分支覆盖率报告。
6. 真实模型、E2E 和 benchmark 不阻塞普通 PR，但有固定触发方式。
7. 测试失败能定位到 unit、contract、integration、API、场景或外部依赖层，而不是只能人工重跑全链路。
8. Runtime 实施前必须在该平台上补 Fake/Legacy Contract，不能再次绕过体系直接开发。

## 11. 实施风险

- 直接跟踪全部 tests 可能公开真实数据或生成报告：必须先审计。
- 统一 pytest 版本可能暴露旧测试兼容问题：先固定环境，再逐批迁移。
- 强制离线会发现隐藏网络依赖：这是应修复的测试设计问题，不应简单关闭门禁。
- 过早设置高覆盖率会诱导低价值测试：先基线、后 ratchet。
- E2E 数量过多会导致慢和 flaky：只保留核心用户旅程。
- CI、依赖、目录和 ignore 修改均属 Level 2，实施前需要明确授权和回滚方案。
