# OpsMind Desktop：本地数据工作台 PRD 与实施方案

日期：2026-09-11

状态：用户已明确桌面端方向；本文为首版可审阅范围。新增依赖、桌面目录、构建配置、进程管理与 Chat API 扩展仍需按 AGENTS.md Level 2 批准后实施。尚未生成桌面应用或安装包。

## 1. 产品目标

用户希望像使用桌面 Agent 工作台一样管理本地数据、发起任务、观察执行并查看结果，不必手动启动两个终端、记端口或在脚本间切换。桌面端是 OpsMind 的主要个人使用入口，复用现有 Runtime 与数据安全链。

首版目标用户为已配置 OpsMind 开发环境的 Windows 本机用户。完整免 Python/Node 环境安装包是独立交付级别；如果用户选择首版即需安装包，须将后文 D3 纳入本次范围，不能以快捷方式代替。

参考的是项目侧栏、任务工作区、执行详情的交互方式，不宣称复刻 Codex 或尚未明确所指的 dsh 产品功能。

## 2. 已核对的现状

| 项目 | 当前事实 | 桌面首版需要补齐 |
| --- | --- | --- |
| 界面 | Next.js 16.2.1、React 19，已有 chat/dataspaces/settings | 桌面工作台导航和独立窗口 |
| 启动 | 两个批处理分别启动 Uvicorn 与 next dev | 一个入口、启动状态、失败恢复、受管进程退出 |
| API 代理 | next.config.ts 固定代理 localhost:8000 | 桌面模式明确管理端点，保留原 Web 默认 |
| 调查 | QueryRuntime 支持内部 mode=investigate | ChatRequest 可选 mode 与前端选择器 |
| 授权 | 登录 Token、Session owner 校验 | 复用现有授权；首版不引入免登录绕过 |
| 执行记录 | Harness SQLite State/Event/Checkpoint | 不把聊天历史冒充完整可恢复 Run；后续另接授权 inspect |
| 数据项目 | 现有 DataSpace 与 Session 挂载 | 首版复用，暂不引入新 Project 数据库表 |
| 构建 | Warehouse 内部 Python Service | 不在首版暴露未经接线的审批/发布按钮 |

证据：frontend/package.json、frontend/components/layout/AppShell.tsx、frontend/lib/api.ts、frontend/next.config.ts、src/api/schemas.py、src/api/routers/chat.py、src/runtime/factory.py、run_api.bat、run_frontend.bat、PROJECT_CONTEXT.md。

## 3. 首版用户流程

### 3.1 打开应用

双击桌面入口后先显示启动窗口，依次检查 Python 环境、前端构建、后端健康和工作台页面。首次缺少运行条件时显示缺失项、修复操作和可复制的诊断摘要，不弹出多个常驻命令窗口。

重复打开聚焦既有窗口。启动失败可重试，不叠加子进程。端口冲突显示占用信息，不杀死占用者，不擅自连接无法确认归属的服务。

### 3.2 进入项目

沿用已有登录。左侧展示数据项目和最近会话，支持创建数据项目、导入文件、进入已有会话。首版沿用 DataSpace 对象与上传 API；“打开文件夹作为项目”需要另行定义目录授权与导入语义，不能直接把任意文件系统路径交给模型。

空项目清楚提示“导入 CSV/连接数据库”。当前工作区持续显示所选项目和数据来源，切换会话后同步更新，避免用户误以为查询另一个数据库。

### 3.3 发起调查

输入框提供“普通问答 / 数据调查”。普通问答使用旧默认行为；数据调查明确传递 investigate。调查不可用时展示原因，不能悄悄转成普通问答并仍标为调查成功。

中心区展示消息与最终结果；右侧可折叠面板展示现有 agent_trace 中的阶段、调用与失败信息。能力未提供 SQL/证据详情时，不生成虚构的详情卡片。停止按钮复用 Runtime cancel。

首版重点支持上传或连接后的实际数据调查；Warehouse 自动建模、审批、发布与重启恢复另行实施。

### 3.4 结束与再次打开

窗口关闭即退出应用；有任务运行时给出“继续等待 / 停止并退出”选择，不默认转后台。退出只清理本次桌面应用创建的服务。再次启动显示既有项目与会话；在途任务只标记为中断或状态未知，不自动重新执行 SQL。

## 4. 窗口布局

- 原生标题栏：应用名、窗口最小化/最大化/关闭；首版保留原生系统行为。
- 左侧约 240px：项目、会话列表、新任务、设置。
- 中心弹性区域：任务标题、来源提示、对话与结果、输入框。
- 右侧约 320px 可折叠：调查阶段、运行状态、现有证据入口。
- 底部状态：服务启动中/就绪/失败。只在排障详情中展示端口、PID 和解释器信息。
- 支持键盘新任务、聚焦输入、折叠侧栏；沿用现有明暗主题。

## 5. 建议架构

选用 Electron 桌面宿主 + 现有 Next.js 工作台 + 现有 FastAPI/QueryRuntime。选择原因是复用现有 React 界面与 Node 工具链；这是本项目实施判断，不是通用技术优劣结论。

Electron 主进程只拥有窗口、启动管理、生命周期和少量本地操作。渲染进程经现有 HTTP/SSE 调用后端，不实现第二套 Agent。Python 后端继续拥有授权、数据访问、预算、取消与证据核验。

