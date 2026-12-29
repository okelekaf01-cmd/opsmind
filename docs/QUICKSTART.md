# 在本地复现渠道收入图

[中文首页](../README.md) · [English instructions](../README.en.md) · [正式应用配置](REFERENCE.md)

这条路径使用仓库自带的[演示服务](../tests/automated/e2e/analyst_browser_host.py)。它创建独立的 SQLite 项目和测试账号，用固定响应模拟模型规划。界面、查询执行、结果保存和绘图都走应用代码。准备一个干净的开发目录，留出本机 8000 和 3000 端口，无需配置个人密钥。

## 1. 准备环境

使用独立 Python 3.10 环境、Node.js 22 或 24 和 pnpm 10。已有仓库时，从仓库根目录开始，跳过前两行。

```bash
git clone https://github.com/okelekaf01-cmd/opsmind.git
cd opsmind
python -m pip install -r requirements-test.txt
python scripts/test.py golden --runner fake
```

最后一步单独验证订单与退款的 DuckDB 样例，预期为 `10/10 passed`。网页演示使用下面的五笔渠道订单。

## 2. 启动两个终端

终端一，在仓库根目录启动合成数据服务。

```bash
python tests/automated/e2e/analyst_browser_host.py
```

等 [API 健康检查](http://127.0.0.1:8000/api/health) 返回 `status: ok`。终端二，从同一仓库根目录启动前端。

```bash
cd frontend
pnpm install --frozen-lockfile
pnpm build
pnpm start --hostname 127.0.0.1 --port 3000
```

打开 [本地登录页](http://127.0.0.1:3000/login)，用演示账号 `analyst-browser@local.test` 和演示密码 `Synthetic-Only-12345` 登录。固定账号仅用于本机隔离示例。

## 3. 核对一次查询

1. 从侧栏打开「协作工作台验收」，发送「比较渠道收入，先只返回表格」。
2. 核对官网 200、社交 120、渠道 60，再发送「把当前结果画成柱状图」。查看图表卡片里的查询依据。
3. 回到查询卡片，点「查看与编辑」，把最低金额改为 60，发送「按我修改后的参数继续查询」。社交渠道排除了 30 元的订单，金额变为 90。官网两笔 120 和 80 均保留，渠道的 60 也刚好满足条件。

如果登录失败，先确认 8000 端口对应刚启动的合成服务，再检查前端代理是否指向该端口。演示服务每次重启都会创建新项目，旧页面需要重新登录。结束时在两个终端各按一次 Ctrl+C。演示数据保存在 `.test-artifacts/analyst-browser/`，请勿提交。

要使用自己的模型和数据，请改用[正式开发入口](REFERENCE.md#运行)，按 [安全说明](../SECURITY.md) 配置密钥和权限。
