# OpsMind - 智能运营助手 🤖

一个基于 **Python + Streamlit + PandasAI + MaxKB** 的智能运营助手系统。通过 AI 能力和知识库集成，为用户提供数据分析、文档查询、流程咨询等一站式运营支持。

**项目状态**: 🚧 开发中（功能完善阶段）

---

## 📋 目录

- [项目概述](#项目概述)
- [技术栈](#技术栈)
- [已实现功能](#已实现功能)
- [项目结构](#项目结构)
- [快速开始](#快速开始)
- [API 文档](#api-文档)
- [开发进度](#开发进度)
- [下一步计划](#下一步计划)

---

## 项目概述

OpsMind 是一个智能运营辅助系统，核心功能包括：

### 🎯 核心能力

| 功能 | 描述 | 技术方案 |
|------|------|--------|
| **意图识别** | 自动识别用户查询类型 | DeepSeek LLM |
| **知识库查询** | RAG 式的文档检索和问答 | MaxKB API |
| **数据分析** | Excel/CSV 数据分析和可视化 | PandasAI + DeepSeek |
| **图表生成** | 自动生成数据分析图表 | PandasAI |
| **多轮对话** | 支持上下文相关的对话 | Streamlit + DeepSeek |

### 💡 应用场景

- **运营查询**: "请假流程是什么？" → 从知识库返回相关规定
- **数据分析**: "统计本月各部门销售额" → 分析 Excel 数据并生成图表
- **混合查询**: 结合知识库和数据分析的综合查询
- **话术支持**: "如何应对投诉客户？" → 返回话术方案

---

## 技术栈

### 核心技术

```
Frontend:        Streamlit
Backend:         Python 3.8+
LLM:             DeepSeek API
知识库:          MaxKB API
数据分析:        PandasAI
数据处理:        Pandas + NumPy
```

### 主要依赖

| 库 | 版本 | 用途 |
|----|------|------|
| `streamlit` | 1.28.0 | Web UI 框架 |
| `pandas` | 2.0.3 | 数据处理 |
| `pandasai` | 1.3.0 | AI 数据分析 |
| `openai` | 1.3.0 | LLM API 客户端 |
| `python-dotenv` | 1.0.0 | 环境变量管理 |
| `requests` | 2.31.0 | HTTP 请求 |
| `langchain-openai` | - | LLM 集成 |

### 外部服务

- **DeepSeek API** - 智能推理和分析的 LLM 后端
- **MaxKB** - 知识库服务（私有化部署）

---

## ✅ 已实现功能

### 阶段 1: 基础架构与核心模块 ✓

#### 1. 项目初始化
- ✅ `.env` 环境变量模板
- ✅ `requirements.txt` 依赖声明
- ✅ 项目目录结构规划
- ✅ README 项目文档

#### 2. 意图识别模块 (`src/router.py`) ✓
- ✅ 使用 DeepSeek LLM 进行意图分类
- ✅ 两种意图类型: `RAG` (知识库) 和 `DATA` (数据分析)
- ✅ 精确的 prompt 设计确保输出稳定
- ✅ 完整的错误处理和日志
- ✅ 10 个测试用例验证准确性

**关键函数:**
```python
get_intent(user_query: str) -> str  # 返回 "RAG" 或 "DATA"
route_query(user_query: str) -> dict  # 完整路由信息
```

#### 3. 数据分析引擎 (`src/services/pandas_ai_service.py`) ✓
- ✅ 支持 Excel/CSV 文件读取
- ✅ 集成 PandasAI + DeepSeek 进行智能数据分析
- ✅ 智能图表生成（支持 14 种图表类型）
  - 基础图表：直方图、箱线图、热力图、折线图、条形图、散点图
  - 高级图表：饼图、堆叠条形图、分组条形图、小提琴图、核密度图、面积图、堆叠面积图、雷达图、配对图
- ✅ 智能表格生成（支持 8 种表格类型，保存为 Excel 文件）
  - 基础统计表、交叉表、透视表、分组汇总表、排序表、相关性表、对比表、趋势表
- ✅ 数据摘要获取
- ✅ 完整的错误处理和日志

**核心类:**
```python
class DataAnalysisEngine:
    def load_data(file_path) -> DataFrame
    def analyze(file_path, query) -> Dict
    def quick_analyze(df, query) -> Dict
    def get_data_summary(file_path) -> Dict
```

**便利函数:**
```python
analyze_data(file_path, query) -> Dict  # 快速分析
```

#### 4. 知识库引擎 (`src/services/knowledge_engine.py`) ✓
- ✅ MaxKB API 集成
- ✅ Bearer Token 认证
- ✅ 知识库查询和文档搜索
- ✅ 知识库列表获取
- ✅ 服务健康检查
- ✅ 完整的错误处理和日志

**核心类:**
```python
class MaxKBEngine:
    def ask_knowledge_base(query) -> Dict
    def search_documents(keyword) -> Dict
    def get_knowledge_bases() -> Dict
    def health_check() -> bool
```

**便利函数:**
```python
ask_knowledge_base(query) -> Dict
search_documents(keyword) -> Dict
```

#### 5. 模块集成
- ✅ Services 模块导出配置 (`src/services/__init__.py`)
- ✅ 统一的接口导出

---

## 📂 项目结构

```
opsmind/
├── .env                              # 环境变量配置（本地使用）
├── .gitignore                        # Git 忽略规则
├── requirements.txt                  # Python 依赖列表
├── README.md                         # 本文档
├── PROJECT_STRUCTURE.md              # 详细结构说明
│
├── src/                              # 源代码目录
│   ├── __init__.py
│   ├── main.py                       # Streamlit 应用入口
│   ├── config.py                     # 配置管理
│   ├── router.py                     # ✅ 意图识别路由器
│   │
│   ├── services/                     # 业务逻辑层
│   │   ├── __init__.py               # ✅ 模块导出
│   │   ├── pandas_ai_service.py      # ✅ 数据分析引擎
│   │   ├── knowledge_engine.py       # ✅ 知识库引擎
│   │   └── deepseek_service.py       # 待开发
│   │
│   ├── utils/                        # 工具函数
│   │   ├── __init__.py
│   │   ├── api_client.py
│   │   ├── data_processor.py
│   │   └── logger.py
│   │
│   └── ui/                           # UI 组件
│       ├── __init__.py
│       ├── sidebar.py
│       ├── pages.py
│       └── components.py
│
├── data/                             # 数据目录
│   ├── raw/                          # 原始数据
│   ├── processed/                    # 处理后的数据
│   └── exports/                      # 导出数据和图表
│       └── charts/
│
├── tests/                            # 测试目录
│   ├── __init__.py
│   ├── test_services.py
│   ├── test_utils.py
│   └── fixtures/
│
├── docs/                             # 文档目录
│   ├── API_USAGE.md
│   ├── SETUP.md
│   └── ARCHITECTURE.md
│
└── logs/                             # 日志目录（运行时生成）
```

---

## 🚀 快速开始

### 1️⃣ 前置条件

- Python 3.8+
- pip 或 conda 包管理器
- DeepSeek API Key（[获取地址](https://platform.deepseek.com)）
- MaxKB 实例及 API Key

### 2️⃣ 环境安装

```bash
# 克隆项目
git clone https://github.com/your-org/opsmind.git
cd opsmind

# 创建虚拟环境（推荐）
python -m venv venv
source venv/bin/activate  # Linux/Mac
# 或
venv\Scripts\activate  # Windows

# 安装依赖
pip install -r requirements.txt
```

### 3️⃣ 配置环境变量

复制 `.env` 文件并填入实际的 API Key：

```bash
cp .env .env.local
```

编辑 `.env.local`：

```dotenv
# DeepSeek API 配置
DEEPSEEK_API_KEY=sk-your-api-key-here
DEEPSEEK_API_BASE=https://api.deepseek.com/v1

# MaxKB API 配置
MAXKB_API_KEY=your_maxkb_api_key_here
MAXKB_BASE_URL=http://your-maxkb-server:8080

# 应用配置
APP_ENV=development
LOG_LEVEL=INFO
```

### 4️⃣ 测试核心模块

```bash
# 测试意图识别
python src/router.py

# 测试数据分析引擎
python src/services/pandas_ai_service.py

# 测试知识库引擎
python src/services/knowledge_engine.py
```

### 5️⃣ 启动应用

```bash
streamlit run src/main.py
```

访问 `http://localhost:8501` 即可使用

---

## 📚 API 文档

### 意图识别 API

#### `get_intent(user_query: str) -> str`

识别用户查询的意图类型。

**参数:**
- `user_query` (str): 用户输入的查询文本

**返回值:**
- `"RAG"`: 知识库查询类问题
- `"DATA"`: 数据分析类问题

**示例:**
```python
from src.router import get_intent

intent = get_intent("公司的请假流程是什么？")
print(intent)  # 输出: RAG

intent = get_intent("统计本月销售额")
print(intent)  # 输出: DATA
```

---

### 数据分析 API

#### `analyze_data(file_path: str, query: str) -> Dict`

分析 Excel/CSV 文件数据。

**参数:**
- `file_path` (str): 数据文件路径
- `query` (str): 分析需求

**返回值:**
```python
{
    "status": "success" | "error",
    "query": str,
    "response": str,           # 分析结果
    "data_shape": str,         # 数据形状
    "columns": List[str],      # 列名
    "charts_saved": bool,      # 图表是否已保存
    "chart_files": List[str], # 生成的图表文件列表
    "charts_path": str,       # 图表保存路径
    "tables": List[str],       # 生成的表格文件列表（新增）
    "table_types": List[str]    # 表格类型列表（新增）
}
```

**示例:**
```python
from src.services import analyze_data

result = analyze_data(
    "sales_data.xlsx",
    "对比各渠道的转化率并生成柱状图"
)

if result["status"] == "success":
    print(result["response"])
    print(f"图表: {result['chart_files']}")
    print(f"表格: {result['tables']}")  # 新增
```

#### `DataAnalysisEngine` 类

```python
from src.services import DataAnalysisEngine

engine = DataAnalysisEngine(
    save_charts=True,
    charts_path="./data/exports/charts"
)

# 加载数据
df = engine.load_data("data.xlsx")

# 获取摘要
summary = engine.get_data_summary("data.xlsx")

# 快速分析
result = engine.quick_analyze(df, "计算平均值")
```

---

### 知识库 API

#### `ask_knowledge_base(query: str) -> Dict`

向知识库提问。

**参数:**
- `query` (str): 问题文本
- `knowledge_base_id` (str, optional): 知识库 ID
- `top_k` (int): 返回结果数（默认 5）

**返回值:**
```python
{
    "status": "success" | "error",
    "query": str,
    "answer": str,             # 答案文本
    "sources": List[str],      # 来源文档
    "confidence": float,       # 置信度
    "raw_response": Dict       # 原始响应
}
```

**示例:**
```python
from src.services import ask_knowledge_base

result = ask_knowledge_base("请假流程是什么？")

if result["status"] == "success":
    print(f"答案: {result['answer']}")
    print(f"来源: {result['sources']}")
```

#### `MaxKBEngine` 类

```python
from src.services import MaxKBEngine

engine = MaxKBEngine()

# 检查服务健康状态
if engine.health_check():
    print("MaxKB 服务正常")

# 获取知识库列表
kbs = engine.get_knowledge_bases()

# 搜索文档
search = engine.search_documents("公司制度", limit=10)

# 提问
result = engine.ask_knowledge_base("如何申报费用？")
```

---

## 📊 开发进度

### 🟢 已完成 (14/18)

- ✅ **阶段 1: 基础架构** - 100%
  - [x] 项目初始化和环境配置
  - [x] 三维意图识别模块 (router.py) - primary/domain/logic
  - [x] 数据分析引擎 (pandas_ai_service.py)
  - [x] 知识库引擎 (knowledge_engine.py)
  - [x] 中枢大脑工作流 (main_workflow.py)

- ✅ **阶段 2: Streamlit UI** - 100%
  - [x] Streamlit 应用入口 (main.py)
  - [x] 侧边栏和文件上传
  - [x] ChatGPT 风格对话界面
  - [x] 状态管理和消息历史

- 🔄 **阶段 3: 功能完善** - 67%
  - [x] 会话管理和上下文保持 (context_manager.py)
  - [x] 高级数据可视化 (interactive_charts.py - 22种图表)
  - [x] 智能图表推荐 (chart_recommender.py)
  - [x] 数据预处理模块 (data_preprocessor.py) - 🆕
  - [ ] LLM 图表映射增强
  - [ ] 报表生成功能

### 🔴 待开始 (4/18)

- ⏳ **阶段 4: 生产部署** - 待开始
  - [ ] 单元测试和集成测试
  - [ ] 性能优化
  - [ ] Docker 容器化
  - [ ] CI/CD 流程

### 进度统计

```
总体进度: ████████████████████░░░░░░ 78% (14/18)

基础架构:  ██████████████████████████ 100% (5/5)
UI 开发:   ██████████████████████████ 100% (4/4)
功能完善:  █████████████████░░░░░░░░  67% (4/6)
生产部署:  ░░░░░░░░░░░░░░░░░░░░░░░░░░   0% (0/4)
```

---

## 🗓️ 下一步计划

### 本周任务 (2026.02.27 ~ 2026.03.05)

#### 任务 1: LLM 图表映射增强 (优先级: 高) 🔴
- 在图表类型判断时注入 domain/logic 上下文
- LLM 智能推断精确的列映射配置
- 支持复杂图表（桑基图、旭日图、子弹图）的精确配置
- 优化 Prompt 提高映射准确性

**实现流程**:
```
数据 → LLM判断图表类型(注入domain/logic) → LLM精确列映射 → 绘制
```

#### 任务 2: 单元测试 (优先级: 高)
- 为核心模块编写单元测试
- 测试覆盖率目标 > 80%
- 使用 pytest 框架
- 配置 CI 自动测试

### 后续规划

| 阶段 | 任务 | 预计时间 | 优先级 |
|------|------|----------|--------|
| **功能完善** | LLM 图表映射增强 | 2-3天 | 🔴 高 |
| **功能完善** | 报表生成功能 | 3-5天 | 🟡 中 |
| **生产部署** | 单元测试和集成测试 | 3-5天 | 🔴 高 |
| **生产部署** | Docker 容器化 | 2-3天 | 🔴 高 |
| **生产部署** | 性能优化 | 3-5天 | 🟡 中 |
| **生产部署** | CI/CD 流程 | 2-3天 | 🟢 低 |

### 技术债务

- [ ] 优化意图识别准确率
- [ ] 添加更多错误处理和边界情况
- [ ] 完善日志记录和监控
- [ ] 添加 API 文档

---

## 🔧 常见命令

```bash
# 运行意图识别测试
python src/router.py

# 运行数据分析演示
python src/services/pandas_ai_service.py

# 运行知识库演示
python src/services/knowledge_engine.py

# 运行中枢大脑演示
python src/main_workflow.py

# 启动 Streamlit 应用
streamlit run src/main.py

# 或使用启动脚本
# Linux/Mac:
./run.sh

# Windows:
run.bat

# 运行所有测试（完成后）
pytest tests/

# 生成依赖树
pip install pipdeptree
pipdeptree

# 更新依赖
pip install -r requirements.txt --upgrade
```

---

## 📝 开发规范

### 代码风格

- 遵循 PEP 8 规范
- 使用类型注解
- 完整的 docstring 文档

### 日志记录

```python
import logging

logger = logging.getLogger(__name__)

logger.info("信息级日志")
logger.warning("警告级日志")
logger.error("错误级日志")
```

### 错误处理

```python
try:
    # 业务逻辑
    result = some_function()
except SpecificException as e:
    logger.error(f"处理失败: {str(e)}")
    raise
except Exception as e:
    logger.error(f"未预期的错误: {str(e)}")
    raise
```

---

## 🐛 问题排查

### 常见问题

#### Q: API Key 无效
**A**: 检查 `.env` 文件是否正确配置，且 API Key 有效期未过期。

#### Q: MaxKB 连接失败
**A**: 确保 MaxKB 服务正在运行，且 `MAXKB_BASE_URL` 指向正确的服务器地址。

#### Q: 导入错误
**A**: 运行 `pip install -r requirements.txt` 重新安装所有依赖。

---

## 📞 联系方式

- **项目问题**: 提交 Issue
- **功能建议**: 提交 PR
- **技术讨论**: 加入讨论区

---

## 📄 许可证

MIT License - 详见 [LICENSE](LICENSE) 文件

---

## 🙏 致谢

感谢以下开源项目和服务：

- [Streamlit](https://streamlit.io) - Web UI 框架
- [PandasAI](https://github.com/Sinaptik-AI/pandas-ai) - AI 数据分析
- [DeepSeek](https://deepseek.com) - LLM 服务
- [MaxKB](https://maxkb.com) - 知识库平台

---

**最后更新**: 2026-02-23  
**下次更新计划**: 2026-03-01 (完成报表生成功能)
