# Contributing to OpsMind

欢迎用中文或英文提交问题和改进。先从[合成样例](docs/QUICKSTART.md)复现，再查看[代码地图](PROJECT_STRUCTURE.md)。遇到安全问题请按 [SECURITY.md](SECURITY.md) 处理。

## 提交问题

请说明版本或提交号、操作系统、数据源类型、复现步骤、预期和实际结果。优先提供最小合成数据。涉及金额时，写明订单与退款的粒度、时间范围和期望数字。移除凭据、数据库地址、个人信息和真实业务数据。

## 提交改动

1. 从最新 main 建立主题分支。一个 PR 聚焦一个可以独立解释和验证的行为。
2. 先读对应设计及目录约定。新增入口复用 QueryRuntime 和已有只读 SQL 边界。修复问题时加入能复现原失败的测试。
3. 在独立 Python 3.10 环境中，从仓库根目录执行以下检查。前端、桌面和场景检查见 [TESTING.md](TESTING.md)。
4. 说明用户可见变化、验证结果和剩余限制。涉及公开接口、存储或依赖时说明兼容性及回滚方式。界面变化请附合成数据截图。

```bash
python -m pip install -r requirements-test.txt
python scripts/test.py doctor --profile fast
python scripts/test.py fast
```

推荐按行为拆分提交，例如 `fix(workspace): preserve draft edits during refresh`。请将实际配置、测试输出和数据库留在本机。

## In English

Start with the [offline demo](README.en.md), reproduce the issue with synthetic data and include the expected result. Branch from main, keep each PR focused and run the checks above. Explain compatibility, tests and remaining gaps. Use [private reporting guidance](SECURITY.md) for sensitive issues.
