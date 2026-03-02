# OpsMind 项目目录结构

## 项目概述
OpsMind 是一个智能运营助手，基于 Python + Streamlit + PandasAI + MaxKB API 的技术栈，用于数据分析和智能查询。

**当前版本**: v0.5.0  
**最后更新**: 2026-02-27  
**项目状态**: 🚧 开发中（功能完善阶段）

---

## 当前目录结构

```
opsmind/
├── .env                              # 环境变量配置（本地使用）
├── .env.example                      # 环境变量模板
├── .gitignore                        # Git 忽略规则
├── requirements.txt                  # Python 依赖列表
├── README.md                         # 项目说明文档
├── PROJECT_STRUCTURE.md              # 本文档
│
├── src/                              # 源代码目录
│   ├── __init__.py
│   ├── main.py                       # ✅ Streamlit 应用入口
│   ├── config.py                     # ✅ 配置管理模块
│   ├── router.py                     # ✅ 三维意图识别路由器（10种逻辑模式）
│   ├── main_workflow.py              # ✅ 中枢大脑工作流
│   │
│   ├── services/                     # 业务逻辑层
│   │   ├── __init__.py               # ✅ 模块导出
│   │   ├── data_engine.py            # ✅ 数据分析引擎（重构后）
│   │   ├── knowledge_engine.py       # ✅ 知识库引擎
│   │   ├── context_manager.py        # ✅ 会话上下文管理器
│   │   ├── chart_recommender.py      # ✅ 智能图表推荐引擎
│   │   ├── interactive_charts.py     # ✅ 交互式图表生成引擎（35+种图表）
│   │   ├── data_preprocessor.py      # ✅ 数据预处理模块
│   │   └── deepseek_service.py       # ⏳ 待开发
│   │
│   ├── utils/                        # 工具函数
│   │   ├── __init__.py               # ✅ 模块导出
│   │   ├── database.py               # ✅ 数据库持久化
│   │   └── logger.py                 # ✅ 日志工具
│   │
│   └── ui/                           # UI 组件（待开发）
│       └── __init__.py
│
├── data/                             # 数据目录
│   ├── exports/                      # 导出数据
│   │   └── charts/                   # ✅ 图表输出目录
│   ├── uploads/                      # ✅ 上传文件目录
│   ├── opsmind.db                    # ✅ SQLite 数据库
│   └── test_opsmind.db               # ✅ 测试数据库
│
├── tests/                            # 测试目录（待开发）
│   └── __init__.py
│
├── docs/                             # 文档目录（待开发）
│
└── logs/                             # 日志目录（运行时生成）
```

---

## 核心模块说明

### 已完成模块

| 模块 | 文件 | 功能 | 主要类/函数 |
|------|------|------|------------|
| **配置管理** | `config.py` | 环境变量和配置管理 | `Config`, `setup_logging()` |
| **三维意图识别** | `router.py` | primary/domain/logic 三维分类 | `classify_query()`, `IntentResult` |
| **数据分析** | `data_engine.py` | AI 数据分析（重构后） | `DataEngine`, `analyze_data()` |
| **知识库** | `knowledge_engine.py` | MaxKB 知识库查询 | `MaxKBEngine`, `ask_knowledge_base()` |
| **工作流** | `main_workflow.py` | 中枢大脑协调 | `OpsMindCore`, `process_query()` |
| **上下文管理** | `context_manager.py` | 会话和上下文管理 | `ContextManager`, `SessionContext` |
| **图表推荐** | `chart_recommender.py` | 智能图表推荐 | `ChartRecommender`, `recommend_charts()` |
| **交互图表** | `interactive_charts.py` | 35+种交互式图表 | `InteractiveChartGenerator` |
| **数据预处理** | `data_preprocessor.py` | 数据清洗+衍生属性 | `DataPreprocessor`, `prepare()` |
| **数据库** | `database.py` | SQLite 持久化 | `ChatDatabase` |
| **Web UI** | `main.py` | Streamlit 应用 | ChatGPT 风格界面 |

### 待开发模块

| 模块 | 文件 | 功能 | 优先级 |
|------|------|------|--------|
| **报表服务** | `report_service.py` | 自动报表生成 | 🟡 中 |
| **DeepSeek 服务** | `deepseek_service.py` | LLM 直接调用封装 | 🟢 低 |

---

## 快速开始

### 1. 环境配置
```bash
# 复制环境变量模板
cp .env.example .env

# 编辑 .env，填入实际的 API Key
# DEEPSEEK_API_KEY=your_key
# MAXKB_API_KEY=your_key
```

### 2. 安装依赖
```bash
pip install -r requirements.txt
```

### 3. 运行应用
```bash
streamlit run src/main.py
```

---

## 环境变量说明

| 变量名 | 说明 | 默认值 |
|--------|------|--------|
| `DEEPSEEK_API_KEY` | DeepSeek API Key | - |
| `DEEPSEEK_API_BASE` | DeepSeek API 基础 URL | `https://api.deepseek.com/v1` |
| `MAXKB_API_KEY` | MaxKB API Key | - |
| `MAXKB_BASE_URL` | MaxKB 服务器地址 | `http://localhost:8080` |
| `APP_ENV` | 应用环境 | `development` |
| `LOG_LEVEL` | 日志级别 | `INFO` |
| `CHART_THEME` | 图表主题 | `plotly_white` |
| `CHART_WIDTH` | 图表宽度 | `800` |
| `CHART_HEIGHT` | 图表高度 | `600` |
| `CHART_EXPORT_FORMAT` | 图表导出格式 | `png` |
| `RECOMMEND_MAX_CHARTS` | 最大推荐图表数 | `3` |
| `RECOMMEND_MIN_SCORE` | 推荐最低分数 | `0.3` |

