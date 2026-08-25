"""
交互式图表生成引擎 - 使用 Plotly
支持多种交互式图表，具备悬停、缩放、筛选等交互功能
"""

import os
import logging
import threading
from typing import Optional, List, Dict, Any, Union, Tuple
from datetime import datetime
from pathlib import Path
import pandas as pd
import numpy as np
import plotly.graph_objects as go
import plotly.express as px
from plotly.subplots import make_subplots
import plotly.io as pio

import sys
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
from src.config import Config

logger = logging.getLogger(__name__)
_PLOTLY_THEME_LOCK = threading.Lock()


class ChartTheme:
    """图表主题配置"""

    THEMES = {
        "plotly_white": {"bg": "#ffffff", "grid": "#e1e1e1", "text": "#2a3f5f"},
        "plotly_dark":  {"bg": "#111111", "grid": "#3d3d3d", "text": "#f2f2f2"},
        "ggplot2":      {"bg": "#f5f5f5", "grid": "#d0d0d0", "text": "#333333"},
        "seaborn":      {"bg": "#f8f8f8", "grid": "#cccccc", "text": "#444444"},
    }

    COLOR_PALETTES = {
        "default": px.colors.qualitative.Plotly,
        "viridis":  px.colors.sequential.Viridis,
        "plasma":   px.colors.sequential.Plasma,
        "set1":     px.colors.qualitative.Set1,
        "set2":     px.colors.qualitative.Set2,
        "pastel":   px.colors.qualitative.Pastel,
        "bold":     px.colors.qualitative.Bold,
        # OpsMind 品牌定性色板（与 OPSMIND["qualitative"] 保持一致）
        "opsmind": [
            "#2563EB", "#16A34A", "#DC2626", "#D97706", "#7C3AED",
            "#0891B2", "#DB2777", "#EA580C", "#65A30D", "#0F766E",
        ],
        # 商务专业色板（深蓝灰系）
        "business": [
            "#1E3A8A", "#2563EB", "#3B82F6", "#60A5FA",
            "#1F2937", "#374151", "#6B7280", "#9CA3AF",
            "#065F46", "#059669",
        ],
        # 深色模式高亮色板
        "dark_neon": [
            "#60A5FA", "#34D399", "#F87171", "#FBBF24",
            "#A78BFA", "#38BDF8", "#4ADE80", "#FB923C",
            "#F472B6", "#2DD4BF",
        ],
    }

    CHINESE_FONT = dict(
        family="SimHei, Microsoft YaHei, Arial",
        size=12,
    )

    # ── OpsMind 四套主题注册表 ────────────────────────────────────────────────
    # 每套主题定义：Plotly 模板、调色板、背景色、字体色
    THEME_REGISTRY: Dict[str, Dict[str, str]] = {
        "default": {
            "plotly_template": "plotly_white",
            "color_scale":    "opsmind",
            "paper_bgcolor":  "#FFFFFF",
            "plot_bgcolor":   "#F8F9FB",
            "font_color":     "#1F2937",
        },
        "business": {
            "plotly_template": "plotly_white",
            "color_scale":    "business",
            "paper_bgcolor":  "#FFFFFF",
            "plot_bgcolor":   "#F9FAFB",
            "font_color":     "#111827",
        },
        "dark": {
            "plotly_template": "plotly_dark",
            "color_scale":    "dark_neon",
            "paper_bgcolor":  "#111827",
            "plot_bgcolor":   "#1F2937",
            "font_color":     "#F9FAFB",
        },
        "colorful": {
            "plotly_template": "plotly_white",
            "color_scale":    "bold",
            "paper_bgcolor":  "#FFFFFF",
            "plot_bgcolor":   "#FAFAFA",
            "font_color":     "#111827",
        },
    }

    # ── OpsMind 品牌色板 ───────────────────────────────────────────────────────
    OPSMIND = {
        # 语义色
        "primary":  "#2563EB",   # 主蓝 — 基准/实际值
        "success":  "#16A34A",   # 绿   — 达成/正增长
        "danger":   "#DC2626",   # 红   — 未达成/负增长/预警
        "warning":  "#D97706",   # 琥珀 — 警告/中等
        "neutral":  "#6B7280",   # 灰   — 目标线/参考
        "accent":   "#7C3AED",   # 紫   — 强调
        # 定性色列表（10色）
        "qualitative": [
            "#2563EB", "#16A34A", "#DC2626", "#D97706", "#7C3AED",
            "#0891B2", "#DB2777", "#EA580C", "#65A30D", "#0F766E",
        ],
        # 顺序色（浅→深蓝）
        "sequential": [
            "#DBEAFE", "#BFDBFE", "#93C5FD", "#60A5FA",
            "#3B82F6", "#2563EB", "#1D4ED8", "#1E3A8A",
        ],
        # 发散色（红→白→蓝），用于相关性热力图
        "diverging": [
            "#DC2626", "#F87171", "#FCA5A5", "#F9FAFB",
            "#93C5FD", "#3B82F6", "#1D4ED8",
        ],
        # 瀑布图专用
        "waterfall_pos":   "#16A34A",
        "waterfall_neg":   "#DC2626",
        "waterfall_total": "#2563EB",
        # 仪表盘区间色（差/中/好）
        "gauge_low":  "#FEE2E2",
        "gauge_mid":  "#FEF9C3",
        "gauge_high": "#DCFCE7",
        # 地图色
        "choropleth_scale": "Blues",
    }


