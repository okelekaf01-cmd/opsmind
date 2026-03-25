# OpsMind Frontend

本文档更新时间：2026-03-25。

当前前端主线是一个基于 Next.js 的单页聊天工作台，而不是完整的多页面后台系统。代码入口位于 `frontend/app/chat/page.tsx`，根路由 `/` 会直接跳转到 `/chat`。

## 当前状态

- 已实现：会话列表、新建/切换/重命名/删除会话
- 已实现：SSE 流式聊天、工具调用状态、Agent 轨迹、图表/表格展示
- 已实现：数据文件上传、近期文件切换、宽表识别与 `melt` 配置预览
- 已实现：知识库文档上传、搜索、删除、分页列表
- 已实现：会话级数据库连接配置，支持 `MySQL` 和 `SQLite`
- 已实现：主题切换、系统状态面板、图表输出路径设置、对话导出
- 未实现：登录系统、用户态鉴权、正式菜单体系、部署管理界面

## 页面与结构

- `app/page.tsx`
  - 根路由重定向到 `/chat`
- `app/chat/layout.tsx`
  - 聊天工作区布局
  - `xl/lg` 为推入式侧边栏
  - `md` 为抽屉式侧边栏
  - `sm(<768px)` 仅提示建议使用桌面端
- `app/chat/page.tsx`
  - 当前唯一业务主页面
  - 负责流式消息、工作区面板、输入框和重试/停止逻辑

## 关键模块

- `components/sidebar/Sidebar.tsx`
  - 会话列表与数据库连接入口
- `components/chat/WorkspaceToolbar.tsx`
  - 知识库、工具、状态三个工作区面板
- `components/sidebar/KnowledgeUploadZone.tsx`
  - 企业知识库文档管理第一版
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

- 没有登录页、用户中心、权限控制和鉴权中间件
- 没有正式的应用级菜单或多页面信息架构
- 没有部署配置、环境管理、发布状态等前端模块
- 移动端未完成，小屏只提供桌面提示
- 仓库内仍保留部分过渡组件，例如 `SidebarFileSection.tsx`、`FileUploadZone.tsx`，但当前主上传入口已经迁移到 `MessageInput.tsx`

## 接下来应优先做什么

1. 完善数据库接入闭环，把“连接配置”推进到“可稳定查询、可继续分析”
2. 编写登录系统，建立用户、鉴权和权限基础设施
3. 设置正式菜单与导航结构，把单页工作台升级为产品化界面
4. 完善企业知识库体验，包括组织、反馈与管理能力
5. 最后再处理部署相关前端页面