---

## 开发规范

- **Python 版本**: 3.8+
- **代码风格**: PEP 8
- **类型注解**: 必须使用
- **文档字符串**: 必须包含
- **异常处理**: 统一使用 try-except，记录日志
- **日志输出**: 使用 logger 模块统一管理
- **提交信息**: 遵循 Conventional Commits 规范

---

## 架构说明

### 核心工作流

```
用户输入
    │
    ▼
┌─────────────────┐
│   main.py       │  Streamlit UI
│   (Web 入口)    │
└────────┬────────┘
         │
         ▼
┌─────────────────┐
│ main_workflow   │  OpsMindCore
│ (中枢大脑)      │  协调各模块
└────────┬────────┘
         │
    ┌────┴────┐
    ▼         ▼
┌───────┐ ┌───────┐
│router │ │context│
│三维意图│ │上下文 │
└───┬───┘ └───────┘
    │
    │ primary + domain + logic
    │
┌───┴───┐
│       │
▼       ▼
┌─────┐ ┌─────┐
│ RAG │ │DATA │
│知识库│ │分析 │
└─────┘ └─────┘
```

### 数据流（v0.5.0）

```
1. 用户查询 → 三维意图识别 (primary/domain/logic)
2. RAG 查询 → MaxKB 知识库 → 返回答案
3. DATA 查询:
   a. 数据预处理 (diagnose → clean → generate_derived)
   b. LLM 判断图表类型 (注入 domain/logic 上下文)
   c. LLM 推断精确列映射 (配置驱动)
   d. 生成图表 (35+种专业图表)
4. 上下文管理 → 会话持久化 → 多轮对话支持
```

### 三维意图识别（10种逻辑模式）

```
┌─────────────────────────────────────────────────────────────┐
│                    用户查询                                  │
└─────────────────────┬───────────────────────────────────────┘
                      ▼
┌─────────────────────────────────────────────────────────────┐
│  维度1: primary (必填)                                       │
│  ├── RAG  : 知识库查询                                       │
│  └── DATA : 数据分析                                         │
├─────────────────────────────────────────────────────────────┤
│  维度2: domain (业务领域)                                    │
│  ├── FINANCE : 财务（收入/成本/利润/预算）                    │
│  ├── GROWTH  : 增长（用户/转化/留存/LTV）                     │
│  ├── HR      : 人力（员工/薪资/考勤/绩效）                    │
│  └── GOVT    : 政务（审批/办事/投诉/公共服务）                │
├─────────────────────────────────────────────────────────────┤
│  维度3: logic (分析逻辑 - 10种)                              │
│  ├── ACHIEVING    : 进度达成（实际 vs 目标）                  │
│  ├── COMPOSITION  : 结构占比（部分构成整体）                  │
│  ├── FLOW         : 流转损耗（状态转移/漏斗）                 │
│  ├── DISTRIBUTION : 分布集中（区间/离群点）                   │
│  ├── TREND        : 趋势波动（时间维度变化）                  │
│  ├── CORRELATION  : 关联对比（变量间关系）                    │
│  ├── COMPARISON   : 排名对比（横向多维比较）                  │
│  ├── GEOSPATIAL   : 地理分布（区域/省份热力）                 │
│  ├── QUALITY      : 工程质量（异常检测/帕累托）               │
│  └── PROCESS      : 流程规划（进度/时序/甘特）                │
└─────────────────────────────────────────────────────────────┘
```

### 图表分类（35+种）

```
┌─────────────────────────────────────────────────────────────┐
│                    图表类型矩阵                              │
├─────────────────────────────────────────────────────────────┤
│  通用基础图表（17种）                                        │
│  histogram / scatter / line / bar / pie / boxplot          │
│  heatmap / violin / kde / area / stacked_area / radar      │
│  pairplot / population_pyramid / percent_stacked_bar       │
│                                                              │
│  ACHIEVING 进度达成（3种）                                   │
│  kpi_card / bullet / gauge                                  │
│                                                              │
│  COMPOSITION 结构演变（4种）                                 │
│  waterfall / treemap / waffle / sunburst                    │
│                                                              │
│  FLOW 流转损耗（2种）                                        │
│  sankey / funnel                                            │
│                                                              │
│  DISTRIBUTION 分布集中（2种）                                │
│  hexbin / choropleth                                        │
│                                                              │
│  CORRELATION 关联对比（2种）                                 │
│  bubble / correlation_heatmap                               │
│                                                              │
│  COMPARISON 排名对比（2种）                                  │
│  polar_bar / mirror_bar                                     │
│                                                              │
│  TREND 趋势波动（2种）                                       │
│  candlestick / step                                         │
│                                                              │
│  QUALITY 工程质量（3种）                                     │
│  pareto / control_chart / qqplot                            │
│                                                              │
│  PROCESS 流程进度（1种）                                     │
│  gantt                                                      │
└─────────────────────────────────────────────────────────────┘
```

---

## 下一步计划

详见 README.md 中的开发进度和任务规划。
