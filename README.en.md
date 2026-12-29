# OpsMind

[![Backend tests](https://github.com/okelekaf01-cmd/opsmind/actions/workflows/backend-tests.yml/badge.svg)](https://github.com/okelekaf01-cmd/opsmind/actions/workflows/backend-tests.yml)
[![License MIT](https://img.shields.io/badge/license-MIT-blue)](LICENSE)
[![Python 3.10](https://img.shields.io/badge/Python-3.10-3776ab)](TESTING.md)
[![v0.7.0 preview](https://img.shields.io/badge/v0.7.0-local_preview-167967)](CHANGELOG.md)

[中文](README.md) · [Interactive demo](https://opsmind.site/landing) · [Architecture](ARCHITECTURE.md) · [Contributing](CONTRIBUTING.md)

**OpsMind is a local-first data analysis workspace.** Ask a question, review the SQL, correct the business rule and save a versioned result. Reopen it later to inspect the evidence or rerun the analysis with different parameters.

![The project workspace renders a bar chart from a saved SQL result](docs/workspace.png)

*Local Web UI with synthetic SQLite orders and scripted model responses. The application executes the query and renders the chart.*

## Try it locally

In an isolated Python 3.10 environment, run the offline DuckDB reference suite.

```bash
git clone https://github.com/okelekaf01-cmd/opsmind.git
cd opsmind
python -m pip install -r requirements-test.txt
python scripts/test.py golden --runner fake
```

Expect `10/10 passed`. This checks reference SQL and the grader. It requires no API key. For the workspace in the screenshot, keep the checkout free of personal configuration and start the synthetic host from the repository root.

```bash
python tests/automated/e2e/analyst_browser_host.py
```

In a second terminal with Node.js 22 or 24 and pnpm 10, run the following commands from the repository root.

```bash
cd frontend
pnpm install --frozen-lockfile
pnpm build
pnpm start --hostname 127.0.0.1 --port 3000
```

Open [the local login page](http://127.0.0.1:3000/login). Use the disposable fixture account `analyst-browser@local.test` and password `Synthetic-Only-12345`. Open **协作工作台验收** and send **比较渠道收入，先只返回表格**, then **把当前结果画成柱状图**. Expect totals of 200, 120 and 60. A minimum order amount of 60 reduces the second total to 90. Stop both terminals with Ctrl+C. Each host run creates a fresh local fixture.

## How the agent works

- The [custom ReAct loop](src/agent.py#L1218) handles tool calling in the general analysis agent. It parses calls, checks arguments and budgets, blocks duplicate work and sends observations back through an OpenAI-compatible client.
- [Project collaboration](src/services/chat_collaboration.py) executes structured plans against a shared draft. A revision check protects edits made while the model was working.
- The [investigation harness](src/agent_harness/) verifies evidence before publishing claims. All three paths share [QueryRuntime](src/runtime/factory.py) for authorization, cancellation, timeouts and events.

## Scope and evidence

The v0.7.0 preview uses one source per project. Collaborative snapshots support SQLite and DuckDB. The desktop host is available for development. Configured external models may receive questions, schema and context. See [security guidance](SECURITY.md).

The [evaluation notes](docs/EVALUATION.md) separate offline checks from opt-in model tests. The next milestone is to verify a corrected refund rule across saved and rerun analyses. [Changelog](CHANGELOG.md) · [Documentation](DOCUMENTATION.md) · [MIT](LICENSE)
