# OpsMind Desktop：当前实现与分发目标

状态：`CURRENT CODE / DISTRIBUTION TARGET` · last_verified：2026-10-10

桌面产品方向确认于 2026-09-11。Electron 宿主与受管本地服务已有实现；本文件不再把桌面壳、Chat mode 或 Data Project 写为未实施。安装器、可移植运行时和干净机器首次安装仍属 TARGET。

## 产品目标

桌面端为独立分析工作台提供持续可见的窗口，复用 Web、Runtime、数据访问和证据能力。关键节点由人确认；公司流程通过配置或扩展表达。桌面壳不复制分析业务逻辑。

## 当前实现

| 能力 | 当前代码事实 | 验证边界 |
|---|---|---|
| 宿主 | Electron 44.3.0，main/preload 与启动页面 | 有实现；未完成安装器验收 |
| 进程管理 | supervisor 检查端口/构建、启动 API 和 Next、等待健康、重试并清理本应用子进程 | Node 测试覆盖关键进程/安全分支 |
| 本地端点 | API `127.0.0.1:8001`，UI `127.0.0.1:3001` | 不复用无法确认归属的占用端口 |
| 构建 | `desktop/build-frontend.cjs` 生成独立 `.next-desktop` | 生产构建已通过，不覆盖 Web 的 `.next` |
| Runtime | 桌面启动显式设置 Harness；分析请求仍经统一 Runtime | 不等于所有请求由模型 Graph 处理 |
| 工作台 | Data Project、会话、DataSpace、知识库、设置及收入看板 | 每项目一个 Primary Source |
| 调查模式 | ChatRequest 支持 auto/ask/investigate，UI 可发起调查 | 显式调查失败不能伪装成已核验结果 |
| 窗口安全 | context isolation/sandbox 开启，Node integration 关闭；导航/外链受限 | 安全实现见 security.js，仍复用应用鉴权 |
| 单实例 | 重复启动聚焦既有窗口 | 代码存在；真实桌面完整旅程未在本次验收 |

证据：`desktop/main.js`、`preload.js`、`lib/supervisor.js`、`lib/security.js`、`test/supervisor.test.js`、`frontend/next.config.ts`、`src/runtime/factory.py`、`src/api/schemas.py`。

## 开发机入口

在已经准备好 Python `opmind`、前端和 Electron 依赖的开发机，从仓库根目录运行：

```powershell
node desktop/build-frontend.cjs
.\run_desktop.bat
```

桌面入口是源码运行方式，仍依赖本机环境；不是无需 Python/Node 的安装包。缺少依赖时启动脚本会提示诊断步骤。安装/升级依赖须遵循项目授权规则，文档清理没有执行安装。

开发验证命令：

```powershell
node --test desktop/test/*.test.js
```

上一轮 2026-10-10 验证为 10 passed，桌面前端生产构建通过。本轮仅静态核对；不把测试成功写成真实桌面启动、安装或退出清理已经全面验收。

## 后续分发目标

- 打包和签名、可移植 Python/Node 运行时、首次安装诊断及升级/卸载。
- 本地数据目录、备份/恢复和沙箱运行条件的统一说明。
- 干净机器安装、单实例、重启恢复、异常退出和端口冲突的真实桌面旅程。
- 受管数仓发布与统一提案/审核流程；普通客户端不恢复独立 Task Center。

这些事项需要独立明确实施范围；修改依赖、构建、端口、进程管理或打包方式按 AGENTS.md 的高影响变更规则处理。

## 影响与回滚

桌面宿主复用同一 Web 与 API，不建立第二套分析引擎。停止由本应用启动的服务后，可继续使用现有 Web 开发入口；保留应用数据库、分析库和任务状态，不通过删除数据回退宿主。未来安装器/数据目录迁移必须另写备份、兼容与回滚合同。
