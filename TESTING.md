# OpsMind 测试手册

当前离线结果及受控的真实模型检查见[复验记录](docs/EVALUATION.md)。

OpsMind 使用一个可信自动化测试区和一个统一脚本入口：

- `tests/automated/`：默认 PR 门禁，只放可重复、可版本化的测试。
- `scripts/test.py`：所有测试 profile、环境诊断和 HTTP 场景入口。
- `tests/automated/scenarios/`：可直接连接本地服务的声明式手测旅程。
- `.test-results/`：JUnit、coverage XML 和 HTML 报告。
- `.test-artifacts/`：脚本启动的隔离服务数据和日志。

历史 `tests/` 文件不会被默认收集；迁移前必须先确认无真实数据、个人路径、外部网络和隐式环境依赖。

## 1. 安装

项目在 Windows 上使用 Conda 环境 `opmind`（Python 3.10）。先激活已有环境，再补齐测试插件：

```powershell
conda activate opmind
python -m pip install -r requirements-test.txt
python scripts\test.py doctor --profile fast
```

如果当前终端没有加载 Conda，可通过 Conda 直接在该环境中运行命令：

```powershell
conda run -n opmind python scripts\test.py doctor --profile fast
```

不要在本仓库旁另建 venv 复制环境。新机器应先按项目部署说明创建 `opmind` Conda 环境，再通过 `requirements-test.txt` 补测试依赖。

`requirements-dev.txt` 在测试依赖之上增加格式化、静态检查、Notebook 和浏览器开发工具。

## 2. 统一入口

```powershell
# PR 快速门禁：不运行 e2e、external、benchmark、slow
python scripts/test.py fast

# 分层执行
python scripts/test.py smoke
python scripts/test.py unit
python scripts/test.py contract
python scripts/test.py integration
python scripts/test.py api
python scripts/test.py e2e

# 分支覆盖率 + JUnit + XML + HTML
python scripts/test.py coverage

# 零模型成本的版本化 Agent Golden Eval
python scripts/test.py golden --runner fake

# 显式外部测试；普通命令无法误触发
python scripts/test.py external --allow-external

# 透传 pytest 参数
python scripts/test.py fast -- -x -vv
```

Windows 若在 `tmp_path` 初始化阶段对默认 pytest 临时目录报 `WinError 5`，可为本次运行指定新的目录，避免改动原临时目录：

```powershell
$opsmindRunId = [guid]::NewGuid().ToString('N').Substring(0, 8)
python scripts/test.py fast -- "--basetemp=.test-results/fast-$opsmindRunId"
```

profile 无测试时返回非零退出码，避免一个空门禁被误认为通过。

## 3. 手测等价 HTTP 场景

查看可用场景：

```powershell
python scripts/test.py list-scenarios
```

连接已经运行的本地 API：

```powershell
python scripts/test.py scenario tests/automated/scenarios/health.json
```

脚本启动隔离 API，自动使用临时数据库和测试管理员完成 Session 生命周期：

```powershell
python scripts/test.py scenario tests/automated/scenarios/local_session_lifecycle.json --start-server
```

连接现有本地环境时显式提供场景变量；变量值不会打印到命令报告中：

```powershell
python scripts/test.py scenario tests/automated/scenarios/local_session_lifecycle.json `
  --base-url http://127.0.0.1:8000 `
  --var email=test@example.com `
  --var password=local-test-password
```

远程地址默认拒绝，必须增加 `--allow-remote`。该开关只表示明确选择目标，不会绕过服务自身鉴权。

### 场景接口

```json
{
  "name": "example journey",
  "required_variables": ["email", "password"],
  "steps": [
    {
      "name": "login",
      "request": {
        "method": "POST",
        "path": "/api/auth/login",
        "json": {"email": "${email}", "password": "${password}"}
      },
      "expect": {
        "status": 200,
        "json_paths": {"access_token": {"$type": "string"}}
      },
      "capture": {"access_token": "json.access_token"}
    }
  ],
  "cleanup": []
}
```

支持的请求字段：

- `headers`、`query`、`json`、`data`、`content`、`timeout_seconds`。
- `files`：multipart 上传，值可为文件路径或 `{path, content_type}`。
- `${variable}`：用于 path、header、query、JSON 和文件路径；完整占位符保留原值类型。

支持的断言：

- `status`：单个状态码或状态码数组。
- `json_contains`：递归 JSON 子集。
- `json_paths`：点路径断言，支持 `$exists`、`$equals`、`$matches`、`$in`、`$type`。
- `headers`、`body_contains`、`max_duration_ms`。
- `sse_events`：按顺序匹配事件，并可对 `data_contains`、`data_paths` 继续断言。

支持从 `json.*`、`header.*`、`sse.<event>.*` 和 `text` 捕获变量。`cleanup` 在主步骤失败后仍会执行；可用 `if_variables` 避免清理尚未创建的资源。

## 4. 测试隔离

`tests/automated/conftest.py` 默认：

- 统一入口将 pytest、Python tempfile、cache、Chroma、Grounding 指标和 Sandbox workspace 指向 `.test-results/` 下的隔离目录，避免依赖个人 Windows 系统临时目录权限。
- 清空模型和 Embedding API key，关闭 Sandbox 和匿名遥测。
- 阻止所有非 loopback DNS/socket 连接。
- 仅当测试标记为 `external` 且入口带 `--allow-external` 时允许外部网络。
- 提供 `synthetic_csv`、`temp_chat_db`、`temp_duckdb`、`isolated_test_root` 和 `api_harness` fixture。

