# OpsMind Frontend

本文档更新时间：2026-03-25。

当前前端主线是一个基于 Next.js 的工作台前端，核心使用场景仍是聊天工作台。根路由 `/` 会根据登录态和 `default_home` 跳转到 `/login` 或对应工作台页面。

## 当前状态

- 已实现：会话列表、新建/切换/重命名/删除会话
- 已实现：SSE 流式聊天、工具调用状态、Agent 轨迹、图表/表格展示
- 已实现：数据文件上传、近期文件切换、宽表识别与 `melt` 配置预览
- 已实现：知识库文档上传、搜索、删除、分页列表
- 已实现：会话级数据库连接配置，支持 `MySQL` 和 `SQLite`
- 已实现：主题切换、系统状态面板、图表输出路径设置、对话导出
- 已实现：登录页、基础鉴权、统一侧边导航、工作台设置与管理设置

## 页面与结构

- `app/page.tsx`
  - 根路由负责登录态校验和默认首页跳转
- `app/login/page.tsx`
  - 邮箱密码登录页
- `app/chat/layout.tsx`
  - 聊天工作区布局
  - `xl/lg` 为推入式侧边栏
  - `md` 为抽屉式侧边栏
  - `sm(<768px)` 仅提示建议使用桌面端
- `app/chat/page.tsx`
  - 核心聊天页面
  - 负责流式消息、工作区面板、输入框和重试/停止逻辑
- `app/data-sources/page.tsx`
  - 数据文件与数据库连接管理
- `app/knowledge/page.tsx`
  - 知识库文档上传、筛选、编辑、分块查看
- `app/settings/page.tsx`
  - 个人设置、工作台设置、管理设置

## 关键模块

- `components/sidebar/Sidebar.tsx`
  - 统一侧边导航与会话列表
- `components/chat/WorkspaceToolbar.tsx`
  - 报告导出按钮，以及工具/状态工作区面板
- `components/sidebar/KnowledgeUploadZone.tsx`
  - 保留的知识库管理原型组件，当前主路径已迁到 `/knowledge`
- `components/chat/MessageInput.tsx`
  - 当前主数据上传入口
  - 近期文件、知识库快捷入口、发送/停止控制
- `components/chat/ChatPanel.tsx`
  - 历史消息与流式消息渲染
- `lib/api.ts`
  - 非流式接口封装
- `lib/useSSE.ts`
  - SSE 通信封装

## 运行方式

1. 安装依赖

```bash
cd frontend
npm install
```

2. 配置后端地址

```bash
NEXT_PUBLIC_API_BASE=http://127.0.0.1:8000
```

3. 启动开发环境

```bash
npm run dev
```

默认访问地址为 [http://localhost:3000](http://localhost:3000)。

## 当前限制

- 用户中心和权限粒度仍较粗，当前以基础登录态和管理员边界为主
- 多页面结构已经接入，但模块间的导航与日常操作体验还在继续收敛
- 没有部署配置、环境管理、发布状态等前端模块
- 移动端未完成，小屏只提供桌面提示
- 仓库内仍保留部分过渡组件，例如 `SidebarFileSection.tsx`、`FileUploadZone.tsx`，但当前主上传入口已经迁移到 `MessageInput.tsx`

## 接下来应优先做什么

1. 完善数据库接入闭环，把“连接配置”推进到“可稳定查询、可继续分析”
2. 细化登录后的用户态、权限边界和异常处理体验
3. 继续收敛聊天页与独立页面之间的职责边界
4. 完善企业知识库体验，包括组织、反馈与管理能力
5. 最后再处理部署相关前端页面