class InteractiveChartGenerator:
    """
    交互式图表生成器（OpsMind 专业版）

    覆盖通用分析与专业业务场景的多种图表类型，
    包含趋势、分布、对比、结构、流转、质量、流程等类别。

    具体支持的图表类型与字段规范，以 `CHART_RENDER_SPEC`
    和各 `create_*()` 方法为准。

    中枢调度函数：
    - recommend_and_draw(df, intent) → 根据 LogicPattern 自动选图并绘制
    """

    # ── 图表渲染规范（Render Spec） ──────────────────────────────────────────────
    # 字段名与各 create_*() 方法的 kwargs 完全对齐，LLM 直接输出此结构作为绘图参数。
    # required: 必填字段（缺失则 skip）；optional: 可省略字段；
    # one_of: population_pyramid 专用，二选一格式组。
    CHART_RENDER_SPEC: Dict[str, Any] = {
        "histogram": {
            "cond": "≥1 数值列",
            "required": {"col": "str : 分布分析的数值列名"},
            "optional": {"color_col": "str|null : 分组显示的分类列名"},
        },
        "scatter": {
            "cond": "≥2 不同数值列",
            "required": {
                "x_col": "str : X轴数值列名",
                "y_col": "str : Y轴数值列名（须与x_col不同）",
            },
            "optional": {
                "color_col": "str|null : 颜色分组列名",
                "size_col":  "str|null : 大小映射数值列名",
            },
        },
        "line": {
            "note": "展示数值随时间（或有序序列）的变化趋势。x_col 必须是时间/序列维度（年份、日期等），y_cols 是要观察趋势的数值指标；若数据为长表（含分类列如省份），用 color_col 指定分类列，每个类别画一条线。",
            "cond": "≥1 数值列",
            "required": {"y_cols": "list[str] : Y轴数值列数组（宽表：1-3个各列分别绘线；长表搭配color_col时只填1个值列）"},
            "optional": {
                "x_col":     "str|null : 时间/顺序列名（如年份、日期），null=用行索引",
                "color_col": "str|null : 分组列名（长表格式）—— 该列的每个唯一值绘一条折线（如省份、产品线）",
            },
        },
        "bar": {
            "note": "对比不同类别的数值大小。x_col 取分类维度（部门、产品、地区等），y_col 取要对比的数值指标，agg_func 决定多行同类别时的聚合方式。",
            "cond": "≥1 分类列 + ≥1 数值列",
            "required": {
                "x_col":    "str : X轴分类列名",
                "y_col":    "str : Y轴数值列名",
                "agg_func": 'str : 聚合方式 "sum"|"mean"|"count"',
            },
            "optional": {},
        },
        "pie": {
            "note": "展示各类别的占比构成，适合类别数≤8。names_col 取分类标签列，values_col 取对应的数值（扇形面积代表占比）。",
            "cond": "≥1 分类列 + ≥1 数值列",
            "required": {
                "names_col":  "str : 饼图标签分类列名",
                "values_col": "str : 饼图面积数值列名",
            },
            "optional": {},
        },
        "boxplot": {
            "note": "展示数值分布的五数摘要（最小值/Q1/中位数/Q3/最大值）及离群点。y_col 取目标数值列；若想按类别对比分布，x_col 取分类列。",
            "cond": "≥1 数值列",
            "required": {"y_col": "str : Y轴数值列名"},
            "optional": {"x_col": "str|null : X轴分组列名（按类别对比分布时填写）"},
        },
        "heatmap": {
            "note": "展示多个数值列之间的两两相关程度（相关系数矩阵）。numeric_cols 选≥2个数值列，颜色深浅代表相关强度。",
            "cond": "≥2 数值列",
            "required": {"numeric_cols": "list[str] : 相关性分析数值列数组（≥2个）"},
            "optional": {},
        },
        "violin": {
            "note": "类似箱线图但同时展示概率密度分布形态，适合对比多组数据的分布差异。y_col 取数值列，x_col 可选分类列进行分组对比。",
            "cond": "≥1 数值列",
            "required": {"y_col": "str : Y轴数值列名"},
            "optional": {"x_col": "str|null : X轴分组列名（按类别对比分布时填写）"},
        },
        "kde": {
            "note": "展示一个或多个数值列的连续概率密度曲线，反映数据集中趋势和分布形态。cols 选1-3个数值列。",
            "cond": "≥1 数值列",
            "required": {"cols": "list[str] : 核密度分析数值列数组（1-3个）"},
            "optional": {},
        },
        "stacked_bar": {
            "note": "展示各主类别中子类别的数值构成（每根柱子分段堆叠）。x_col 取主分类维度，color_col 取子分类维度（须与x_col不同），y_col 取数值列。",
            "cond": "≥2 分类列 + ≥1 数值列",
            "required": {
                "x_col":     "str : X轴主分类列名",
                "y_col":     "str : 数值列名",
                "color_col": "str : 堆叠分组列名（须与x_col不同）",
            },
            "optional": {"agg_func": 'str : 聚合方式 "sum"|"mean"|"count"，默认sum'},
        },
        "grouped_bar": {
            "note": "在每个主类别旁并列展示多个子分组的数值，便于横向对比。x_col 取主类别，color_col 取分组列（须与x_col不同），y_col 取数值列。",
            "cond": "≥2 分类列 + ≥1 数值列",
            "required": {
                "x_col":     "str : X轴主分类列名",
                "y_col":     "str : 数值列名",
                "color_col": "str : 分组列名（须与x_col不同）",
            },
            "optional": {},
        },
        "area": {
            "note": "展示数值随时间的趋势变化，填充面积强调量级感。x_col 必须是时间维度（年份、日期），若数据为长表（如省份/年份/值），用 color_col 指定分类列，y_cols 只填1个值列。",
            "cond": "≥1 数值列",
            "required": {"y_cols": "list[str] : Y轴数值列数组（宽表1-3个各列一条线；长表搭配color_col时只填1个值列）"},
            "optional": {
                "x_col":     "str|null : 时间/顺序列名（如年份、日期），null=用行索引",
                "color_col": "str|null : 分组列名（长表格式）—— 该列每个唯一值绘一条面积（如省份、产品线）",
            },
        },
        "stacked_area": {
            "note": "展示多个类别的数值随时间的累积演变，可同时看出总量变化与各类别贡献。x_col 必须是时间维度，color_col 区分各类别（如省份），y_cols 只填1个数值指标（长表格式）。",
            "cond": "宽表≥2数值列，或长表(x_col + color_col + 1个值列)",
            "required": {"y_cols": "list[str] : Y轴数值列数组（宽表≥2个；长表搭配color_col时只填1个值列）"},
            "optional": {
                "x_col":     "str|null : 时间/顺序列名（如年份、日期），null=用行索引",
                "color_col": "str|null : 分组列名（长表格式）—— 该列每个唯一值绘一条堆叠面积（如省份）",
            },
        },
        "radar": {
            "cond": "≥3 数值列",
            "required": {"numeric_cols": "list[str] : 雷达轴数值列数组（3-6个）"},
            "optional": {"group_col": "str|null : 分组列名"},
        },
        "pairplot": {
            "cond": "≥2 数值列",
            "required": {"numeric_cols": "list[str] : 配对分析数值列数组（2-4个）"},
            "optional": {"color_col": "str|null : 颜色分组列名"},
        },
        "population_pyramid": {
            "cond": "宽表(≥2数值列+分类列) 或 长表(含2值的分类列+数值列)",
            "required": {"category_col": "str : 年龄段/类别列（Y轴）"},
            "one_of": [
                {
                    "note": "【长表格式，优先选用】",
                    "group_col": "str : 分组列（如性别，恰好含2个值）",
                    "value_col": "str : 人口/数量列",
                },
                {
                    "note": "【宽表格式，备选】",
                    "left_col":  "str : 左侧分组数值列（如男性）",
                    "right_col": "str : 右侧分组数值列（如女性，须与left_col不同）",
                },
            ],
            "optional": {
                "left_label":  "str|null : 左侧显示标签（非列名，可选）",
                "right_label": "str|null : 右侧显示标签（非列名，可选）",
            },
        },
        "percent_stacked_bar": {
            "cond": "≥2 分类列 + ≥1 数值列",
            "required": {
                "x_col":     "str : X轴主分类列名",
                "y_col":     "str : 数值列名",
                "color_col": "str : 堆叠分组列名（须与x_col不同）",
                "agg_func":  'str : 聚合方式 "sum"|"mean"|"count"',
            },
            "optional": {},
        },
        "bullet": {
            "cond": "≥2 数值列 + ≥1 分类列",
            "required": {
                "category_col": "str : 指标/类别列名",
                "actual_col":   "str : 实际值列名",
                "target_col":   "str : 目标值列名",
            },
            "optional": {},
        },
        "gauge": {
            "cond": "≥1 数值列",
            "required": {"value_col": "str : 实际值/进度列名"},
            "optional": {
                "target_col":   "str|null : 目标值列名",
                "category_col": "str|null : 分面分组列名（≤6类）",
            },
        },
        "waterfall": {
            "cond": "≥1 分类列 + ≥1 数值列",
            "required": {
                "category_col": "str : 各节点名称列（X轴）",
                "value_col":    "str : 增减数值列",
            },
            "optional": {"measure_col": 'str|null : 类型列（列值为 relative|total|absolute）'},
        },
        "sunburst": {
            "cond": "≥2 分类列 + ≥1 数值列",
            "required": {
                "path_cols": "list[str] : 层级路径列数组（从外到内，≥2个）",
                "value_col": "str : 扇区面积数值列名",
            },
            "optional": {},
        },
        "sankey": {
            "cond": "≥2 分类列 + ≥1 数值列",
            "required": {
                "source_col": "str : 来源节点列名",
                "target_col": "str : 目标节点列名（须与source_col不同）",
                "value_col":  "str : 流量数值列名",
            },
            "optional": {},
        },
        "funnel": {
            "cond": "≥1 分类列 + ≥1 数值列",
            "required": {
                "stage_col": "str : 阶段/步骤列名",
                "value_col": "str : 各阶段数量列名",
            },
            "optional": {"group_col": "str|null : 分组列名"},
        },
        "choropleth": {
            "cond": "含省份名称的分类列 + ≥1 数值列",
            "required": {
                "province_col": "str : 省份/地区名称列（值应为中文省名）",
                "value_col":    "str : 地图颜色数值列名",
            },
            "optional": {},
        },
        "correlation_heatmap": {
            "cond": "≥2 数值列",
            "required": {
                "numeric_cols": "list[str] : 相关性分析数值列数组（≥2个）",
                "method":       'str : 相关系数方法 "pearson"|"spearman"|"kendall"',
            },
            "optional": {},
        },
        # ── TREND 新增 ────────────────────────────────────────────────────────
        "candlestick": {
            "cond": "含日期列 + open/high/low/close 四列数值",
            "required": {
                "date_col":  "str : 日期/时间列名",
                "open_col":  "str : 开盘价列名",
                "high_col":  "str : 最高价列名",
                "low_col":   "str : 最低价列名",
                "close_col": "str : 收盘价列名",
            },
            "optional": {},
        },
        "step": {
            "cond": "≥1 数值列",
            "required": {"y_cols": "list[str] : Y轴数值列数组（1-3个）"},
            "optional": {"x_col": "str|null : 时间/顺序列名，null=用行索引"},
        },
        # ── COMPOSITION 新增 ──────────────────────────────────────────────────
        "treemap": {
            "cond": "≥1 分类列 + ≥1 数值列",
            "required": {
                "path_cols": "list[str] : 层级路径列数组（从外到内，≥1个）",
                "value_col": "str : 矩形面积数值列名",
            },
            "optional": {"color_col": "str|null : 颜色映射列名"},
        },
        "waffle": {
            "cond": "≥1 分类列 + ≥1 数值列",
            "required": {
                "category_col": "str : 分类标签列名",
                "value_col":    "str : 各类别数值列名",
            },
            "optional": {"agg_func": 'str : 聚合方式 "sum"|"mean"|"count"'},
        },
        # ── CORRELATION 新增 ──────────────────────────────────────────────────
        "bubble": {
            "cond": "≥3 数值列",
            "required": {
                "x_col":    "str : X轴数值列名",
                "y_col":    "str : Y轴数值列名（须与x_col不同）",
                "size_col": "str : 气泡大小数值列名（须与x_col/y_col不同）",
            },
            "optional": {"color_col": "str|null : 颜色分组列名"},
        },
        "hexbin": {
            "cond": "≥2 数值列",
            "required": {
                "x_col": "str : X轴数值列名",
                "y_col": "str : Y轴数值列名（须与x_col不同）",
            },
            "optional": {"gridsize": "int|null : 六边形网格尺寸，默认20"},
        },
        # ── COMPARISON 新增 ───────────────────────────────────────────────────
        "polar_bar": {
            "cond": "≥1 分类列 + ≥1 数值列",
            "required": {
                "category_col": "str : 角度轴分类列名",
                "value_col":    "str : 半径数值列名",
            },
            "optional": {"agg_func": 'str : 聚合方式 "sum"|"mean"|"count"'},
        },
        "mirror_bar": {
            "cond": "≥1 分类列 + ≥2 数值列",
            "required": {
                "category_col": "str : Y轴类别列名",
                "left_col":     "str : 左侧数值列名",
                "right_col":    "str : 右侧数值列名（须与left_col不同）",
            },
            "optional": {
                "left_label":  "str|null : 左侧图例标签（非列名）",
                "right_label": "str|null : 右侧图例标签（非列名）",
            },
        },
        # ── ACHIEVING 新增 ────────────────────────────────────────────────────
        "kpi_card": {
            "cond": "≥1 数值列",
            "required": {"value_col": "str : 当前值列名"},
            "optional": {
                "target_col":   "str|null : 目标值列名",
                "category_col": "str|null : 指标名称/分类列名（≤8类）",
                "label":        "str|null : 自定义指标标题（非列名）",
            },
        },
        # ── QUALITY 新增 ──────────────────────────────────────────────────────
        "pareto": {
            "cond": "≥1 分类列 + ≥1 数值列",
            "required": {
                "category_col": "str : X轴分类列名（缺陷/原因类别）",
                "value_col":    "str : 频次/数量数值列名",
            },
            "optional": {"agg_func": 'str : 聚合方式 "sum"|"mean"|"count"'},
        },
        "control_chart": {
            "cond": "≥1 数值列",
            "required": {"value_col": "str : 质量特征数值列名"},
            "optional": {
                "x_col":    "str|null : X轴时间/顺序列名",
                "group_col": "str|null : 分组列名（用于分层控制图）",
                "sigma":    "int|null : 控制限倍数，默认3（非列名）",
            },
        },
        "qqplot": {
            "cond": "≥1 数值列",
            "required": {"value_col": "str : 检验正态分布的数值列名"},
            "optional": {"group_col": "str|null : 分组列名（多组对比）"},
        },
        # ── PROCESS 新增 ──────────────────────────────────────────────────────
        "gantt": {
            "cond": "含任务名称列 + 开始/结束日期列",
            "required": {
                "task_col":  "str : 任务名称列名",
                "start_col": "str : 开始日期列名",
                "end_col":   "str : 结束日期列名",
            },
            "optional": {"group_col": "str|null : 分组/负责人列名"},
        },
    }

    def __init__(self,
                 theme: str = None,
                 width: int = None,
                 height: int = None,
                 color_scale: str = None,
                 export_format: str = None,
                 export_path: str = "./data/exports/charts"):
        """
        初始化交互式图表生成器
        
        Args:
            theme: 图表主题
            width: 图表宽度
            height: 图表高度
            color_scale: 颜色方案
            export_format: 导出格式 (png/svg/html)
            export_path: 导出路径
        """
        theme_name = theme or Config.CHART_THEME
        # 如果是 OpsMind 命名主题（"default"/"business"/"dark"/"colorful"），
        # 从 THEME_REGISTRY 解析；否则当作 Plotly template 名并退化到 default 配色
        if theme_name in ChartTheme.THEME_REGISTRY:
            self._theme_config = ChartTheme.THEME_REGISTRY[theme_name]
        else:
            self._theme_config = dict(ChartTheme.THEME_REGISTRY["default"],
                                      plotly_template=theme_name or "plotly_white")
        self.theme = self._theme_config["plotly_template"]
        self.width = width or Config.CHART_WIDTH
        self.height = height or Config.CHART_HEIGHT
        self.color_scale = color_scale or self._theme_config["color_scale"]
        self.export_format = export_format or Config.CHART_EXPORT_FORMAT
        self.export_path = export_path

        Path(self.export_path).mkdir(parents=True, exist_ok=True)

        self._setup_theme()

        logger.info(f"交互式图表生成器初始化完成，主题: {theme_name}")
    
    def _setup_theme(self):
        """设置 Plotly 主题"""
        with _PLOTLY_THEME_LOCK:
            pio.templates.default = self.theme
            template = pio.templates[self.theme] if self.theme in pio.templates else pio.templates["plotly_white"]
            template.layout.font = ChartTheme.CHINESE_FONT
            template.layout.title.font = ChartTheme.CHINESE_FONT
            template.layout.xaxis.title.font = ChartTheme.CHINESE_FONT
            template.layout.yaxis.title.font = ChartTheme.CHINESE_FONT
    
    def _get_colors(self, n: int) -> List[str]:
        """获取颜色列表"""
        palette = ChartTheme.COLOR_PALETTES.get(self.color_scale.lower(), ChartTheme.COLOR_PALETTES["default"])
        if len(palette) >= n:
            return palette[:n]
        return [palette[i % len(palette)] for i in range(n)]
    
    def _apply_common_layout(self, fig: go.Figure, title: str) -> go.Figure:
        """应用通用布局设置"""
        tc = self._theme_config
        font_color = tc.get("font_color", "#1F2937")
        fig.update_layout(
            title=dict(text=title, font={**ChartTheme.CHINESE_FONT, "color": font_color}, x=0.5),
            # 不设 width，让 responsive=True 填满容器；height 保留作初始渲染提示
            height=self.height,
            autosize=True,
            hovermode="closest",
            dragmode="zoom",
            paper_bgcolor=tc.get("paper_bgcolor", "#FFFFFF"),
            plot_bgcolor=tc.get("plot_bgcolor", "#F8F9FB"),
            font=dict(**ChartTheme.CHINESE_FONT, color=font_color),
        )
        return fig
    
    def create_histogram(self,
                         df: pd.DataFrame,
                         col: str,
                         color_col: Optional[str] = None,
                         bins: int = 20,
                         title: Optional[str] = None) -> go.Figure:
        """
        创建交互式直方图
        
        Args:
            df: 数据框
            col: 数值列名
            color_col: 分组列名（可选）
            bins: 分箱数量
            title: 图表标题
        
        Returns:
            Plotly Figure 对象
        """
        try:
            if color_col and color_col in df.columns:
                categories = df[color_col].dropna().unique()[:10]
                colors = self._get_colors(len(categories))
                
                fig = go.Figure()
                for i, cat in enumerate(categories):
                    data = df[df[color_col] == cat][col].dropna()
                    fig.add_trace(go.Histogram(
                        x=data,
                        name=str(cat),
                        marker_color=colors[i],
                        opacity=0.7,
                        nbinsx=bins,
                    ))
                
                fig.update_layout(barmode='overlay')
                title = title or f"{col} 分布直方图 (按 {color_col} 分组)"
            else:
                fig = go.Figure()
                fig.add_trace(go.Histogram(
                    x=df[col].dropna(),
                    name=col,
                    marker_color=self._get_colors(1)[0],
                    nbinsx=bins,
                ))
                title = title or f"{col} 分布直方图"
            
            fig.update_layout(
                xaxis_title=col,
                yaxis_title="频数",
                bargap=0.05,
            )
            
            self._apply_common_layout(fig, title)
            logger.info(f"创建直方图: {col}")
            return fig
        
        except Exception as e:
            logger.error(f"创建直方图失败: {str(e)}")
            raise
    
    def create_scatter(self,
                       df: pd.DataFrame,
                       x_col: str,
                       y_col: str,
                       color_col: Optional[str] = None,
                       size_col: Optional[str] = None,
                       title: Optional[str] = None) -> go.Figure:
        """
        创建交互式散点图
        
        Args:
            df: 数据框
            x_col: X 轴列名
            y_col: Y 轴列名
            color_col: 颜色分组列名
            size_col: 大小映射列名
            title: 图表标题
        
        Returns:
            Plotly Figure 对象
        """
        try:
            plot_df = df[[x_col, y_col] + ([color_col] if color_col else []) + ([size_col] if size_col else [])].dropna()
            
            if color_col:
                title = title or f"{x_col} vs {y_col} (按 {color_col} 着色)"
            else:
                title = title or f"{x_col} vs {y_col}"
            
            fig = px.scatter(
                plot_df,
                x=x_col,
                y=y_col,
                color=color_col,
                size=size_col,
                color_discrete_sequence=self._get_colors(10),
                hover_data=[x_col, y_col] + ([color_col] if color_col else []),
            )
            
            fig.update_traces(
                marker=dict(line=dict(width=0.5, color='white')),
                selector=dict(mode='markers')
            )
            
            fig.update_layout(
                xaxis_title=x_col,
                yaxis_title=y_col,
            )
            
            self._apply_common_layout(fig, title)
            logger.info(f"创建散点图: {x_col} vs {y_col}")
            return fig
        
        except Exception as e:
            logger.error(f"创建散点图失败: {str(e)}")
            raise
    
    def create_line(self,
                    df: pd.DataFrame,
                    x_col: Optional[str] = None,
                    y_cols: Optional[List[str]] = None,
                    color_col: Optional[str] = None,
                    title: Optional[str] = None) -> go.Figure:
        """
        创建交互式折线图

        支持两种数据格式：
        - 长表（推荐）：x_col=年份, y_cols=["销售额"], color_col=省份 → 每个省份一条折线
        - 宽表：y_cols=["省份A", "省份B", ...], x_col=年份 → 每列一条折线

        Args:
            df: 数据框
            x_col: X 轴列名（时间/顺序列，如年份、日期）
            y_cols: Y 轴数值列列表
            color_col: 分组列名（长表格式，该列每个唯一值绘一条线，如省份）
            title: 图表标题
        """
        try:
            if y_cols is None:
                y_cols = df.select_dtypes(include=["number"]).columns.tolist()[:3]

            title = title or "趋势折线图"

            # ── 长表模式：color_col 存在时按分组列拆分，每组一条线 ────────────
            if color_col and color_col in df.columns:
                y_col  = y_cols[0] if y_cols else df.select_dtypes(include="number").columns[0]
                x_data = x_col if x_col and x_col in df.columns else None
                fig = px.line(
                    df, x=x_data, y=y_col, color=color_col,
                    markers=True,
                    color_discrete_sequence=ChartTheme.OPSMIND["qualitative"],
                )
                fig.update_traces(line=dict(width=2), marker=dict(size=6))
                fig.update_layout(
                    xaxis_title=x_col or "索引",
                    yaxis_title=y_col,
                    legend=dict(orientation="h", yanchor="bottom", y=1.02,
                                xanchor="right", x=1),
                )
                self._apply_common_layout(fig, title)
                logger.info(f"创建折线图（长表模式）: x={x_col}, y={y_col}, color={color_col}")
                return fig

            # ── 宽表模式：y_cols 中每列各绘一条线 ───────────────────────────
            fig = go.Figure()
            colors = self._get_colors(len(y_cols))
            x_data = df[x_col] if x_col and x_col in df.columns else df.index

            for i, col in enumerate(y_cols):
                if col not in df.columns:
                    continue
                fig.add_trace(go.Scatter(
                    x=x_data,
                    y=df[col],
                    mode="lines+markers",
                    name=col,
                    line=dict(color=colors[i], width=2),
                    marker=dict(size=6),
                    hovertemplate=f"{col}: %{{y}}<br>{x_col or '索引'}: %{{x}}<extra></extra>",
                ))

            fig.update_layout(
                xaxis_title=x_col or "索引",
                yaxis_title="数值",
                legend=dict(orientation="h", yanchor="bottom", y=1.02,
                            xanchor="right", x=1),
            )
            self._apply_common_layout(fig, title)
            logger.info(f"创建折线图（宽表模式）: y_cols={y_cols}")
            return fig

        except Exception as e:
            logger.error(f"创建折线图失败: {str(e)}")
            raise
    
    def create_bar(self,
                   df: pd.DataFrame,
                   x_col: str,
                   y_col: str,
                   orientation: str = "v",
                   agg_func: str = "mean",
                   title: Optional[str] = None) -> go.Figure:
        """
        创建交互式条形图
        
        Args:
            df: 数据框
            x_col: X 轴列名（分类）
            y_col: Y 轴列名（数值）
            orientation: 方向 (v=垂直, h=水平)
            agg_func: 聚合函数 (mean/sum/count)
            title: 图表标题
        
        Returns:
            Plotly Figure 对象
        """
        try:
            agg_funcs = {
                "mean": "mean",
                "sum": "sum",
                "count": "count",
            }
            
            grouped = df.groupby(x_col)[y_col].agg(agg_funcs.get(agg_func, "mean")).reset_index()
            grouped.columns = [x_col, y_col]
            grouped = grouped.sort_values(y_col, ascending=(orientation == "h"))
            
            colors = self._get_colors(len(grouped))
            
            if orientation == "h":
                fig = go.Figure(go.Bar(
                    y=grouped[x_col],
                    x=grouped[y_col],
                    orientation='h',
                    marker_color=colors,
                    text=grouped[y_col].round(2),
                    textposition='auto',
                ))
                fig.update_layout(yaxis_title=x_col, xaxis_title=y_col)
            else:
                fig = go.Figure(go.Bar(
                    x=grouped[x_col],
                    y=grouped[y_col],
                    marker_color=colors,
                    text=grouped[y_col].round(2),
                    textposition='auto',
                ))
                fig.update_layout(xaxis_title=x_col, yaxis_title=y_col)
            
            title = title or f"{x_col} vs {y_col} ({agg_func})"
            
            self._apply_common_layout(fig, title)
            logger.info(f"创建条形图: {x_col} vs {y_col}")
            return fig
        
        except Exception as e:
            logger.error(f"创建条形图失败: {str(e)}")
            raise
    
    def create_pie(self,
                   df: pd.DataFrame,
                   names_col: str,
                   values_col: str,
                   title: Optional[str] = None) -> go.Figure:
        """
        创建交互式饼图
        
        Args:
            df: 数据框
            names_col: 分类列名
            values_col: 数值列名
            title: 图表标题
        
        Returns:
            Plotly Figure 对象
        """
        try:
            grouped = df.groupby(names_col)[values_col].sum().reset_index()
            
            colors = self._get_colors(len(grouped))
            
            fig = go.Figure(go.Pie(
                labels=grouped[names_col],
                values=grouped[values_col],
                marker_colors=colors,
                textinfo='label+percent',
                hoverinfo='label+value+percent',
                hole=0.0,
            ))
            
            title = title or f"{names_col} 占比分布"
            
            fig.update_layout(
                showlegend=True,
                legend=dict(orientation="h", yanchor="bottom", y=-0.2),
            )
            
            self._apply_common_layout(fig, title)
            logger.info(f"创建饼图: {names_col}")
            return fig
        
        except Exception as e:
            logger.error(f"创建饼图失败: {str(e)}")
            raise
    
    def create_boxplot(self,
                       df: pd.DataFrame,
                       y_col: str,
                       x_col: Optional[str] = None,
                       title: Optional[str] = None) -> go.Figure:
        """
        创建交互式箱线图
        
        Args:
            df: 数据框
            y_col: Y 轴列名（数值）
            x_col: X 轴列名（分组，可选）
            title: 图表标题
        
        Returns:
            Plotly Figure 对象
        """
        try:
            if x_col and x_col in df.columns:
                categories = df[x_col].dropna().unique()[:10]
                colors = self._get_colors(len(categories))
                
                fig = go.Figure()
                for i, cat in enumerate(categories):
                    data = df[df[x_col] == cat][y_col].dropna()
                    fig.add_trace(go.Box(
                        y=data,
                        name=str(cat),
                        marker_color=colors[i],
                        boxmean='sd',
                    ))
                
                title = title or f"{y_col} 箱线图 (按 {x_col} 分组)"
                fig.update_layout(xaxis_title=x_col)
            else:
                fig = go.Figure(go.Box(
                    y=df[y_col].dropna(),
                    name=y_col,
                    marker_color=self._get_colors(1)[0],
                    boxmean='sd',
                ))
                title = title or f"{y_col} 箱线图"
            
            fig.update_layout(yaxis_title=y_col)
            
            self._apply_common_layout(fig, title)
            logger.info(f"创建箱线图: {y_col}")
            return fig
        
        except Exception as e:
            logger.error(f"创建箱线图失败: {str(e)}")
            raise
    
    def create_heatmap(self,
                       df: pd.DataFrame,
                       numeric_cols: Optional[List[str]] = None,
                       title: Optional[str] = None) -> go.Figure:
        """
        创建交互式热力图
        
        Args:
            df: 数据框
            numeric_cols: 数值列列表（可选，默认所有数值列）
            title: 图表标题
        
        Returns:
            Plotly Figure 对象
        """
        try:
            if numeric_cols is None:
                numeric_cols = df.select_dtypes(include=['number']).columns.tolist()
            
            corr_matrix = df[numeric_cols].corr()
            
            fig = go.Figure(go.Heatmap(
                z=corr_matrix.values,
                x=corr_matrix.columns,
                y=corr_matrix.index,
                colorscale=self.color_scale,
                zmid=0,
                text=[[f'{v:.2f}' for v in row] for row in corr_matrix.values],
                texttemplate='%{text}',
                textfont={"size": 10},
                hoverongaps=False,
            ))
            
            title = title or "相关性热力图"
            
            fig.update_layout(
                xaxis=dict(tickangle=45),
                yaxis=dict(tickangle=0),
            )
            
            self._apply_common_layout(fig, title)
            logger.info(f"创建热力图: {len(numeric_cols)} 列")
            return fig
        
        except Exception as e:
            logger.error(f"创建热力图失败: {str(e)}")
            raise
    
    def create_violin(self,
                      df: pd.DataFrame,
                      y_col: str,
                      x_col: Optional[str] = None,
                      title: Optional[str] = None) -> go.Figure:
        """
        创建交互式小提琴图
        
        Args:
            df: 数据框
            y_col: Y 轴列名（数值）
            x_col: X 轴列名（分组，可选）
            title: 图表标题
        
        Returns:
            Plotly Figure 对象
        """
        try:
            if x_col and x_col in df.columns:
                plot_df = df[[x_col, y_col]].dropna()
                title = title or f"{y_col} 小提琴图 (按 {x_col} 分组)"
            else:
                plot_df = df[[y_col]].copy()
                plot_df['_group'] = y_col
                x_col = '_group'
                title = title or f"{y_col} 小提琴图"
            
            fig = px.violin(
                plot_df,
                x=x_col if x_col in plot_df.columns else None,
                y=y_col,
                box=True,
                points="all",
                color=x_col if x_col in plot_df.columns and x_col != '_group' else None,
                color_discrete_sequence=self._get_colors(10),
            )
            
            fig.update_layout(
                yaxis_title=y_col,
                xaxis_title=x_col if x_col != '_group' else "",
            )
            
            self._apply_common_layout(fig, title)
            logger.info(f"创建小提琴图: {y_col}")
            return fig
        
        except Exception as e:
            logger.error(f"创建小提琴图失败: {str(e)}")
            raise
    
    def create_kde(self,
                   df: pd.DataFrame,
                   cols: Optional[List[str]] = None,
                   title: Optional[str] = None) -> go.Figure:
        """
        创建交互式核密度图
        
        Args:
            df: 数据框
            cols: 数值列列表
            title: 图表标题
        
        Returns:
            Plotly Figure 对象
        """
        try:
            from scipy import stats
            
            if cols is None:
                cols = df.select_dtypes(include=['number']).columns.tolist()[:3]
            
            fig = go.Figure()
            colors = self._get_colors(len(cols))
            
            for i, col in enumerate(cols):
                data = df[col].dropna()
                if len(data) > 1:
                    kde = stats.gaussian_kde(data)
                    x_range = np.linspace(data.min(), data.max(), 200)
                    y_kde = kde(x_range)
                    
                    fig.add_trace(go.Scatter(
                        x=x_range,
                        y=y_kde,
                        mode='lines',
                        name=col,
                        line=dict(color=colors[i], width=2),
                        fill='tozeroy',
                        opacity=0.5,
                    ))
            
            title = title or "核密度估计图"
            
            fig.update_layout(
                xaxis_title="数值",
                yaxis_title="密度",
                legend=dict(orientation="h", yanchor="bottom", y=1.02),
            )
            
            self._apply_common_layout(fig, title)
            logger.info(f"创建核密度图: {cols}")
            return fig
        
        except Exception as e:
            logger.error(f"创建核密度图失败: {str(e)}")
            raise
    
    def create_stacked_bar(self,
                           df: pd.DataFrame,
                           x_col: str,
                            y_col: str,
                           color_col: str,
                           agg_func: str = "sum",
                           title: Optional[str] = None) -> go.Figure:
        """
        创建交互式堆叠条形图
        
        Args:
            df: 数据框
            x_col: X 轴列名
            y_col: Y 轴列名（数值）
            color_col: 颜色分组列名
            agg_func: 聚合函数
            title: 图表标题
        
        Returns:
            Plotly Figure 对象
        """
        try:
            agg_funcs = {"mean": "mean", "sum": "sum", "count": "count"}
            grouped = df.groupby([x_col, color_col])[y_col].agg(agg_funcs.get(agg_func, "sum")).reset_index()
            
            categories = grouped[color_col].unique()
            colors = self._get_colors(len(categories))
            
            fig = go.Figure()
            
            for i, cat in enumerate(categories):
                cat_data = grouped[grouped[color_col] == cat]
                fig.add_trace(go.Bar(
                    x=cat_data[x_col],
                    y=cat_data[y_col],
                    name=str(cat),
                    marker_color=colors[i],
                ))
            
            fig.update_layout(
                barmode='stack',
                xaxis_title=x_col,
                yaxis_title=y_col,
            )
            
            title = title or f"{x_col} vs {y_col} 堆叠条形图"
            
            self._apply_common_layout(fig, title)
            logger.info(f"创建堆叠条形图: {x_col}, {color_col}")
            return fig
        
        except Exception as e:
            logger.error(f"创建堆叠条形图失败: {str(e)}")
            raise
    
    def create_grouped_bar(self,
                           df: pd.DataFrame,
                           x_col: str,
                           y_col: str,
                           color_col: str,
                           agg_func: str = "mean",
                           title: Optional[str] = None) -> go.Figure:
        """
        创建交互式分组条形图
        
        Args:
            df: 数据框
            x_col: X 轴列名
            y_col: Y 轴列名（数值）
            color_col: 颜色分组列名
            agg_func: 聚合函数
            title: 图表标题
        
        Returns:
            Plotly Figure 对象
        """
        try:
            agg_funcs = {"mean": "mean", "sum": "sum", "count": "count"}
            grouped = df.groupby([x_col, color_col])[y_col].agg(agg_funcs.get(agg_func, "mean")).reset_index()
            
            categories = grouped[color_col].unique()
            colors = self._get_colors(len(categories))
            
            fig = go.Figure()
            
            for i, cat in enumerate(categories):
                cat_data = grouped[grouped[color_col] == cat]
                fig.add_trace(go.Bar(
                    x=cat_data[x_col],
                    y=cat_data[y_col],
                    name=str(cat),
                    marker_color=colors[i],
                ))
            
            fig.update_layout(
                barmode='group',
                xaxis_title=x_col,
                yaxis_title=y_col,
            )
            
            title = title or f"{x_col} vs {y_col} 分组条形图"
            
            self._apply_common_layout(fig, title)
            logger.info(f"创建分组条形图: {x_col}, {color_col}")
            return fig
        
        except Exception as e:
            logger.error(f"创建分组条形图失败: {str(e)}")
            raise
    
    def create_area(self,
                    df: pd.DataFrame,
                    x_col: Optional[str] = None,
                    y_cols: Optional[List[str]] = None,
                    color_col: Optional[str] = None,
                    title: Optional[str] = None) -> go.Figure:
        """
        创建交互式面积图

        支持两种数据格式：
        - 宽表：y_cols 填多个数值列，每列一条面积线
        - 长表：y_cols 填1个值列 + color_col 填分组列，每个分组值一条面积线

        Args:
            df: 数据框
            x_col: X 轴列名（时间/顺序列）
            y_cols: Y 轴列名列表
            color_col: 分组列名（长表格式）
            title: 图表标题

        Returns:
            Plotly Figure 对象
        """
        try:
            if y_cols is None:
                y_cols = df.select_dtypes(include=['number']).columns.tolist()[:3]

            fig = go.Figure()

            # 长表格式：color_col 有效且只有 1 个值列
            if color_col and color_col in df.columns and len(y_cols) == 1:
                value_col = y_cols[0]
                groups = df[color_col].dropna().unique()
                colors = self._get_colors(len(groups))
                for i, grp in enumerate(groups):
                    sub = df[df[color_col] == grp].sort_values(x_col) if x_col and x_col in df.columns else df[df[color_col] == grp]
                    x_data = sub[x_col] if x_col and x_col in sub.columns else sub.index
                    fig.add_trace(go.Scatter(
                        x=x_data,
                        y=sub[value_col],
                        mode='lines',
                        name=str(grp),
                        line=dict(color=colors[i], width=2),
                        fill='tozeroy',
                        opacity=0.6,
                    ))
            else:
                # 宽表格式
                colors = self._get_colors(len(y_cols))
                x_data = df[x_col] if x_col and x_col in df.columns else df.index
                for i, col in enumerate(y_cols):
                    fig.add_trace(go.Scatter(
                        x=x_data,
                        y=df[col],
                        mode='lines',
                        name=col,
                        line=dict(color=colors[i], width=2),
                        fill='tozeroy',
                        opacity=0.6,
                    ))

            title = title or "面积图"

            fig.update_layout(
                xaxis_title=x_col if x_col else "索引",
                yaxis_title="数值",
                legend=dict(orientation="h", yanchor="bottom", y=1.02),
            )

            self._apply_common_layout(fig, title)
            logger.info(f"创建面积图: y_cols={y_cols}, color_col={color_col}")
            return fig

        except Exception as e:
            logger.error(f"创建面积图失败: {str(e)}")
            raise
    
    def create_stacked_area(self,
                            df: pd.DataFrame,
                            x_col: Optional[str] = None,
                            y_cols: Optional[List[str]] = None,
                            color_col: Optional[str] = None,
                            title: Optional[str] = None) -> go.Figure:
        """
        创建交互式堆叠面积图

        支持两种数据格式：
        - 宽表：y_cols 填≥2个数值列，每列一条堆叠面积
        - 长表：y_cols 填1个值列 + color_col 填分组列，每个分组值一条堆叠面积

        Args:
            df: 数据框
            x_col: X 轴列名（时间/顺序列）
            y_cols: Y 轴列名列表
            color_col: 分组列名（长表格式）
            title: 图表标题

        Returns:
            Plotly Figure 对象
        """
        try:
            if y_cols is None:
                y_cols = df.select_dtypes(include=['number']).columns.tolist()[:4]

            fig = go.Figure()

            # 长表格式：color_col 有效且只有 1 个值列
            if color_col and color_col in df.columns and len(y_cols) == 1:
                value_col = y_cols[0]
                groups = df[color_col].dropna().unique()
                colors = self._get_colors(len(groups))
                for i, grp in enumerate(groups):
                    sub = df[df[color_col] == grp].sort_values(x_col) if x_col and x_col in df.columns else df[df[color_col] == grp]
                    x_data = sub[x_col] if x_col and x_col in sub.columns else sub.index
                    fig.add_trace(go.Scatter(
                        x=x_data,
                        y=sub[value_col],
                        mode='lines',
                        name=str(grp),
                        line=dict(color=colors[i], width=2),
                        stackgroup='one',
                    ))
            else:
                # 宽表格式
                colors = self._get_colors(len(y_cols))
                x_data = df[x_col] if x_col and x_col in df.columns else df.index
                for i, col in enumerate(y_cols):
                    fig.add_trace(go.Scatter(
                        x=x_data,
                        y=df[col],
                        mode='lines',
                        name=col,
                        line=dict(color=colors[i], width=2),
                        stackgroup='one',
                    ))

            title = title or "堆叠面积图"

            fig.update_layout(
                xaxis_title=x_col if x_col else "索引",
                yaxis_title="累积数值",
                legend=dict(orientation="h", yanchor="bottom", y=1.02),
            )

            self._apply_common_layout(fig, title)
            logger.info(f"创建堆叠面积图: y_cols={y_cols}, color_col={color_col}")
            return fig

        except Exception as e:
            logger.error(f"创建堆叠面积图失败: {str(e)}")
            raise
    
    def create_radar(self,
                     df: pd.DataFrame,
                     numeric_cols: Optional[List[str]] = None,
                     group_col: Optional[str] = None,
                     title: Optional[str] = None) -> go.Figure:
        """
        创建交互式雷达图
        
        Args:
            df: 数据框
            numeric_cols: 数值列列表
            group_col: 分组列名（可选）
            title: 图表标题
        
        Returns:
            Plotly Figure 对象
        """
        try:
            if numeric_cols is None:
                numeric_cols = df.select_dtypes(include=['number']).columns.tolist()[:6]
            
            df_normalized = df[numeric_cols].copy()
            for col in numeric_cols:
                col_min, col_max = df[col].min(), df[col].max()
                if col_max != col_min:
                    df_normalized[col] = (df[col] - col_min) / (col_max - col_min)
                else:
                    df_normalized[col] = 1
            
            fig = go.Figure()
            
            if group_col and group_col in df.columns:
                groups = df[group_col].dropna().unique()[:5]
                colors = self._get_colors(len(groups))
                
                for i, grp in enumerate(groups):
                    grp_data = df_normalized[df[group_col] == grp].mean()
                    fig.add_trace(go.Scatterpolar(
                        r=grp_data.values.tolist() + [grp_data.values[0]],
                        theta=numeric_cols + [numeric_cols[0]],
                        fill='toself',
                        name=str(grp),
                        line=dict(color=colors[i]),
                        opacity=0.6,
                    ))
            else:
                for idx in range(min(5, len(df))):
                    row_data = df_normalized.iloc[idx]
                    fig.add_trace(go.Scatterpolar(
                        r=row_data.values.tolist() + [row_data.values[0]],
                        theta=numeric_cols + [numeric_cols[0]],
                        fill='toself',
                        name=f'行 {idx+1}',
                        opacity=0.6,
                    ))
            
            title = title or "雷达图"
            
            fig.update_layout(
                polar=dict(
                    radialaxis=dict(visible=True, range=[0, 1])
                ),
                showlegend=True,
            )
            
            self._apply_common_layout(fig, title)
            logger.info(f"创建雷达图: {numeric_cols}")
            return fig
        
        except Exception as e:
            logger.error(f"创建雷达图失败: {str(e)}")
            raise
    
    def create_pairplot(self,
                        df: pd.DataFrame,
                        numeric_cols: Optional[List[str]] = None,
                        color_col: Optional[str] = None,
                        title: Optional[str] = None) -> go.Figure:
        """
        创建交互式配对图（散点矩阵）
        
        Args:
            df: 数据框
            numeric_cols: 数值列列表
            color_col: 颜色分组列名
            title: 图表标题
        
        Returns:
            Plotly Figure 对象
        """
        try:
            if numeric_cols is None:
                numeric_cols = df.select_dtypes(include=['number']).columns.tolist()[:4]
            
            n_cols = len(numeric_cols)
            
            fig = make_subplots(
                rows=n_cols,
                cols=n_cols,
                subplot_titles=[f"{numeric_cols[i]} vs {numeric_cols[j]}" for i in range(n_cols) for j in range(n_cols)],
                horizontal_spacing=0.05,
                vertical_spacing=0.05,
            )
            
            colors = self._get_colors(10)
            
            for i in range(n_cols):
                for j in range(n_cols):
                    if i == j:
                        fig.add_trace(go.Histogram(
                            x=df[numeric_cols[i]].dropna(),
                            marker_color=colors[0],
                            showlegend=False,
                        ), row=i+1, col=j+1)
                    else:
                        if color_col and color_col in df.columns:
                            for k, cat in enumerate(df[color_col].dropna().unique()[:5]):
                                cat_df = df[df[color_col] == cat]
                                fig.add_trace(go.Scatter(
                                    x=cat_df[numeric_cols[j]],
                                    y=cat_df[numeric_cols[i]],
                                    mode='markers',
                                    marker=dict(color=colors[k], size=4),
                                    name=str(cat),
                                    showlegend=(i == 0 and j == 1),
                                    legendgroup=str(cat),
                                ), row=i+1, col=j+1)
                        else:
                            fig.add_trace(go.Scatter(
                                x=df[numeric_cols[j]],
                                y=df[numeric_cols[i]],
                                mode='markers',
                                marker=dict(color=colors[0], size=4),
                                showlegend=False,
                            ), row=i+1, col=j+1)
            
            title = title or "配对图矩阵"
            
            fig.update_layout(
                height=self.height * n_cols // 2,
                width=self.width * n_cols // 2,
            )
            
            self._apply_common_layout(fig, title)
            logger.info(f"创建配对图: {numeric_cols}")
            return fig
        
        except Exception as e:
            logger.error(f"创建配对图失败: {str(e)}")
            raise
    
    def create_population_pyramid(self,
                                  df: pd.DataFrame,
                                  category_col: str,
                                  left_col: Optional[str] = None,
                                  right_col: Optional[str] = None,
                                  left_label: Optional[str] = None,
                                  right_label: Optional[str] = None,
                                  title: Optional[str] = None,
                                  group_col: Optional[str] = None,
                                  value_col: Optional[str] = None) -> go.Figure:
        """
        创建专业交互式人口金字塔图（Back-to-back Horizontal Bar Chart）

        核心逻辑：将左侧分组（通常男性）的数值取负使条形向左延伸，右侧保持正值向右延伸。
        X 轴使用占总人口的百分比，左右对称；负数标签格式化为正数显示。

        支持两种数据格式：
        - 宽表（Wide format）：每个分组独立一列
          - category_col: 年龄段列（Y 轴）
          - left_col:     左侧分组数值列（如男性人数）
          - right_col:    右侧分组数值列（如女性人数）
        - 长表（Long format）：分组值在同一列
          - category_col: 年龄段列（Y 轴）
          - group_col:    分组列（如"性别"，恰好含 2 个值）
          - value_col:    人口/数量列

        Hover 显示：百分比 + 原始数值

        Args:
            df: 数据框
            category_col: Y 轴类别列（如年龄段）
            left_col:     【宽表】左侧数值列（如男性人数）
            right_col:    【宽表】右侧数值列（如女性人数）
            left_label:   左侧标签（可选，默认使用列名/分组值）
            right_label:  右侧标签（可选，默认使用列名/分组值）
            title:        图表标题
            group_col:    【长表】分组列（如"性别"，含恰好2个值）
            value_col:    【长表】数量列

        Returns:
            Plotly Figure 对象
        """
        try:
            # ── 长表转宽表 ─────────────────────────────────────────────────────
            if group_col and value_col and group_col in df.columns and value_col in df.columns:
                unique_groups = df[group_col].dropna().unique()
                if len(unique_groups) < 2:
                    raise ValueError(f"group_col '{group_col}' 需要恰好 2 个唯一值，实际: {unique_groups}")

                # 智能识别左侧（男性）分组：按惯例男性在左
                male_kws = {'男', '男性', 'male', 'm', 'man', 'men', '男生', 'boy', 'boys'}
                left_group, right_group = None, None
                for g in unique_groups[:2]:
                    if str(g).strip().lower() in male_kws:
                        left_group = g
                    else:
                        right_group = g
                # 若未识别到男性关键词，默认第一个在左
                if left_group is None:
                    left_group, right_group = unique_groups[0], unique_groups[1]
                elif right_group is None:
                    right_group = next(g for g in unique_groups[:2] if g != left_group)

                # pivot：以 category_col 为行，group_col 各值为列
                pivot = (
                    df.groupby([category_col, group_col])[value_col]
                    .sum()
                    .unstack(fill_value=0)
                    .reset_index()
                )
                # 保证列名是字符串（unstack 后列名继承 group_col 的值类型）
                pivot.columns = [str(c) for c in pivot.columns]

                df = pivot
                left_col  = str(left_group)
                right_col = str(right_group)
                left_label  = left_label  or str(left_group)
                right_label = right_label or str(right_group)

            # ── 宽表格式校验 ───────────────────────────────────────────────────
            if not left_col or not right_col:
                raise ValueError(
                    "population_pyramid 需要提供：\n"
                    "  宽表：left_col + right_col\n"
                    "  长表：group_col + value_col"
                )
            if left_col not in df.columns or right_col not in df.columns:
                raise ValueError(f"列不存在于数据中: left_col='{left_col}', right_col='{right_col}'")

            left_label  = left_label  or left_col
            right_label = right_label or right_col

            # ── 聚合并排序（年龄段从小到大，图表底部最年轻）────────────────────
            grouped = df.groupby(category_col)[[left_col, right_col]].sum().reset_index()
            try:
                grouped = grouped.sort_values(category_col).reset_index(drop=True)
            except TypeError:
                pass  # 无法排序（如混合类型）时保留原序

            # 计算占总人口百分比（总人口 = 左侧合计 + 右侧合计）
            total_pop = grouped[left_col].sum() + grouped[right_col].sum()
            if total_pop == 0:
                total_pop = 1  # 防除零
            left_pct = grouped[left_col] / total_pop * 100
            right_pct = grouped[right_col] / total_pop * 100

            max_pct = max(left_pct.max(), right_pct.max())
            x_range = max_pct * 1.2  # 两侧对称留白

            # 固定颜色：左侧蓝色（男性惯例），右侧粉红（女性惯例）
            left_color = '#4C72B0'
            right_color = '#DD8452'

            fig = go.Figure()

            # 左侧条形（取负值向左延伸）
            fig.add_trace(go.Bar(
                y=grouped[category_col],
                x=-left_pct,
                name=left_label,
                orientation='h',
                marker_color=left_color,
                marker_line=dict(width=0),
                customdata=np.column_stack([left_pct, grouped[left_col]]),
                hovertemplate=(
                    f'<b>{left_label}</b><br>'
                    f'{category_col}: %{{y}}<br>'
                    '占比: %{customdata[0]:.2f}%<br>'
                    '人数: %{customdata[1]:,.0f}<extra></extra>'
                ),
            ))

            # 右侧条形（正值向右延伸）
            fig.add_trace(go.Bar(
                y=grouped[category_col],
                x=right_pct,
                name=right_label,
                orientation='h',
                marker_color=right_color,
                marker_line=dict(width=0),
                customdata=np.column_stack([right_pct, grouped[right_col]]),
                hovertemplate=(
                    f'<b>{right_label}</b><br>'
                    f'{category_col}: %{{y}}<br>'
                    '占比: %{customdata[0]:.2f}%<br>'
                    '人数: %{customdata[1]:,.0f}<extra></extra>'
                ),
            ))

            # 生成对称的 X 轴刻度（显示绝对百分比，不显示负号）
            n_ticks = 5
            tick_step = x_range / n_ticks
            tick_vals = []
            tick_texts = []
            
            # 添加负方向刻度
            for i in range(n_ticks, 0, -1):
                val = -tick_step * i
                tick_vals.append(val)
                tick_texts.append(f'{abs(val):.1f}%')
            
            # 添加0刻度
            tick_vals.append(0)
            tick_texts.append('0%')
            
            # 添加正方向刻度
            for i in range(1, n_ticks + 1):
                val = tick_step * i
                tick_vals.append(val)
                tick_texts.append(f'{val:.1f}%')

            # 先应用通用布局
            title = title or f'{left_label} / {right_label} 人口金字塔'
            self._apply_common_layout(fig, title)
            
            # 再应用人口金字塔特定布局（会覆盖通用布局中的冲突设置）
            fig.update_layout(
                barmode='overlay',
                xaxis=dict(
                    title='占总人口百分比 (%)',
                    tickvals=tick_vals,
                    ticktext=tick_texts,
                    range=[-x_range, x_range],
                    zeroline=True,
                    zerolinecolor='#333333',
                    zerolinewidth=2,
                    gridcolor='rgba(200,200,200,0.4)',
                ),
                yaxis=dict(
                    title=category_col,
                    tickfont=dict(size=12),
                ),
                legend=dict(
                    orientation='h',
                    yanchor='bottom',
                    y=1.02,
                    xanchor='center',
                    x=0.5,
                ),
                bargap=0.15,
                plot_bgcolor='rgba(248,248,248,1)',
            )
            
            logger.info(f'创建人口金字塔图: {category_col}, {left_col} vs {right_col}')
            return fig

        except Exception as e:
            logger.error(f'创建人口金字塔图失败: {str(e)}')
            raise

    def create_percent_stacked_bar(self,
                                   df: pd.DataFrame,
                                   x_col: str,
                                   y_col: str,
                                   color_col: str,
                                   agg_func: str = "sum",
                                   title: Optional[str] = None) -> go.Figure:
        """
        创建百分比堆叠柱状图

        Args:
            df: 数据框
            x_col: X 轴分类列
            y_col: 数值列
            color_col: 颜色分组列
            agg_func: 聚合函数 (sum/mean/count)
            title: 图表标题

        Returns:
            Plotly Figure 对象
        """
        try:
            agg_funcs = {"mean": "mean", "sum": "sum", "count": "count"}
            grouped = df.groupby([x_col, color_col])[y_col].agg(
                agg_funcs.get(agg_func, "sum")
            ).reset_index()

            pivot = grouped.pivot(index=x_col, columns=color_col, values=y_col).fillna(0)
            row_totals = pivot.sum(axis=1)
            percent = pivot.div(row_totals, axis=0) * 100

            categories = pivot.columns.tolist()
            colors = self._get_colors(len(categories))

            fig = go.Figure()

            for i, cat in enumerate(categories):
                raw_vals = pivot[cat].values
                pct_vals = percent[cat].values
                fig.add_trace(go.Bar(
                    x=pivot.index,
                    y=pct_vals,
                    name=str(cat),
                    marker_color=colors[i],
                    customdata=raw_vals,
                    texttemplate='%{y:.1f}%',
                    textposition='inside',
                    hovertemplate=(
                        f'{color_col}: {cat}<br>'
                        f'{x_col}: %{{x}}<br>'
                        '百分比: %{y:.1f}%<br>'
                        f'原始值: %{{customdata:,.2f}}<extra></extra>'
                    ),
                ))

            fig.update_layout(
                barmode='stack',
                xaxis_title=x_col,
                yaxis=dict(title='百分比 (%)', range=[0, 100]),
                legend=dict(orientation='h', yanchor='bottom', y=1.02),
            )

            title = title or f'{x_col} vs {y_col} 百分比堆叠图'
            self._apply_common_layout(fig, title)
            logger.info(f'创建百分比堆叠柱状图: {x_col}, {color_col}')
            return fig

        except Exception as e:
            logger.error(f'创建百分比堆叠柱状图失败: {str(e)}')
            raise

    # ══════════════════════════════════════════════════════════════════════════
    # ACHIEVING — 进度与达成
    # ══════════════════════════════════════════════════════════════════════════

    def create_bullet(
        self,
        df: pd.DataFrame,
        category_col: str,
        actual_col: str,
        target_col: str,
        ranges: Optional[List[float]] = None,
        range_labels: Optional[List[str]] = None,
        title: Optional[str] = None,
    ) -> go.Figure:
        """
        子弹图 (Bullet Graph) — 实际值 vs 目标值 + 背景预警区间

        Args:
            df: 数据框
            category_col: 类别列（Y 轴，每行一个指标/部门）
            actual_col:   实际值列
            target_col:   目标值列
            ranges:       背景区间右边界列表（升序），例如 [60, 80, 100]
                          若为 None，自动按目标值的 60%/80%/100% 生成
            range_labels: 区间标签，长度 = len(ranges)，默认 ["差","中","好"]
            title:        图表标题
        """
        try:
            OP = ChartTheme.OPSMIND
            cats      = df[category_col].tolist()
            actuals   = pd.to_numeric(df[actual_col], errors='coerce').tolist()
            targets   = pd.to_numeric(df[target_col], errors='coerce').tolist()

            fig = go.Figure()
            zone_colors = [OP["danger"], OP["warning"], OP["gauge_high"]]
            zone_labels = range_labels or ["差", "中", "好"]

            for i, (cat, actual, target) in enumerate(zip(cats, actuals, targets)):
                if actual is None or np.isnan(actual):
                    continue
                if target is None or np.isnan(target):
                    target = actual * 1.2

                # 自动生成区间边界（以目标值为基准）
                auto_ranges = ranges or [
                    round(target * 0.60, 2),
                    round(target * 0.80, 2),
                    round(target * 1.00, 2),
                ]
                # 区间背景（左→右叠加）
                prev = 0.0
                for j, boundary in enumerate(auto_ranges):
                    color = zone_colors[j % len(zone_colors)]
                    lbl   = zone_labels[j] if j < len(zone_labels) else ""
                    fig.add_trace(go.Bar(
                        y=[cat], x=[boundary - prev], base=prev,
                        orientation='h',
                        marker=dict(color=color, opacity=0.25),
                        name=lbl,
                        legendgroup=lbl,
                        showlegend=(i == 0),
                        hovertemplate=f"{lbl}: {prev:.1f}–{boundary:.1f}<extra></extra>",
                    ))
                    prev = boundary

                # 实际值条（窄条，覆盖在区间上）
                fig.add_trace(go.Bar(
                    y=[cat], x=[actual],
                    orientation='h',
                    marker=dict(color=OP["primary"], opacity=0.9),
                    width=0.35,
                    name="实际值",
                    legendgroup="实际值",
                    showlegend=(i == 0),
                    hovertemplate=f"实际值: {actual:,.2f}<extra></extra>",
                ))

                # 目标值竖线标记
                fig.add_trace(go.Scatter(
                    y=[cat], x=[target],
                    mode="markers",
                    marker=dict(
                        symbol="line-ns", size=22,
                        line=dict(width=3, color="#111111"),
                    ),
                    name="目标值",
                    legendgroup="目标值",
                    showlegend=(i == 0),
                    hovertemplate=f"目标值: {target:,.2f}<extra></extra>",
                ))

            fig.update_layout(
                barmode="overlay",
                xaxis_title=actual_col,
                yaxis=dict(autorange="reversed"),
                legend=dict(orientation="h", yanchor="bottom", y=1.02),
                bargap=0.3,
            )
            title = title or f"{actual_col} vs {target_col} 达成情况"
            self._apply_common_layout(fig, title)
            logger.info(f"创建子弹图: {category_col}")
            return fig

        except Exception as e:
            logger.error(f"创建子弹图失败: {e}")
            raise

    def create_gauge(
        self,
        df: pd.DataFrame,
        value_col: str,
        target_col: Optional[str] = None,
        category_col: Optional[str] = None,
        agg_func: str = "mean",
        title: Optional[str] = None,
    ) -> go.Figure:
        """
        仪表盘 (Gauge) — 进度/完成率展示

        若 category_col 提供，则每个类别一个子仪表盘（最多 6 个）。
        否则，对 value_col 取 agg_func 聚合后展示单个仪表盘。

        Args:
            df:           数据框
            value_col:    数值列（实际值）
            target_col:   目标值列（可选；若无则 max 为满量程）
            category_col: 分组列（可选；若有则分面展示）
            agg_func:     聚合函数 sum/mean/max（无 category_col 时生效）
            title:        图表标题
        """
        try:
            OP = ChartTheme.OPSMIND
            agg_map = {"sum": "sum", "mean": "mean", "max": "max", "min": "min"}
            agg = agg_map.get(agg_func, "mean")

            def _make_indicator(value: float, target: float, name: str, row: int, col: int):
                max_val = max(target * 1.1, value * 1.1, 1)
                pct     = value / target * 100 if target else 0
                bar_color = (OP["success"] if pct >= 80
                             else OP["warning"] if pct >= 60
                             else OP["danger"])
                return go.Indicator(
                    mode="gauge+number+delta",
                    value=value,
                    title=dict(text=name, font=dict(size=13)),
                    delta=dict(
                        reference=target,
                        valueformat=".1f",
                        increasing=dict(color=OP["success"]),
                        decreasing=dict(color=OP["danger"]),
                    ),
                    gauge=dict(
                        axis=dict(range=[0, max_val], tickformat=".0f"),
                        bar=dict(color=bar_color),
                        steps=[
                            dict(range=[0, target * 0.60], color=OP["gauge_low"]),
                            dict(range=[target * 0.60, target * 0.80], color=OP["gauge_mid"]),
                            dict(range=[target * 0.80, max_val], color=OP["gauge_high"]),
                        ],
                        threshold=dict(
                            line=dict(color=OP["neutral"], width=4),
                            thickness=0.75,
                            value=target,
                        ),
                    ),
                    domain=dict(row=row, column=col),
                )

            if category_col and category_col in df.columns:
                categories = df[category_col].dropna().unique()[:6]
                n = len(categories)
                cols_n = min(n, 3)
                rows_n = (n + cols_n - 1) // cols_n
                specs = [[{"type": "indicator"}] * cols_n for _ in range(rows_n)]
                fig = make_subplots(rows=rows_n, cols=cols_n, specs=specs)

                for idx, cat in enumerate(categories):
                    sub = df[df[category_col] == cat]
                    val = float(getattr(sub[value_col].dropna(), agg)())
                    tgt = float(getattr(sub[target_col].dropna(), agg)()) if target_col and target_col in df.columns else val * 1.2
                    r, c = divmod(idx, cols_n)
                    ind = _make_indicator(val, tgt, str(cat), r, c)
                    fig.add_trace(ind, row=r + 1, col=c + 1)
            else:
                val = float(getattr(df[value_col].dropna(), agg)())
                tgt = float(getattr(df[target_col].dropna(), agg)()) if target_col and target_col in df.columns else val * 1.2
                fig = go.Figure()
                fig.add_trace(_make_indicator(val, tgt, value_col, 0, 0))

            title = title or f"{value_col} 完成情况仪表盘"
            self._apply_common_layout(fig, title)
            logger.info(f"创建仪表盘: {value_col}")
            return fig

        except Exception as e:
            logger.error(f"创建仪表盘失败: {e}")
            raise

    # ══════════════════════════════════════════════════════════════════════════
    # COMPOSITION — 结构与演变
    # ══════════════════════════════════════════════════════════════════════════

    def create_waterfall(
        self,
        df: pd.DataFrame,
        category_col: str,
        value_col: str,
        measure_col: Optional[str] = None,
        title: Optional[str] = None,
    ) -> go.Figure:
        """
        瀑布图 (Waterfall Chart) — 展示从起点到终点的增减演变

        Args:
            category_col: 类别列（X 轴）
            value_col:    数值列（正值=增加，负值=减少）
            measure_col:  类型列（"relative"=增减 | "total"=汇总节点 | "absolute"=绝对值）
                          若为 None，首尾自动设为 "absolute"，中间为 "relative"
            title:        图表标题
        """
        try:
            OP = ChartTheme.OPSMIND
            cats   = df[category_col].astype(str).tolist()
            values = pd.to_numeric(df[value_col], errors='coerce').fillna(0).tolist()

            if measure_col and measure_col in df.columns:
                measures = df[measure_col].fillna("relative").tolist()
            else:
                measures = ["absolute"] + ["relative"] * (len(cats) - 2) + ["total"]
                measures = measures[:len(cats)]

            texts = []
            for m, v in zip(measures, values):
                if m == "total":
                    texts.append(f"{v:,.0f}")
                else:
                    texts.append(f"{v:+,.0f}" if m == "relative" else f"{v:,.0f}")

            fig = go.Figure(go.Waterfall(
                orientation="v",
                measure=measures,
                x=cats,
                y=values,
                text=texts,
                textposition="outside",
                connector=dict(line=dict(color="#CCCCCC", dash="dot")),
                increasing=dict(marker=dict(color=OP["success"])),
                decreasing=dict(marker=dict(color=OP["danger"])),
                totals=dict(marker=dict(color=OP["primary"])),
                hovertemplate="%{x}: %{y:,.2f}<extra></extra>",
            ))
            fig.update_layout(
                xaxis_title=category_col,
                yaxis_title=value_col,
                showlegend=False,
            )
            title = title or f"{value_col} 增减演变瀑布图"
            self._apply_common_layout(fig, title)
            logger.info(f"创建瀑布图: {category_col}, {value_col}")
            return fig

        except Exception as e:
            logger.error(f"创建瀑布图失败: {e}")
            raise

    def create_sunburst(
        self,
        df: pd.DataFrame,
        path_cols: List[str],
        value_col: str,
        title: Optional[str] = None,
    ) -> go.Figure:
        """
        旭日图 (Sunburst Chart) — 多级层级结构展示

        Args:
            path_cols: 层级列列表（从外到内），例如 ["大类", "中类", "小类"]
            value_col: 数值列（决定扇区大小）
            title:     图表标题
        """
        try:
            OP = ChartTheme.OPSMIND
            # 过滤掉 path_cols 或 value_col 中存在 NaN 的行
            cols = path_cols + [value_col]
            sub  = df[cols].dropna()

            fig = px.sunburst(
                sub,
                path=path_cols,
                values=value_col,
                color_discrete_sequence=OP["qualitative"],
            )
            fig.update_traces(
                textinfo="label+percent parent",
                hovertemplate="%{label}<br>值: %{value:,.2f}<br>占父级: %{percentParent:.1%}<extra></extra>",
                insidetextorientation="auto",
            )
            fig.update_layout(margin=dict(t=60, l=0, r=0, b=0))
            title = title or " > ".join(path_cols) + f" {value_col} 层级结构旭日图"
            self._apply_common_layout(fig, title)
            logger.info(f"创建旭日图: {path_cols}")
            return fig

        except Exception as e:
            logger.error(f"创建旭日图失败: {e}")
            raise

    # ══════════════════════════════════════════════════════════════════════════
    # FLOW — 流转与损耗
    # ══════════════════════════════════════════════════════════════════════════

    def create_sankey(
        self,
        df: pd.DataFrame,
        source_col: str,
        target_col: str,
        value_col: str,
        title: Optional[str] = None,
    ) -> go.Figure:
        """
        桑基图 (Sankey Diagram) — 复杂流向与流量大小

        Args:
            source_col: 来源节点列
            target_col: 目标节点列
            value_col:  流量/数量列
            title:      图表标题
        """
        try:
            OP = ChartTheme.OPSMIND
            sub = df[[source_col, target_col, value_col]].dropna()

            # 构建节点索引
            all_nodes = list(
                dict.fromkeys(
                    sub[source_col].astype(str).tolist()
                    + sub[target_col].astype(str).tolist()
                )
            )
            node_idx = {n: i for i, n in enumerate(all_nodes)}
            colors   = self._get_colors(len(all_nodes))

            # 链接颜色（半透明）
            link_colors = [
                f"rgba(37,99,235,0.3)" for _ in range(len(sub))
            ]

            fig = go.Figure(go.Sankey(
                arrangement="snap",
                node=dict(
                    label=all_nodes,
                    color=colors,
                    pad=18,
                    thickness=22,
                    line=dict(color="#ffffff", width=0.5),
                    hovertemplate="%{label}<br>总流量: %{value:,.0f}<extra></extra>",
                ),
                link=dict(
                    source=[node_idx[str(s)] for s in sub[source_col]],
                    target=[node_idx[str(t)] for t in sub[target_col]],
                    value=pd.to_numeric(sub[value_col], errors='coerce').fillna(0).tolist(),
                    color=link_colors,
                    hovertemplate="%{source.label} → %{target.label}<br>流量: %{value:,.0f}<extra></extra>",
                ),
            ))
            title = title or f"{source_col} → {target_col} 流向桑基图"
            self._apply_common_layout(fig, title)
            logger.info(f"创建桑基图: {source_col} → {target_col}")
            return fig

        except Exception as e:
            logger.error(f"创建桑基图失败: {e}")
            raise

    def create_funnel(
        self,
        df: pd.DataFrame,
        stage_col: str,
        value_col: str,
        group_col: Optional[str] = None,
        title: Optional[str] = None,
    ) -> go.Figure:
        """
        漏斗图 (Funnel Chart) — 多阶段转化率分析

        Args:
            stage_col: 阶段列（Y 轴，保持数据原始顺序）
            value_col: 数量列
            group_col: 分组列（可选，多系列漏斗）
            title:     图表标题
        """
        try:
            OP = ChartTheme.OPSMIND
            sub = df[[stage_col, value_col]
                      + ([group_col] if group_col and group_col in df.columns else [])
                      ].dropna()

            if group_col and group_col in df.columns:
                fig = go.Figure()
                groups  = sub[group_col].unique()
                colors  = self._get_colors(len(groups))
                for gidx, grp in enumerate(groups):
                    gdf = sub[sub[group_col] == grp]
                    fig.add_trace(go.Funnel(
                        name=str(grp),
                        y=gdf[stage_col].astype(str).tolist(),
                        x=pd.to_numeric(gdf[value_col], errors='coerce').fillna(0).tolist(),
                        textinfo="value+percent initial+percent previous",
                        marker=dict(color=colors[gidx]),
                        connector=dict(fillcolor="rgba(200,200,200,0.3)"),
                        hovertemplate="%{label}<br>数量: %{value:,.0f}<br>初始占比: %{percentInitial:.1%}<extra></extra>",
                    ))
                fig.update_layout(funnelmode="overlay")
            else:
                stages = sub[stage_col].astype(str).tolist()
                values = pd.to_numeric(sub[value_col], errors='coerce').fillna(0).tolist()
                colors_n = self._get_colors(len(stages))
                fig = go.Figure(go.Funnel(
                    y=stages,
                    x=values,
                    textinfo="value+percent initial+percent previous",
                    marker=dict(color=colors_n),
                    connector=dict(fillcolor="rgba(200,200,200,0.3)"),
                    hovertemplate="%{label}<br>数量: %{value:,.0f}<br>初始占比: %{percentInitial:.1%}<extra></extra>",
                ))

            title = title or f"{stage_col} 转化漏斗图"
            self._apply_common_layout(fig, title)
            logger.info(f"创建漏斗图: {stage_col}")
            return fig

        except Exception as e:
            logger.error(f"创建漏斗图失败: {e}")
            raise

    # ══════════════════════════════════════════════════════════════════════════
    # DISTRIBUTION — 分布与集中
    # ══════════════════════════════════════════════════════════════════════════

    # ── 中国省级行政区标准名称映射 ────────────────────────────────────────────
    _PROVINCE_NAME_MAP: Dict[str, str] = {
        # 直辖市
        "北京": "北京市", "天津": "天津市", "上海": "上海市", "重庆": "重庆市",
        # 省
        "河北": "河北省", "山西": "山西省", "辽宁": "辽宁省", "吉林": "吉林省",
        "黑龙江": "黑龙江省", "江苏": "江苏省", "浙江": "浙江省", "安徽": "安徽省",
        "福建": "福建省", "江西": "江西省", "山东": "山东省", "河南": "河南省",
        "湖北": "湖北省", "湖南": "湖南省", "广东": "广东省", "海南": "海南省",
        "四川": "四川省", "贵州": "贵州省", "云南": "云南省", "陕西": "陕西省",
        "甘肃": "甘肃省", "青海": "青海省",
        # 自治区
        "内蒙古": "内蒙古自治区", "广西": "广西壮族自治区", "西藏": "西藏自治区",
        "宁夏": "宁夏回族自治区", "新疆": "新疆维吾尔自治区",
        # 特别行政区
        "香港": "香港特别行政区", "澳门": "澳门特别行政区",
    }

    def create_choropleth(
        self,
        df: pd.DataFrame,
        province_col: str,
        value_col: str,
        geojson_path: Optional[str] = None,
        title: Optional[str] = None,
    ) -> go.Figure:
        """
        中国省级地理地图 (Choropleth Map)

        GeoJSON 准备：
            需要中国省级 GeoJSON 文件，推荐从以下地址获取并保存到
            ``data/china_provinces.geojson``::

                https://geo.datav.aliyun.com/areas_v3/bound/100000_full.json

            字段 ``properties.name`` 需与省份名称对应。

        若 GeoJSON 不可用，自动降级为横向条形图。

        Args:
            province_col:  省份名称列（支持简称，如"北京"、"广东"）
            value_col:     数值列
            geojson_path:  GeoJSON 文件路径（可选）
            title:         图表标题
        """
        try:
            import json as json_mod
            OP  = ChartTheme.OPSMIND
            sub = df[[province_col, value_col]].dropna().copy()

            # 省份名称标准化
            def _normalize(name: str) -> str:
                name = str(name).strip()
                # 直接匹配简称
                if name in self._PROVINCE_NAME_MAP:
                    return self._PROVINCE_NAME_MAP[name]
                # 已是全称则直接返回
                for full in self._PROVINCE_NAME_MAP.values():
                    if name == full:
                        return name
                return name

            sub[province_col] = sub[province_col].apply(_normalize)

            # 尝试定位 GeoJSON
            candidate_paths = [
                geojson_path,
                "data/china_provinces.geojson",
                "data/geojson/china_provinces.geojson",
            ]
            geojson_data = None
            for path in candidate_paths:
                if path and os.path.exists(path):
                    with open(path, encoding="utf-8") as f:
                        geojson_data = json_mod.load(f)
                    break

            if geojson_data is not None:
                # Plotly Choropleth 模式
                agg_df = (
                    sub.groupby(province_col)[value_col]
                    .sum()
                    .reset_index()
                )
                fig = px.choropleth(
                    agg_df,
                    geojson=geojson_data,
                    locations=province_col,
                    featureidkey="properties.name",
                    color=value_col,
                    color_continuous_scale=OP["choropleth_scale"],
                    fitbounds="locations",
                    basemap_visible=False,
                )
                fig.update_geos(
                    visible=False,
                    showcountries=False,
                    showsubunits=True,
                )
            else:
                # 降级：横向条形图（按值排序）
                logger.warning(
                    "[Choropleth] 未找到 GeoJSON，降级为条形图。"
                    "请将 china_provinces.geojson 放置到 data/ 目录。"
                )
                agg_df = (
                    sub.groupby(province_col)[value_col]
                    .sum()
                    .reset_index()
                    .sort_values(value_col, ascending=True)
                )
                colors_list = self._get_colors(len(agg_df))
                fig = go.Figure(go.Bar(
                    x=agg_df[value_col].tolist(),
                    y=agg_df[province_col].tolist(),
                    orientation="h",
                    marker_color=colors_list,
                    hovertemplate="%{y}: %{x:,.2f}<extra></extra>",
                    text=agg_df[value_col].apply(lambda v: f"{v:,.0f}").tolist(),
                    textposition="outside",
                ))
                fig.update_layout(
                    xaxis_title=value_col,
                    yaxis_title=province_col,
                    annotations=[dict(
                        text="⚠ GeoJSON 未配置，显示为条形图替代。参见函数文档。",
                        showarrow=False, xref="paper", yref="paper",
                        x=0.5, y=-0.12, font=dict(color="gray", size=10),
                    )],
                )

            title = title or f"{province_col} {value_col} 地理分布"
            self._apply_common_layout(fig, title)
            logger.info(f"创建地理地图: {province_col}")
            return fig

        except Exception as e:
            logger.error(f"创建地理地图失败: {e}")
            raise

    # ══════════════════════════════════════════════════════════════════════════
    # CORRELATION — 关联与对比
    # ══════════════════════════════════════════════════════════════════════════

    def create_correlation_heatmap(
        self,
        df: pd.DataFrame,
        numeric_cols: Optional[List[str]] = None,
        method: str = "pearson",
        title: Optional[str] = None,
    ) -> go.Figure:
        """
        相关性热力矩阵 (Correlation Heatmap) — 多变量相关系数可视化

        Args:
            numeric_cols: 参与计算的数值列列表（默认取所有数值列，最多 20 列）
            method:       相关系数计算方法 pearson | spearman | kendall
            title:        图表标题
        """
        try:
            OP   = ChartTheme.OPSMIND
            cols = numeric_cols or df.select_dtypes(include="number").columns.tolist()
            cols = [c for c in cols if c in df.columns][:20]
            if len(cols) < 2:
                raise ValueError("至少需要 2 个数值列才能计算相关性")

            corr = df[cols].corr(method=method)

            # 构建注解文本
            text_mat = [[f"{v:.2f}" for v in row] for row in corr.values]

            fig = go.Figure(go.Heatmap(
                z=corr.values,
                x=corr.columns.tolist(),
                y=corr.index.tolist(),
                zmin=-1, zmax=1, zmid=0,
                colorscale=[
                    [0.0,  OP["danger"]],
                    [0.25, "#F87171"],
                    [0.5,  "#F9FAFB"],
                    [0.75, "#60A5FA"],
                    [1.0,  OP["primary"]],
                ],
                text=text_mat,
                texttemplate="%{text}",
                textfont=dict(size=11),
                hovertemplate="%{x} vs %{y}<br>相关系数: %{z:.3f}<extra></extra>",
                colorbar=dict(
                    title=dict(text="相关系数", side="right"),
                    tickvals=[-1, -0.5, 0, 0.5, 1],
                    ticktext=["-1.0", "-0.5", "0.0", "+0.5", "+1.0"],
                ),
            ))
            fig.update_layout(
                xaxis=dict(tickangle=-45),
                margin=dict(l=100, b=120),
            )
            title = title or f"变量相关性热力矩阵 ({method})"
            self._apply_common_layout(fig, title)
            logger.info(f"创建相关性热力矩阵: {len(cols)} 列, method={method}")
            return fig

        except Exception as e:
            logger.error(f"创建相关性热力矩阵失败: {e}")
            raise

    # ══════════════════════════════════════════════════════════════════════════
    # 新增图表 — TREND
    # ══════════════════════════════════════════════════════════════════════════

    def create_candlestick(
        self,
        df: pd.DataFrame,
        date_col: str,
        open_col: str,
        high_col: str,
        low_col: str,
        close_col: str,
        title: str = None,
    ) -> go.Figure:
        """蜡烛图（K线图）— 展示 OHLC 金融价格数据"""
        try:
            sub = df[[date_col, open_col, high_col, low_col, close_col]].dropna()
            fig = go.Figure(go.Candlestick(
                x=sub[date_col],
                open=sub[open_col],
                high=sub[high_col],
                low=sub[low_col],
                close=sub[close_col],
                increasing_line_color=ChartTheme.OPSMIND["success"],
                decreasing_line_color=ChartTheme.OPSMIND["danger"],
            ))
            self._apply_common_layout(fig, title or f"{close_col} K线图")
            fig.update_layout(xaxis_rangeslider_visible=False)
            logger.info(f"创建蜡烛图: {len(sub)} 条记录")
            return fig
        except Exception as e:
            logger.error(f"创建蜡烛图失败: {e}")
            raise

    def create_step(
        self,
        df: pd.DataFrame,
        y_cols: List[str],
        x_col: str = None,
        title: str = None,
    ) -> go.Figure:
        """阶梯图 — 展示离散时间步长的阶梯式变化"""
        try:
            OP = ChartTheme.OPSMIND
            colors = OP["qualitative"]
            fig = go.Figure()
            x_vals = df[x_col] if x_col and x_col in df.columns else df.index
            for i, col in enumerate(y_cols[:4]):
                if col not in df.columns:
                    continue
                fig.add_trace(go.Scatter(
                    x=x_vals,
                    y=df[col],
                    mode="lines",
                    line=dict(shape="hv", color=colors[i % len(colors)], width=2),
                    name=col,
                ))
            self._apply_common_layout(fig, title or "阶梯图")
            logger.info(f"创建阶梯图: {len(y_cols)} 列")
            return fig
        except Exception as e:
            logger.error(f"创建阶梯图失败: {e}")
            raise

    # ══════════════════════════════════════════════════════════════════════════
    # 新增图表 — COMPOSITION
    # ══════════════════════════════════════════════════════════════════════════

    def create_treemap(
        self,
        df: pd.DataFrame,
        path_cols: List[str],
        value_col: str,
        color_col: str = None,
        title: str = None,
    ) -> go.Figure:
        """矩形树图 — 展示多级层级结构的面积占比"""
        try:
            valid_path = [c for c in path_cols if c in df.columns]
            kwargs = dict(
                data_frame=df,
                path=valid_path,
                values=value_col,
                color_continuous_scale=ChartTheme.OPSMIND["sequential"],
            )
            if color_col and color_col in df.columns:
                kwargs["color"] = color_col
            fig = px.treemap(**kwargs)
            self._apply_common_layout(fig, title or "矩形树图")
            logger.info(f"创建矩形树图: path={valid_path}")
            return fig
        except Exception as e:
            logger.error(f"创建矩形树图失败: {e}")
            raise

    def create_waffle(
        self,
        df: pd.DataFrame,
        category_col: str,
        value_col: str,
        agg_func: str = "sum",
        title: str = None,
    ) -> go.Figure:
        """华夫饼图 — 用 10×10 方格网格展示结构占比"""
        try:
            OP = ChartTheme.OPSMIND
            agg = df.groupby(category_col)[value_col].agg(agg_func)
            pcts = (agg / agg.sum() * 100).round(0).astype(int)
            # 补齐到 100
            diff = 100 - pcts.sum()
            if diff != 0:
                pcts.iloc[pcts.argmax()] += diff

            grid = []
            cats = list(pcts.index)
            for cat, cnt in pcts.items():
                grid.extend([cat] * int(cnt))
            grid = (grid + [""] * 100)[:100]

            rows, cols_n = 10, 10
            z = [[0] * cols_n for _ in range(rows)]
            text_mat = [[""] * cols_n for _ in range(rows)]
            cat_idx = {c: i for i, c in enumerate(cats)}
            for k, val in enumerate(grid):
                r, c = divmod(k, cols_n)
                z[r][c] = cat_idx.get(val, -1) + 1
                text_mat[r][c] = val

            fig = go.Figure(go.Heatmap(
                z=z,
                text=text_mat,
                texttemplate="%{text}",
                colorscale=[[i / max(len(cats), 1), OP["qualitative"][i % len(OP["qualitative"])]]
                            for i in range(len(cats) + 1)],
                showscale=False,
                hovertemplate="%{text}<extra></extra>",
            ))
            fig.update_layout(
                xaxis=dict(showticklabels=False, showgrid=False, zeroline=False),
                yaxis=dict(showticklabels=False, showgrid=False, zeroline=False, autorange="reversed"),
                annotations=[
                    dict(x=1.02, y=1 - i / max(len(cats), 1), xref="paper", yref="paper",
                         text=f"■ {c} ({pcts[c]}%)", showarrow=False, xanchor="left",
                         font=dict(color=OP["qualitative"][i % len(OP["qualitative"])]))
                    for i, c in enumerate(cats)
                ],
                margin=dict(r=140),
            )
            self._apply_common_layout(fig, title or f"{category_col} 华夫饼图")
            logger.info(f"创建华夫饼图: {len(cats)} 类")
            return fig
        except Exception as e:
            logger.error(f"创建华夫饼图失败: {e}")
            raise

    # ══════════════════════════════════════════════════════════════════════════
    # 新增图表 — CORRELATION
    # ══════════════════════════════════════════════════════════════════════════

    def create_bubble(
        self,
        df: pd.DataFrame,
        x_col: str,
        y_col: str,
        size_col: str,
        color_col: str = None,
        title: str = None,
    ) -> go.Figure:
        """气泡图 — 三维变量关系（X、Y、气泡大小）"""
        try:
            kwargs = dict(
                data_frame=df,
                x=x_col,
                y=y_col,
                size=size_col,
                size_max=60,
                color_discrete_sequence=ChartTheme.OPSMIND["qualitative"],
            )
            if color_col and color_col in df.columns:
                kwargs["color"] = color_col
            fig = px.scatter(**kwargs)
            fig.update_traces(marker=dict(opacity=0.7, line=dict(width=1, color="white")))
            self._apply_common_layout(fig, title or f"{x_col} vs {y_col} 气泡图")
            logger.info(f"创建气泡图: x={x_col}, y={y_col}, size={size_col}")
            return fig
        except Exception as e:
            logger.error(f"创建气泡图失败: {e}")
            raise

    def create_hexbin(
        self,
        df: pd.DataFrame,
        x_col: str,
        y_col: str,
        gridsize: int = 20,
        title: str = None,
    ) -> go.Figure:
        """蜂巢图（六边形分箱）— 大数据集密度分布"""
        try:
            fig = px.density_heatmap(
                df, x=x_col, y=y_col,
                nbinsx=gridsize, nbinsy=gridsize,
                color_continuous_scale=ChartTheme.OPSMIND["sequential"],
            )
            self._apply_common_layout(fig, title or f"{x_col} vs {y_col} 密度图")
            logger.info(f"创建蜂巢图: x={x_col}, y={y_col}, gridsize={gridsize}")
            return fig
        except Exception as e:
            logger.error(f"创建蜂巢图失败: {e}")
            raise

    # ══════════════════════════════════════════════════════════════════════════
    # 新增图表 — COMPARISON
    # ══════════════════════════════════════════════════════════════════════════

    def create_polar_bar(
        self,
        df: pd.DataFrame,
        category_col: str,
        value_col: str,
        agg_func: str = "sum",
        title: str = None,
    ) -> go.Figure:
        """极坐标柱状图 — 展示各方向/类别的数值强度"""
        try:
            agg = df.groupby(category_col)[value_col].agg(agg_func).reset_index()
            fig = px.bar_polar(
                agg, r=value_col, theta=category_col,
                color=value_col,
                color_continuous_scale=ChartTheme.OPSMIND["sequential"],
            )
            self._apply_common_layout(fig, title or f"{category_col} 极坐标图")
            logger.info(f"创建极坐标柱状图: {len(agg)} 类")
            return fig
        except Exception as e:
            logger.error(f"创建极坐标柱状图失败: {e}")
            raise

    def create_mirror_bar(
        self,
        df: pd.DataFrame,
        category_col: str,
        left_col: str,
        right_col: str,
        left_label: str = None,
        right_label: str = None,
        title: str = None,
    ) -> go.Figure:
        """镜像条形图 — 两组指标的背靠背对比"""
        try:
            OP = ChartTheme.OPSMIND
            agg = df.groupby(category_col)[[left_col, right_col]].sum()
            cats = agg.index.tolist()
            left_label  = left_label  or left_col
            right_label = right_label or right_col

            fig = go.Figure()
            fig.add_trace(go.Bar(
                y=cats, x=-agg[left_col],
                orientation="h", name=left_label,
                marker_color=OP["primary"],
            ))
            fig.add_trace(go.Bar(
                y=cats, x=agg[right_col],
                orientation="h", name=right_label,
                marker_color=OP["success"],
            ))
            fig.update_layout(
                barmode="overlay",
                xaxis=dict(tickformat=",.0f", tickvals=[], ticktext=[]),
            )
            # 正值标签（右侧）
            max_val = max(agg[left_col].max(), agg[right_col].max())
            fig.update_xaxes(range=[-max_val * 1.15, max_val * 1.15])
            self._apply_common_layout(fig, title or f"{left_label} vs {right_label} 镜像图")
            logger.info(f"创建镜像条形图: {len(cats)} 类")
            return fig
        except Exception as e:
            logger.error(f"创建镜像条形图失败: {e}")
            raise

    # ══════════════════════════════════════════════════════════════════════════
    # 新增图表 — ACHIEVING
    # ══════════════════════════════════════════════════════════════════════════

    def create_kpi_card(
        self,
        df: pd.DataFrame,
        value_col: str,
        target_col: str = None,
        category_col: str = None,
        label: str = None,
        title: str = None,
    ) -> go.Figure:
        """KPI 指标卡 — 数字指标看板，含达成率和同比箭头"""
        try:
            OP = ChartTheme.OPSMIND

            if category_col and category_col in df.columns:
                groups = df.groupby(category_col)[value_col].sum()
                if target_col and target_col in df.columns:
                    targets = df.groupby(category_col)[target_col].sum()
                else:
                    targets = None
                cats = groups.index.tolist()[:8]
                rows_n = (len(cats) + 3) // 4
                cols_n = min(len(cats), 4)
                fig = make_subplots(
                    rows=rows_n, cols=cols_n,
                    specs=[[{"type": "indicator"}] * cols_n for _ in range(rows_n)],
                )
                for i, cat in enumerate(cats):
                    r, c = divmod(i, 4)
                    val = groups[cat]
                    ind_kwargs = dict(
                        mode="number+delta" if targets is not None else "number",
                        value=val,
                        title=dict(text=cat),
                        number=dict(font=dict(size=36, color=OP["primary"])),
                    )
                    if targets is not None:
                        ind_kwargs["delta"] = dict(
                            reference=targets[cat],
                            relative=True,
                            increasing=dict(color=OP["success"]),
                            decreasing=dict(color=OP["danger"]),
                        )
                    fig.add_trace(go.Indicator(**ind_kwargs), row=r + 1, col=c + 1)
            else:
                val = df[value_col].sum()
                ind_kwargs = dict(
                    mode="number+delta" if target_col and target_col in df.columns else "number",
                    value=val,
                    title=dict(text=label or value_col),
                    number=dict(font=dict(size=64, color=OP["primary"])),
                )
                if target_col and target_col in df.columns:
                    ind_kwargs["delta"] = dict(
                        reference=df[target_col].sum(),
                        relative=True,
                        increasing=dict(color=OP["success"]),
                        decreasing=dict(color=OP["danger"]),
                    )
                fig = go.Figure(go.Indicator(**ind_kwargs))

            self._apply_common_layout(fig, title or "KPI 指标卡")
            logger.info(f"创建 KPI 指标卡: value_col={value_col}")
            return fig
        except Exception as e:
            logger.error(f"创建 KPI 指标卡失败: {e}")
            raise

    # ══════════════════════════════════════════════════════════════════════════
    # 新增图表 — QUALITY
    # ══════════════════════════════════════════════════════════════════════════

    def create_pareto(
        self,
        df: pd.DataFrame,
        category_col: str,
        value_col: str,
        agg_func: str = "sum",
        title: str = None,
    ) -> go.Figure:
        """帕累托图 — 柱状图（降序）+ 累计百分比折线"""
        try:
            OP = ChartTheme.OPSMIND
            agg = df.groupby(category_col)[value_col].agg(agg_func).sort_values(ascending=False)
            cumsum_pct = (agg.cumsum() / agg.sum() * 100)

            fig = make_subplots(specs=[[{"secondary_y": True}]])
            fig.add_trace(go.Bar(
                x=agg.index, y=agg.values,
                name=value_col,
                marker_color=OP["primary"],
            ), secondary_y=False)
            fig.add_trace(go.Scatter(
                x=cumsum_pct.index, y=cumsum_pct.values,
                mode="lines+markers",
                name="累计占比%",
                line=dict(color=OP["danger"], width=2),
                marker=dict(size=6),
            ), secondary_y=True)
            fig.add_hline(y=80, line_dash="dash", line_color=OP["warning"],
                          annotation_text="80%", secondary_y=True)
            fig.update_yaxes(title_text=value_col, secondary_y=False)
            fig.update_yaxes(title_text="累计占比 %", range=[0, 105], secondary_y=True)
            self._apply_common_layout(fig, title or f"{category_col} 帕累托图")
            logger.info(f"创建帕累托图: {len(agg)} 类")
            return fig
        except Exception as e:
            logger.error(f"创建帕累托图失败: {e}")
            raise

    def create_control_chart(
        self,
        df: pd.DataFrame,
        value_col: str,
        x_col: str = None,
        group_col: str = None,
        sigma: int = 3,
        title: str = None,
    ) -> go.Figure:
        """控制图（SPC）— 均值 ± N σ 控制限，识别过程异常"""
        try:
            OP = ChartTheme.OPSMIND

            def _draw_one(sub: pd.DataFrame, x_vals, name: str) -> go.Figure:
                vals = sub[value_col].values
                mean = np.mean(vals)
                std  = np.std(vals, ddof=1)
                ucl  = mean + sigma * std
                lcl  = mean - sigma * std
                out  = (vals > ucl) | (vals < lcl)

                f = go.Figure()
                f.add_trace(go.Scatter(
                    x=x_vals, y=vals, mode="lines+markers",
                    name=name,
                    marker=dict(
                        color=[OP["danger"] if o else OP["primary"] for o in out],
                        size=8,
                    ),
                    line=dict(color=OP["primary"], width=1.5),
                ))
                for y_val, label, dash, color in [
                    (mean, f"均值 {mean:.2f}", "solid",  OP["neutral"]),
                    (ucl,  f"UCL {ucl:.2f}",  "dash",   OP["danger"]),
                    (lcl,  f"LCL {lcl:.2f}",  "dash",   OP["danger"]),
                ]:
                    f.add_hline(y=y_val, line_dash=dash, line_color=color,
                                annotation_text=label, annotation_position="right")
                return f

            x_vals = df[x_col] if x_col and x_col in df.columns else list(range(len(df)))

            if group_col and group_col in df.columns:
                groups = df[group_col].unique()
                fig = make_subplots(rows=len(groups), cols=1,
                                    subplot_titles=[str(g) for g in groups],
                                    shared_xaxes=True)
                for i, grp in enumerate(groups):
                    sub = df[df[group_col] == grp]
                    x_g = sub[x_col] if x_col and x_col in df.columns else list(range(len(sub)))
                    f = _draw_one(sub, x_g, str(grp))
                    for trace in f.data:
                        fig.add_trace(trace, row=i + 1, col=1)
                    for shape in f.layout.shapes:
                        shape.update(yref=f"y{i+1}" if i > 0 else "y")
                        fig.add_shape(shape)
            else:
                fig = _draw_one(df, x_vals, value_col)

            self._apply_common_layout(fig, title or f"{value_col} 控制图 (±{sigma}σ)")
            logger.info(f"创建控制图: value_col={value_col}, sigma={sigma}")
            return fig
        except Exception as e:
            logger.error(f"创建控制图失败: {e}")
            raise

    def create_qqplot(
        self,
        df: pd.DataFrame,
        value_col: str,
        group_col: str = None,
        title: str = None,
    ) -> go.Figure:
        """Q-Q 图 — 检验数值列是否服从正态分布"""
        try:
            OP = ChartTheme.OPSMIND

            def _qq_trace(vals: np.ndarray, name: str, color: str):
                n = len(vals)
                sorted_vals = np.sort(vals)
                probs = (np.arange(1, n + 1) - 0.5) / n
                # 理论分位数（标准正态）
                theor = np.array([np.sqrt(2) * self._erfinv(2 * p - 1) for p in probs])
                return go.Scatter(
                    x=theor, y=sorted_vals, mode="markers",
                    name=name,
                    marker=dict(color=color, size=6, opacity=0.7),
                    hovertemplate=f"理论: %{{x:.2f}}<br>实际: %{{y:.2f}}<extra>{name}</extra>",
                )

            fig = go.Figure()
            colors = OP["qualitative"]

            if group_col and group_col in df.columns:
                for i, grp in enumerate(df[group_col].unique()):
                    vals = df[df[group_col] == grp][value_col].dropna().values
                    if len(vals) >= 4:
                        fig.add_trace(_qq_trace(vals, str(grp), colors[i % len(colors)]))
            else:
                vals = df[value_col].dropna().values
                fig.add_trace(_qq_trace(vals, value_col, colors[0]))

            # 45° 参考线
            all_x = [t.x for t in fig.data if len(t.x) > 0]
            all_y = [t.y for t in fig.data if len(t.y) > 0]
            if all_x and all_y:
                xmin = min(np.concatenate(all_x))
                xmax = max(np.concatenate(all_x))
                ymin = min(np.concatenate(all_y))
                ymax = max(np.concatenate(all_y))
                lo = min(xmin, ymin)
                hi = max(xmax, ymax)
                fig.add_trace(go.Scatter(
                    x=[lo, hi], y=[lo, hi], mode="lines",
                    name="正态参考线",
                    line=dict(dash="dash", color=OP["neutral"], width=1.5),
                ))

            fig.update_layout(
                xaxis_title="理论分位数（标准正态）",
                yaxis_title=f"{value_col}（实际分位数）",
            )
            self._apply_common_layout(fig, title or f"{value_col} Q-Q 图")
            logger.info(f"创建 Q-Q 图: value_col={value_col}")
            return fig
        except Exception as e:
            logger.error(f"创建 Q-Q 图失败: {e}")
            raise

    @staticmethod
    def _erfinv(x: float) -> float:
        """近似 erfinv，用于 Q-Q 图理论分位数计算（避免引入 scipy）"""
        # Halley 迭代近似，精度足够可视化
        import math
        a = 0.147
        ln = math.log(1 - x * x)
        term = (2 / (math.pi * a)) + (ln / 2)
        return math.copysign(math.sqrt(math.sqrt(term ** 2 - ln / a) - term), x)

    # ══════════════════════════════════════════════════════════════════════════
    # 新增图表 — PROCESS
    # ══════════════════════════════════════════════════════════════════════════

    def create_gantt(
        self,
        df: pd.DataFrame,
        task_col: str,
        start_col: str,
        end_col: str,
        group_col: str = None,
        title: str = None,
    ) -> go.Figure:
        """甘特图 — 项目任务时序与里程碑"""
        try:
            OP = ChartTheme.OPSMIND
            sub = df[[task_col, start_col, end_col]
                      + ([group_col] if group_col and group_col in df.columns else [])
                     ].dropna(subset=[task_col, start_col, end_col]).copy()
            sub[start_col] = pd.to_datetime(sub[start_col], errors="coerce")
            sub[end_col]   = pd.to_datetime(sub[end_col],   errors="coerce")
            sub = sub.dropna(subset=[start_col, end_col])

            kwargs = dict(
                data_frame=sub,
                x_start=start_col,
                x_end=end_col,
                y=task_col,
                color_discrete_sequence=OP["qualitative"],
            )
            if group_col and group_col in sub.columns:
                kwargs["color"] = group_col

            fig = px.timeline(**kwargs)
            fig.update_yaxes(autorange="reversed")
            self._apply_common_layout(fig, title or "甘特图")
            logger.info(f"创建甘特图: {len(sub)} 个任务")
            return fig
        except Exception as e:
            logger.error(f"创建甘特图失败: {e}")
            raise

    # ══════════════════════════════════════════════════════════════════════════
    # 中枢调度 — recommend_and_draw
    # ══════════════════════════════════════════════════════════════════════════

    #: LogicPattern → 默认图表类型列表（按优先级排序）
    LOGIC_DEFAULT_CHARTS: Dict[str, List[str]] = {
        "ACHIEVING":    ["kpi_card", "bullet", "gauge"],
        "COMPOSITION":  ["waterfall", "treemap", "sunburst", "percent_stacked_bar"],
        "FLOW":         ["sankey", "funnel"],
        "DISTRIBUTION": ["boxplot", "histogram", "violin"],
        "TREND":        ["line", "candlestick", "area", "stacked_area"],
        "CORRELATION":  ["bubble", "correlation_heatmap", "scatter"],
        "COMPARISON":   ["mirror_bar", "polar_bar", "grouped_bar", "radar"],
        "GEOSPATIAL":   ["choropleth"],
        "QUALITY":      ["pareto", "control_chart", "qqplot"],
        "PROCESS":      ["gantt", "waterfall"],
    }

    def recommend_and_draw(
        self,
        df: pd.DataFrame,
        intent: Dict[str, Any],
    ) -> Dict[str, Any]:
        """
        中枢调度函数：根据路由意图选择并绘制最合适的图表。

        Args:
            df:     数据框（已经预处理）
            intent: 来自 ``router.classify_query()`` 的意图字典，格式::

                {
                    "primary": "DATA",
                    "domain":  "HR",              # 可选
                    "logic":   "DISTRIBUTION",    # 可选
                    "chart_types": ["boxplot"],   # 可选，显式指定覆盖 logic 推导
                    "column_mappings": {          # 可选，每种图表的列映射
                        "boxplot": {"y_col": "薪资", "x_col": "部门"},
                        "bullet":  {"category_col": "部门", "actual_col": "实际销售额",
                                    "target_col": "目标销售额"},
                    }
                }

        Returns::

            {
                "figures": {chart_type: go.Figure},
                "errors":  [str],
                "logic":   str,
                "charts_drawn": [str],
            }
        """
        results: Dict[str, Any] = {"figures": {}, "errors": [], "charts_drawn": []}

        logic          = intent.get("logic") or ""
        column_mappings: Dict[str, Dict] = intent.get("column_mappings") or {}

        # 1. 确定需要绘制哪些图表
        explicit = intent.get("chart_types") or []
        if explicit:
            chart_types = explicit
        elif logic and logic.upper() in self.LOGIC_DEFAULT_CHARTS:
            chart_types = self.LOGIC_DEFAULT_CHARTS[logic.upper()]
        else:
            chart_types = ["bar", "line"]   # 兜底

        results["logic"] = logic

        # 2. 数据列信息（供 fallback 使用）
        num_cols = df.select_dtypes(include="number").columns.tolist()
        cat_cols = df.select_dtypes(include=["object", "category"]).columns.tolist()

        def _col(m: dict, key: str, pool: list, idx: int = 0) -> Optional[str]:
            v = m.get(key)
            if v and v in df.columns:
                return v
            return pool[idx] if len(pool) > idx else None

        # 3. 逐一调度绘图函数
        for ct in chart_types:
            m = column_mappings.get(ct, {})
            try:
                fig = None

                # ── ACHIEVING ──────────────────────────────────────────────
                if ct == "bullet":
                    cat    = _col(m, "category_col", cat_cols, 0)
                    actual = _col(m, "actual_col", num_cols, 0)
                    target = _col(m, "target_col", num_cols, 1)
                    if cat and actual and target:
                        fig = self.create_bullet(df, cat, actual, target)

                elif ct == "gauge":
                    val    = _col(m, "value_col", num_cols, 0)
                    target = _col(m, "target_col", num_cols, 1)
                    cat    = _col(m, "category_col", cat_cols, 0)
                    if val:
                        fig = self.create_gauge(df, val, target, cat)

                # ── COMPOSITION ────────────────────────────────────────────
                elif ct == "waterfall":
                    cat = _col(m, "category_col", cat_cols, 0)
                    val = _col(m, "value_col", num_cols, 0)
                    msr = m.get("measure_col")
                    if cat and val:
                        fig = self.create_waterfall(df, cat, val, msr)

                elif ct == "sunburst":
                    path = m.get("path_cols") or cat_cols[:3]
                    val  = _col(m, "value_col", num_cols, 0)
                    if path and val:
                        fig = self.create_sunburst(df, path, val)

                # ── FLOW ───────────────────────────────────────────────────
                elif ct == "sankey":
                    src = _col(m, "source_col", cat_cols, 0)
                    tgt = _col(m, "target_col", cat_cols, 1)
                    val = _col(m, "value_col", num_cols, 0)
                    if src and tgt and val and src != tgt:
                        fig = self.create_sankey(df, src, tgt, val)

                elif ct == "funnel":
                    stage = _col(m, "stage_col", cat_cols, 0)
                    val   = _col(m, "value_col", num_cols, 0)
                    grp   = _col(m, "group_col", cat_cols, 1)
                    if stage and val:
                        fig = self.create_funnel(df, stage, val, grp if grp != stage else None)

                # ── DISTRIBUTION ───────────────────────────────────────────
                elif ct == "choropleth":
                    prov = _col(m, "province_col", cat_cols, 0)
                    val  = _col(m, "value_col", num_cols, 0)
                    geo  = m.get("geojson_path")
                    if prov and val:
                        fig = self.create_choropleth(df, prov, val, geo)

                # ── CORRELATION ────────────────────────────────────────────
                elif ct == "correlation_heatmap":
                    cols   = m.get("numeric_cols") or num_cols
                    method = m.get("method", "pearson")
                    if len(cols) >= 2:
                        fig = self.create_correlation_heatmap(df, cols, method)

                elif ct == "bubble":
                    x   = _col(m, "x_col",    num_cols, 0)
                    y   = _col(m, "y_col",    num_cols, 1)
                    sz  = _col(m, "size_col", num_cols, 2)
                    clr = _col(m, "color_col", cat_cols, 0)
                    if x and y and sz and x != y:
                        fig = self.create_bubble(df, x, y, sz, clr)

                elif ct == "hexbin":
                    x = _col(m, "x_col", num_cols, 0)
                    y = _col(m, "y_col", num_cols, 1)
                    gs = int(m.get("gridsize") or 20)
                    if x and y and x != y:
                        fig = self.create_hexbin(df, x, y, gs)

                # ── COMPARISON ─────────────────────────────────────────────
                elif ct == "polar_bar":
                    cat = _col(m, "category_col", cat_cols, 0)
                    val = _col(m, "value_col",    num_cols, 0)
                    agg = m.get("agg_func", "sum")
                    if cat and val:
                        fig = self.create_polar_bar(df, cat, val, agg)

                elif ct == "mirror_bar":
                    cat   = _col(m, "category_col", cat_cols, 0)
                    left  = _col(m, "left_col",     num_cols, 0)
                    right = _col(m, "right_col",    num_cols, 1)
                    ll    = m.get("left_label")
                    rl    = m.get("right_label")
                    if cat and left and right and left != right:
                        fig = self.create_mirror_bar(df, cat, left, right, ll, rl)

                # ── ACHIEVING 新增 ──────────────────────────────────────────
                elif ct == "kpi_card":
                    val = _col(m, "value_col",    num_cols, 0)
                    tgt = _col(m, "target_col",   num_cols, 1)
                    cat = _col(m, "category_col", cat_cols, 0)
                    lbl = m.get("label")
                    if val:
                        fig = self.create_kpi_card(df, val, tgt, cat, lbl)

                # ── COMPOSITION 新增 ────────────────────────────────────────
                elif ct == "treemap":
                    path = m.get("path_cols") or cat_cols[:2]
                    val  = _col(m, "value_col", num_cols, 0)
                    clr  = _col(m, "color_col", cat_cols, len(path))
                    if path and val:
                        fig = self.create_treemap(df, path, val, clr)

                elif ct == "waffle":
                    cat = _col(m, "category_col", cat_cols, 0)
                    val = _col(m, "value_col",    num_cols, 0)
                    agg = m.get("agg_func", "sum")
                    if cat and val:
                        fig = self.create_waffle(df, cat, val, agg)

                # ── TREND 新增 ──────────────────────────────────────────────
                elif ct == "candlestick":
                    date  = _col(m, "date_col",  cat_cols, 0)
                    open_ = _col(m, "open_col",  num_cols, 0)
                    high  = _col(m, "high_col",  num_cols, 1)
                    low   = _col(m, "low_col",   num_cols, 2)
                    close = _col(m, "close_col", num_cols, 3)
                    if date and open_ and high and low and close:
                        fig = self.create_candlestick(df, date, open_, high, low, close)

                elif ct == "step":
                    y_cols_s = m.get("y_cols") or num_cols[:2]
                    x_s      = _col(m, "x_col", cat_cols, 0)
                    if y_cols_s:
                        fig = self.create_step(df, y_cols_s, x_s)

                # ── QUALITY ─────────────────────────────────────────────────
                elif ct == "pareto":
                    cat = _col(m, "category_col", cat_cols, 0)
                    val = _col(m, "value_col",    num_cols, 0)
                    agg = m.get("agg_func", "sum")
                    if cat and val:
                        fig = self.create_pareto(df, cat, val, agg)

                elif ct == "control_chart":
                    val = _col(m, "value_col", num_cols, 0)
                    x   = _col(m, "x_col",     cat_cols, 0)
                    grp = _col(m, "group_col", cat_cols, 1)
                    sig = int(m.get("sigma") or 3)
                    if val:
                        fig = self.create_control_chart(df, val, x, grp, sig)

                elif ct == "qqplot":
                    val = _col(m, "value_col", num_cols, 0)
                    grp = _col(m, "group_col", cat_cols, 0)
                    if val:
                        fig = self.create_qqplot(df, val, grp)

                # ── PROCESS ─────────────────────────────────────────────────
                elif ct == "gantt":
                    task  = _col(m, "task_col",  cat_cols, 0)
                    start = _col(m, "start_col", cat_cols, 1)
                    end   = _col(m, "end_col",   cat_cols, 2)
                    grp   = _col(m, "group_col", cat_cols, 3)
                    if task and start and end:
                        fig = self.create_gantt(df, task, start, end, grp)

                # ── 未知图表类型兜底（复用 generate_all_charts 分发逻辑）───────
                else:
                    batch = self.generate_all_charts(
                        df, [ct], export=False,
                        column_mappings={ct: m} if m else {},
                    )
                    fig = batch["figures"].get(ct)
                    results["errors"].extend(batch.get("errors", []))

                if fig is not None:
                    results["figures"][ct] = fig
                    results["charts_drawn"].append(ct)
                else:
                    results["errors"].append(f"{ct}: 列映射不足，跳过")

            except Exception as e:
                results["errors"].append(f"{ct}: {e}")
                logger.error(f"[recommend_and_draw] {ct} 绘制失败: {e}")

        logger.info(
            f"[recommend_and_draw] 完成: {len(results['charts_drawn'])} 张图, "
            f"{len(results['errors'])} 个错误"
        )
        return results

    def export_chart(self,
                     fig: go.Figure,
                     filename: str,
                     format: Optional[str] = None) -> str:
        """
        导出图表到文件
        
        Args:
            fig: Plotly Figure 对象
            filename: 文件名（不含扩展名）
            format: 导出格式 (png/svg/html)
        
        Returns:
            导出文件路径
        """
        try:
            format = format or self.export_format
            filepath = os.path.join(self.export_path, f"{filename}.{format}")
            
            if format == "html":
                fig.write_html(filepath, include_plotlyjs=True, config={"responsive": True})
            elif format == "svg":
                fig.write_image(filepath, engine="kaleido")
            else:
                fig.write_image(filepath, engine="kaleido", scale=2)
            
            logger.info(f"导出图表: {filepath}")
            return filepath
        
        except Exception as e:
            logger.error(f"导出图表失败: {str(e)}")
            raise
    
    def generate_all_charts(self,
                            df: pd.DataFrame,
                            chart_types: List[str],
                            export: bool = True,
                            column_mappings: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        """
        批量生成图表

        Args:
            df: 数据框
            chart_types: 图表类型列表
            export: 是否导出文件
            column_mappings: 各图表类型的列映射字典（由 LLM 推断），格式与 _determine_chart_types 返回一致

        Returns:
            包含图表对象和文件路径的字典
        """
        results = {
            "figures": {},
            "files": [],
            "errors": [],
        }

        timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")

        if column_mappings is None:
            column_mappings = {}

        # ── 通用分发：LLM 输出的 JSON 字段名与 create_*() kwargs 完全对齐，直接解包 ──
        def _make_chart(chart_type: str) -> Optional[go.Figure]:
            m = column_mappings.get(chart_type, {})
            if m.get("status") != "ok":
                logger.info(f"跳过 {chart_type}: {m.get('reason', '无有效配置')}")
                return None
            # 过滤元数据字段，其余直接作为 kwargs 传入 create_*()
            kwargs = {k: v for k, v in m.items()
                      if k not in ("status", "reason") and v is not None}
            create_fn = getattr(self, f"create_{chart_type}", None)
            if create_fn is None:
                return None
            return create_fn(df, **kwargs)

        def _safe_title(title: str) -> str:
            """将标题转换为安全的文件名片段（保留中文字符）"""
            return "".join(
                c if (c.isalnum() or ord(c) > 127) else '_'
                for c in title
            )[:20].strip('_')

        for chart_type in chart_types:
            if not hasattr(self, f"create_{chart_type}"):
                results["errors"].append(f"未知图表类型: {chart_type}")
                continue

            try:
                fig = _make_chart(chart_type)
                if fig is not None:
                    # title 已在配置层（_generate_chart_config）封闭，此处直接使用
                    title = column_mappings.get(chart_type, {}).get("title", "")
                    if title:
                        fig.update_layout(
                            title=dict(text=title, x=0.5, xanchor="center",
                                       font=dict(size=16))
                        )
                    results["figures"][chart_type] = fig

                    if export:
                        safe = _safe_title(title) if title else ""
                        fname = f"chart_{timestamp}_{safe}" if safe else f"chart_{timestamp}_{chart_type}"
                        filepath = self.export_chart(fig, fname)
                        results["files"].append(filepath)
            except Exception as e:
                results["errors"].append(f"{chart_type}: {str(e)}")
        
        logger.info(f"批量生成图表完成: {len(results['figures'])} 个成功, {len(results['errors'])} 个错误")
        return results
    
    def figure_to_json(self, fig: go.Figure) -> str:
        """
        将 Figure 对象转换为 JSON 字符串（用于前端渲染）
        
        Args:
            fig: Plotly Figure 对象
        
        Returns:
            JSON 字符串
        """
        return fig.to_json()
    
    def json_to_figure(self, json_str: str) -> go.Figure:
        """
        从 JSON 字符串恢复 Figure 对象
        
        Args:
            json_str: JSON 字符串
        
        Returns:
            Plotly Figure 对象
        """
        return pio.from_json(json_str)


def create_chart_generator(**kwargs) -> InteractiveChartGenerator:
    """
    创建图表生成器的便捷函数
    
    Args:
        **kwargs: 传递给 InteractiveChartGenerator 的参数
    
    Returns:
        InteractiveChartGenerator 实例
    """
    return InteractiveChartGenerator(**kwargs)


if __name__ == "__main__":
    print("=" * 60)
    print("交互式图表生成器 - 演示")
    print("=" * 60)
    
    sample_data = {
        '日期': pd.date_range('2024-01-01', periods=30, freq='D'),
        '销售额': np.random.randint(1000, 5000, 30),
        '访问量': np.random.randint(500, 2000, 30),
        '转化率': np.random.uniform(0.1, 0.3, 30),
        '渠道': np.random.choice(['直接', '搜索', '广告', '社交'], 30),
    }
    df = pd.DataFrame(sample_data)
    
    generator = InteractiveChartGenerator()
    
    print("\n1. 创建直方图...")
    fig = generator.create_histogram(df, '销售额')
    print(f"   ✓ 直方图创建成功")
    
    print("\n2. 创建散点图...")
    fig = generator.create_scatter(df, '访问量', '销售额', color_col='渠道')
    print(f"   ✓ 散点图创建成功")
    
    print("\n3. 创建热力图...")
    fig = generator.create_heatmap(df, ['销售额', '访问量', '转化率'])
    print(f"   ✓ 热力图创建成功")
    
    print("\n" + "=" * 60)
    print("演示完成！")
    print("=" * 60)
