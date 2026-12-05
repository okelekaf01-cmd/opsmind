# OpsMind Frontend

状态：`CURRENT` · last_verified：2026-10-10（路由、配置和组件静态核对）

Next.js 16.2.1 + React 19.2.4 工作台，支持 Web 和 Electron 宿主。当前入口以 Data Project、指标看板和项目会话为主，完整事实见 [PROJECT_CONTEXT](../PROJECT_CONTEXT.md)，导航见 [DOCUMENTATION](../DOCUMENTATION.md)。

## 当前页面

| 路由 | 职责 |
|---|---|
| `/` | 登录态与 `default_home` 跳转 |
| `/database` | 项目列表、创建与 Primary Source 绑定 |
| `/database/[projectId]` | 默认聊天协作，按需展开共享查询/图表/看板编辑器；数据与专业工具折叠保留 |
| `/chat` | 项目会话、SSE、停止、工具轨迹、图表与 Evidence |
| `/dataspaces`、`/dataspaces/[id]` | 数据空间与 CSV/CSV ZIP 导入 |
| `/knowledge` | 文档上传、列表、检索与管理 |
| `/settings` | 用户和管理员设置 |
| `/login`、`/verify-email`、`/landing` | 登录、验证与介绍 |

`/landing` 于 2026-10-21 更新为真实产品界面展示：`components/landing/AnalysisPreview.tsx` 直接渲染正式 `AnalyticsWorkspace` 和 `Sidebar`，展示看板、字段口径、查询证据与方法重跑。`analysis-preview-data.ts` 为页面内合成数据 client，完整替代工作区的数据与操作入口，不连接模型或业务数据源；侧栏为 inert 只读预览，跳过真实加载和会话/偏好恢复。支持 9 月与 10 月各两个 14 天期间的预置案例，自定义口径或其他日期明确拒绝；操作仅保存在页面内存，刷新重置。展示视角切换保留本页已生成结果。体验入口沿用登录/工作台路由，未提供未发布安装包的下载链接；FAQ 保留单源、手动刷新、模型传输和安装分发边界。`app/landing/layout.tsx` 提供标题、描述与 Open Graph 文案。

普通客户端不再提供 `/tasks`；后台 Task 能力保留。旧 `/data-sources` 已不在当前路由中。

## 主要组件

- `components/database/AnalyticsWorkspace.tsx`：固定收入映射、确认版本、刷新、调查与方法重跑。
- `components/database/DatabaseExplorer.tsx`：来源结构与调查草稿。
- `components/sidebar/Sidebar.tsx`：项目 → 会话导航及项目菜单。
- `components/chat/MessageInput.tsx`、`ChatPanel.tsx`：输入、流式消息与停止。
- `components/visualization/ChartViewer.tsx`、`TableViewer.tsx`：产物查看与下载。
- `lib/api.ts`、`lib/useSSE.ts`：HTTP 与 SSE Adapter，业务逻辑由后端 Runtime/Service 承担。

## 本地开发

仓库已跟踪 pnpm lockfile。依赖已准备好的环境中，从 frontend 目录执行：

```powershell
pnpm dev
```

默认 UI 为 localhost:3000。`lib/api.ts` 默认使用同源 `/api`；`next.config.ts` 服务端代理的 `OPSMIND_API_ORIGIN` 默认是 `http://localhost:8000`。仅在需要浏览器直连独立 API origin 时使用 `NEXT_PUBLIC_API_BASE`。变量的客户端/服务端含义不能混用。

现有 `run_frontend.bat` 使用 npm 执行开发脚本，与 pnpm lockfile存在工具链漂移；本次没有修改启动脚本或依赖。

## 构建与验证

Web 构建使用 `pnpm build`，输出 `.next`。从仓库根目录执行 `node desktop/build-frontend.cjs` 构建桌面版本，输出 `.next-desktop`，并使用固定的 loopback API 8001 代理；不要用普通 Web 构建代替桌面构建。

2026-10-10 上一轮 TypeScript 检查与生产构建通过，TypeScript 5.0.2 低于 Next 推荐版本的既有警告仍在。package.json 没有 test、lint、typecheck 脚本；浏览器旅程使用合成数据，不代表完整前端自动化门禁或真实数据库联调。

2026-10-21 真实界面展示切片的独立 TypeScript 检查、Web 生产构建和 7 项离线 Node 测试通过。浏览器检查覆盖 1440/768/390px 布局、调查、SQL 展开、受限口径编辑后恢复、新期间重跑与视角切换后结果保留；三档页面/工作区无横向溢出。使用正式组件的暗色样式，手机收起展示侧栏并紧凑排列指标。示例时间指定 Asia/Shanghai，避免静态页面因浏览器时区不同出现水合差异。未重跑真实后台/登录 E2E。

使用 Node 24 可从 frontend 目录运行演示数据测试（不需要新增依赖或修改测试配置）：

```powershell
node --test components/landing/analysis-preview-data.test.cjs
```

测试覆盖数据/贡献对账、调查的证据边界、重跑保留旧快照、不支持输入拒绝发布、全部 client 方法的项目范围、实例与返回值隔离；执行时阻断 fetch。

首版看板只有固定收入模板，尚无任意指标/方法编排、定时监控或多源数仓产品流程。落地页小屏验收不等于完整工作台的移动端验收。

## 线上落地页发布

状态：`CURRENT` · last_verified：2026-10-21。本次发布只更新 `/landing`，线上工作台与后端保持既有版本；落地页中的当前产品演示不代表线上工作台已完成全量升级。

落地页采用独立的 Next.js 静态导出：在隔离构建目录收集该路由、根布局及其实际导入依赖，复用现有依赖，设置 `output: 'export'` 与独立 `assetPrefix: '/__opsmind_landing/<release>'`。发布内容仅包含 `landing.html`、`_next/static/` 与文件哈希清单，不包含环境文件、应用服务端产物或业务数据。Windows 的隔离构建目录应与已安装依赖位于同一盘符，避免 webpack 把跨盘绝对入口误解为相对路径。

Nginx 通过 `/etc/nginx/snippets/opsmind-landing.conf` 处理 `/landing`、`/landing/` 与独立资源路径；现有应用的 `/_next/static/`、API 与其余路由继续使用原配置。静态产物位于 `/opt/opsmind-landing/releases/<release>/`，`current` 指向当前版本。HTML 使用 `Cache-Control: no-store`，带 `X-OpsMind-Landing-Release`；版本化资源可长期缓存。客户端 RSC 导航收到 HTML 后会完整导航，已通过根首页进入新版的浏览器检查。

服务端 `/opt/opsmind-landing/backups/<release>/` 保存原配置、已部署配置、发布清单、上线及回滚脚本。回滚命令在对应服务器执行：

```bash
sudo bash /opt/opsmind-landing/backups/<release>/rollback.sh
```

回滚会校验配置未被后续发布修改，恢复原站点配置，再执行 `nginx -t` 与平滑 reload。前后端无需重启。发布脚本失败时自动恢复原配置；验收应有界重试 release 响应头并核对 HTML 哈希，避免将 reload 过渡期的旧 worker 响应误判为失败。归档路径检查须允许 tar 自带的根目录条目，同时拒绝绝对路径、上级路径与链接。

线上已验证首页进入、调查、SQL 展开、方法重跑、全部发布静态资源哈希、登录页与 `/api/health`；前后端 PID 和启动时间未变。未执行真实数据分析或完整登录 E2E。不要对仅落地页更新直接运行 `deploy.sh --update`，该脚本会更新依赖、前后端与沙箱。

修改代码前遵循本目录 [AGENTS.md](AGENTS.md) 和根目录规则。