默认 nodeIntegration=false、contextIsolation=true、sandbox=true；preload 只暴露具体允许的操作，不暴露通用 shell/fs/IPC。限制窗口导航与弹窗；外部链接只允许明确的 http/https URL 并交系统浏览器。导出 HTML 等不可信内容不能获得宿主能力。

技术依据：[Electron 安全说明](https://www.electronjs.org/docs/latest/tutorial/security)、[进程沙箱](https://www.electronjs.org/docs/latest/tutorial/sandbox/)。桌面打包与分发是额外工程步骤，见 [Distribution Overview](https://www.electronjs.org/docs/latest/tutorial/distribution-overview)。

## 6. 具体变更范围与 Level 2 审批包

### A. 桌面宿主与生命周期

- 新增 desktop/：独立 package.json/lockfile、主进程、窄 preload、启动状态页与 Node 内置测试。
- 新增固定版本 Electron 开发依赖；安装时记录实际版本，不升级现有 Next/React/Python 依赖。
- 新增启动入口 run_desktop.bat；解释器来自显式配置或已存在的 opmind 环境，不写死个人绝对路径。
- 主进程启动后端仅监听 127.0.0.1，前端仅监听 loopback；首版使用明确约定的桌面端口，有冲突则失败，不扫描并杀进程。
- 后端关闭 reload，以子进程句柄/所属 PID 管理生命周期，Windows 后台启动隐藏控制台。优雅取消与退出超时后，只终止自己拥有的进程树。
- 保留旧启动脚本与现有用户数据位置，不迁移、清空数据，也不默认为已有后台 Web 服务拥有者。

### B. 工作台和构建接入

- 修改 frontend/next.config.ts：后端代理地址由服务端环境变量控制，默认仍兼容旧 Web。
- 构建首次需明确执行；日常桌面启动不自动下载依赖、不每次重建前端。构建缺失时给出可执行指引。
- 基于既有 AppShell/Sidebar/ChatPanel 调整桌面布局，复用已有 API；新增组件限于现有组件目录，不重排全仓库。
- 桌面子进程可显式启用现有 Harness opt-in，不修改 .env 或 Legacy 的全局默认。

### C. 调查入口

- ChatRequest 新增可选 Literal[auto, ask, investigate]，默认 auto；chat 路由透传 QueryRequest.mode。
- 前端类型、SSE 请求体与输入框同步；旧请求、旧 SSE 名称和当前授权链保留。
- 针对 Harness 未启用/缺少数据源的显式调查给出可理解的错误或不可用状态，不能用无提示的 Legacy 回退冒充新模式。
- 不增加 Run 持久化格式、数据库 Schema、免登录鉴权或 Warehouse 审批 API。

## 7. 风险与回滚

| 风险 | 处理与验收 | 回滚 |
| --- | --- | --- |
| 端口冲突/残留进程 | 单实例、拥有者跟踪、失败清理、退出测试 | 停止桌面宿主，旧脚本仍可使用 |
| 现有数据被切换 | 首版保留原数据根目录，界面可核对项目 | 不涉及迁移，不删除数据 |
| 桌面权限泄露 | 隔离渲染、允许列表 preload、导航限制 | 停用桌面宿主，Web 不受影响 |
| 新调查行为回归 | mode 默认兼容，SQL 只读链，取消和失败测试 | 选择普通问答或停用子进程 Harness opt-in |
| 桌面运行环境缺失 | 明确展示缺失项，首版不声称免环境安装 | 使用既有开发启动方式 |
| 崩溃后的任务不确定 | 不自动重放，保留日志和已有 checkpoint | 用户确认后发起新任务 |

回滚只撤回本轮桌面文件、配置与入口接线，保留先前 Harness 改动和原 PRD；不得使用整仓 reset/clean。

## 8. 实施顺序与完成标准

### D1：可打开的桌面应用

单实例窗口→环境检查→启动 FastAPI/Next→就绪→退出清理；失败可诊断。通过生命周期单测与本机打开/关闭验证。双击入口适用于本机已有环境，不称为独立安装包。

### D2：可完成工作的桌面工作台

项目/会话导航→导入合成 CSV→普通问答与调查选择→流式过程→停止→结果查看。测试复用 Runtime；重点验证请求 mode、所有权、缺少数据源和取消，避免模型费用。真实模型效果评测继续延期。

D1+D2 为推荐的首版范围。验收必须同时报告启动、实际桌面窗口、前端构建、离线后端门禁；若无法执行 GUI，明确该项未验收，不能仅凭单测宣称桌面可用。

### D3：可分发给其他用户的 Windows 安装包

独立批准范围：打包 Python 运行时和所需原生库、前端生产资源、安装/卸载、每用户数据目录、升级保留数据、签名与发布。需要在没有开发环境的干净 Windows 验证。Docker Sandbox 按功能列出前提，不能通过安装桌面壳声称系统已完全自包含。

## 9. 本次待确认

建议批准第 6 节 A+B+C 和 D1+D2：允许新增 desktop/ 与 Electron 依赖、桌面启动/进程管理、前端代理构建配置和可选 Chat mode；本次不做数据库迁移、免登录策略、全量安装包或生产发布。
