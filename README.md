# OpsMind

[![Backend tests](https://github.com/okelekaf01-cmd/opsmind/actions/workflows/backend-tests.yml/badge.svg)](https://github.com/okelekaf01-cmd/opsmind/actions/workflows/backend-tests.yml)
[![License MIT](https://img.shields.io/badge/license-MIT-blue)](LICENSE)
[![Python 3.10](https://img.shields.io/badge/Python-3.10-3776ab)](TESTING.md)
[![v0.7.0 preview](https://img.shields.io/badge/v0.7.0-local_preview-167967)](CHANGELOG.md)

[English](README.en.md) · [在线演示](https://opsmind.site/landing) · [本地体验](docs/QUICKSTART.md) · [架构图](ARCHITECTURE.md) · [文档](DOCUMENTATION.md)

**OpsMind 是一个本地优先的数据分析工作台。** 用对话起草 SQL，直接修改业务口径，再把核对过的结果保存为图表和可重跑的看板。

Agent 核心编排由项目自研，包括 **ReAct 循环、手写 Tool Calling 编排**和带证据核验的调查流程。

![OpsMind 协作分析工作台，用户要求把已查询的渠道收入画成柱状图](docs/workspace.png)

*本地工作台实拍。示例使用合成 SQLite 订单和预设模型响应，查询与绘图由应用执行。*

## 从一道问题开始

> 按渠道比较订单金额，只统计单笔满 60 的订单。

五笔订单中，官网有 120 和 80，社交有 90 和 30，渠道有 60。先查全部订单就能得到截图中的 **200、120、60**。把最低金额改为 60 后，社交应降到 **90**，另外两个渠道金额保持一致。

在查询卡片里展开依据，核对筛选发生在汇总之前。改参数会重新取数，改图表颜色可复用原结果。保存看板时会固定查询和图表版本，整批刷新失败时仍能查看上次成功结果。[在本地复现](docs/QUICKSTART.md)

## 快速开始

只想先看产品，可以直接打开[收入分析演示](https://opsmind.site/landing)。要在本地验证数据和评分流程，在独立 Python 3.10 环境中运行以下命令，无需模型密钥。

```bash
git clone https://github.com/okelekaf01-cmd/opsmind.git
cd opsmind
python -m pip install -r requirements-test.txt
python scripts/test.py golden --runner fake
```

预期看到 `10/10 passed`。这一步用合成 DuckDB 数据和参考 SQL 校验评分器。要实际打开工作台并复现上图，按[双终端启动指南](docs/QUICKSTART.md)操作。

## Agent 如何工作

| 用户操作 | 执行路径 |
|---|---|
| 普通聊天中调用分析工具 | [自研 ReAct 循环](src/agent.py#L1218)解析模型返回的工具调用，检查参数、拦截重复请求、执行并回填结果，受时间和轮次限制。 |
| 在项目中与 AI 协作 | [协作服务](src/services/chat_collaboration.py)执行结构化计划。用户和 AI 修改同一份草稿，发布前检查版本，避免旧计划覆盖新编辑。 |
| 发起显式调查 | [Harness](src/agent_harness/)按计划取证和核验，证据不足时限制结论。Web 需要启用 Harness，桌面宿主已显式启用。 |

三条路径共用 [QueryRuntime](src/runtime/factory.py) 的授权、会话互斥、超时、取消和事件机制。模型通信使用 OpenAI 兼容 SDK。[架构与选型](ARCHITECTURE.md) · [一次退款为何会算重](docs/REFUNDS.md)

## 版本与验证

- **v0.7.0 本地预览**支持每项目一个主来源。协作查询快照支持 SQLite 和 DuckDB。桌面端提供开发宿主，安装包仍待交付。[版本记录](CHANGELOG.md)
- **本地执行与模型传输**。使用外部模型时，问题、授权表结构及相关上下文可发送到配置的服务。请先用合成数据体验。[安全说明](SECURITY.md)
- **离线验收**覆盖查询、授权、草稿冲突、看板批次和证据。真实模型效果另行评测。[复验记录与评测方法](docs/EVALUATION.md)
- **下一步**用已知答案验证真实模型能否沿用人工修正的退款口径，并在保存后换期重跑。[路线与验收标准](HANDOFF.md)

## 参与开发

[贡献指南](CONTRIBUTING.md) · [使用与配置](docs/REFERENCE.md) · [测试命令](TESTING.md) · [反馈问题](https://github.com/okelekaf01-cmd/opsmind/issues/new) · [MIT 许可](LICENSE)