`api_harness` 运行真实 FastAPI、`OpsMindCore` 和临时 SQLite，只替换验证码邮件网络边界并关闭产品手册 KB 预热。它适合验证认证、授权、Session、DataSpace 和 Evidence 等公开 API 行为；不要再逐层 mock Router、Core 和 Repository。

测试不得读取仓库 `.env`、生产数据库、真实业务 CSV 或个人绝对路径。

## 5. 新增测试

编写新测试前先阅读 [`tests/automated/README.md`](tests/automated/README.md)；Agent 在该目录工作时还必须遵循就近的 [`tests/automated/AGENTS.md`](tests/automated/AGENTS.md)。目录内提供 unit 和 HTTP scenario 模板。

目录自动映射 marker：

```text
tests/automated/
  smoke/         -> smoke
  unit/          -> unit
  contracts/     -> contract
  integration/   -> integration
  api/           -> api
  e2e/           -> e2e
  scenarios/     -> HTTP 场景定义
```

优先通过公开接口验证行为。LLM、远程数据库、云 Sandbox 和飞书等外部边界使用可脚本化替身；SQLite、DuckDB、Repository、Router 和 Adapter 尽量运行真实实现。

## 6. 报告与 CI

- `.test-results/junit-<profile>.xml`：每次 profile 执行报告。
- `.test-results/coverage.xml`：CI/IDE 可读取的覆盖率。
- `.test-results/htmlcov/index.html`：本地可视化覆盖率。
- `.test-results/scenario-<name>.xml`：手测等价场景报告。
- `.test-results/golden-eval.json`：版本化 Golden Investigation 结果。
- `.test-artifacts/live-*/server.log`：脚本启动服务的日志和隔离数据。

GitHub Actions 运行 `doctor --profile fast` 和 `coverage`，并在成功或失败时上传报告。覆盖率当前先建立基线；未确认稳定基线前不设置虚假的全仓库高阈值。

2026-08-18 本地可信基线：Golden Fake Eval 10/10，fast/coverage 187/187，全仓库 statement + branch 综合覆盖率 30.0%，`src/agent_harness` 72.1%。外部 Legacy Golden、BIRD 和真实模型 benchmark 不属于默认门禁，本轮未运行。

## 7. 协作查询/看板浏览器验收

2026-10-24：query/dashboard integration、HTTP 与 Runtime 合同纳入默认门禁，fast/coverage 各 373 passed，综合覆盖率 39.0%。使用合成 SQLite/DuckDB，仅替换模型网络边界；不代表真实模型质量或公开 benchmark 成绩。

完整浏览器旅程为显式手动验收，不在 fast 中自动启动服务。使用现有 Python、Node、Playwright 与已安装浏览器；不需要修改项目依赖或测试配置。先确认本机 8000/3000 空闲，不得终止未知进程。三个终端分别运行：

```powershell
# 仓库根目录，已激活 opmind
python tests/automated/e2e/analyst_browser_host.py

# frontend 目录
npm.cmd run build
npm.cmd run start -- --hostname 127.0.0.1 --port 3000

# 仓库根目录；Playwright 须已可解析，或设置 PLAYWRIGHT_MODULE 指向现有模块
# CHROME_PATH 可选，指向现有 Chrome/Chromium 可执行文件
node tests/automated/e2e/analyst_workspace_browser.cjs
```

合成服务将应用库、来源和产物隔离至 `.test-artifacts/analyst-browser/run-*`，元数据、截图和结果报告位于其父目录。脚本只针对该合成服务的测试账号，拒绝外部 HTTP/数据库网络连接，使用 Fake Model；不接真实模型或业务数据。浏览器验证迟到提案保留编辑、只查结果、改图不重查、看板映射/排序/布局/刷新与重开，检查 1440/768/390px 和页面异常。结束后停止自己启动的两个服务，保留测试目录作为证据。若共享 pytest 临时目录权限不匹配，可为每次运行指定独立 `--basetemp=.test-results/<run>`；不要更改全局临时目录权限或覆盖其他运行。

## 聊天协作回归（2026-11-03）

C1～C3 的定向入口：

```powershell
python scripts/test.py integration tests/automated/integration/test_chat_collaboration.py --basetemp=.test-results/collaboration-integration
python scripts/test.py api tests/automated/api/test_chat_collaboration_http.py --basetemp=.test-results/collaboration-api
python scripts/test.py fast -- --basetemp=.test-results/collaboration-fast
python scripts/test.py coverage -- --basetemp=.test-results/collaboration-coverage
```

每次使用新的 basetemp，避免复用被其他进程持有的临时目录。生成物与进程临时目录应放 D:；仅为当前测试进程设置 TEMP/TMP，不修改系统设置。`chat_shared_draft.json` 在隔离合成项目验证零模型的草稿审阅、父 Run 与历史卡片。`analyst_browser_host.py` 阻断外网，仅替换模型网络边界；`chat_collaboration_browser.cjs` 验证 Web 与 Electron 真实 preload 的同一旅程，`analyst_workspace_browser.cjs` 回归原专业入口。浏览器、Chrome/Electron 和输出 metadata 由调用方注入，不新增依赖；桌面专用构建与完整 Supervisor 启动的验收边界分别记录。
