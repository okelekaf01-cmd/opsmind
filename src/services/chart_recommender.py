"""
智能图表推荐引擎
基于数据特征和用户意图自动推荐最佳图表类型
"""

import os
import logging
from typing import Optional, List, Dict, Any, Tuple
from dataclasses import dataclass, field
import pandas as pd
import numpy as np
from scipy import stats
from openai import OpenAI
from dotenv import load_dotenv
from src.utils.llm_timeouts import LLM_TIMEOUT_SECONDS, extract_json_text
from src.utils.model_config import ModelRole, get_model, get_timeout

import sys
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
from src.config import Config

load_dotenv()
logger = logging.getLogger(__name__)


@dataclass
class ColumnFeatures:
    """列特征数据类"""
    name: str
    dtype: str
    is_numeric: bool
    is_categorical: bool
    is_datetime: bool
    unique_count: int
    unique_ratio: float
    missing_ratio: float
    skewness: Optional[float] = None
    kurtosis: Optional[float] = None
    has_outliers: Optional[bool] = None
    correlation_with: Dict[str, float] = field(default_factory=dict)


@dataclass
class DataFeatures:
    """数据集特征数据类"""
    row_count: int
    col_count: int
    numeric_cols: List[str]
    categorical_cols: List[str]
    datetime_cols: List[str]
    column_features: Dict[str, ColumnFeatures]
    correlation_matrix: Optional[pd.DataFrame] = None
    has_strong_correlations: bool = False
    strong_correlation_pairs: List[Tuple[str, str, float]] = field(default_factory=list)


@dataclass
class ChartRecommendation:
    """图表推荐结果数据类"""
    chart_type: str
    score: float
    reason: str
    required_columns: List[str]
    suggested_columns: Dict[str, str] = field(default_factory=dict)
    priority: int = 0


@dataclass
class TableRecommendation:
    """表格推荐结果数据类"""
    table_type: str
    score: float
    reason: str
    required_columns: List[str]


@dataclass
class ChartColumnMapping:
    """图表列映射数据类"""
    x_axis: Optional[str] = None
    y_axis: Optional[str] = None
    z_axis: Optional[str] = None
    legend: Optional[str] = None
    color: Optional[str] = None
    size: Optional[str] = None
    category: Optional[str] = None
    values: Optional[List[str]] = None
    left_col: Optional[str] = None      # 人口金字塔宽表：左侧列（如男性）
    right_col: Optional[str] = None     # 人口金字塔宽表：右侧列（如女性）
    group_col: Optional[str] = None     # 人口金字塔长表：分组列（如性别，含2个值）
    value_col: Optional[str] = None     # 人口金字塔长表：数量列
    # ── 新增专业图表字段 ─────────────────────────────────────────────────────
    actual_col: Optional[str] = None    # 子弹图：实际值列
    target_col: Optional[str] = None    # 子弹图/仪表盘：目标值列
    source_col: Optional[str] = None    # 桑基图：来源节点列
    province_col: Optional[str] = None  # 地理地图：省份/地区列
    path_cols: Optional[List[str]] = None  # 旭日图：层级路径列列表
    measure_col: Optional[str] = None   # 瀑布图：类型列（relative/total/absolute）


@dataclass
class ChartInference:
    """图表推断结果数据类"""
    chart_type: str
    column_mapping: ChartColumnMapping
    confidence: float
    reason: str
    needs_clarification: bool = False
    alternative_options: Dict[str, List[str]] = field(default_factory=dict)


@dataclass
class ClarificationQuestion:
    """追问问题数据类"""
    question_id: str
    question: str
    role: str
    options: List[str]
    default: Optional[str] = None
    multi_select: bool = False


@dataclass
class ChartClarification:
    """图表追问数据类"""
    chart_type: str
    questions: List[ClarificationQuestion]
    context: str


class ChartRecommender:
    """
    智能图表推荐引擎
    
    功能：
    1. 自动分析数据特征
    2. 基于规则计算图表适配分数
    3. 结合 LLM 进行智能推荐
    4. 生成推荐理由
    """
    
    CHART_INFO = {
        "histogram": {
            "name": "直方图",
            "description": "展示数值分布，适合查看数据集中趋势",
            "min_numeric": 1,
            "min_categorical": 0,
            "max_categories": 0,
        },
        "scatter": {
            "name": "散点图",
            "description": "展示两个变量之间的关系，适合发现相关性",
            "min_numeric": 2,
            "min_categorical": 0,
            "max_categories": 10,
        },
        "line": {
            "name": "折线图",
            "description": "展示趋势变化，适合时间序列数据",
            "min_numeric": 1,
            "min_categorical": 0,
            "max_categories": 0,
        },
        "bar": {
            "name": "条形图",
            "description": "对比分类数据，适合展示排名",
            "min_numeric": 1,
            "min_categorical": 1,
            "max_categories": 20,
        },
        "pie": {
            "name": "饼图",
            "description": "展示占比分布，适合少量分类",
            "min_numeric": 1,
            "min_categorical": 1,
            "max_categories": 8,
        },
        "boxplot": {
            "name": "箱线图",
            "description": "展示分布和异常值，适合对比分析",
            "min_numeric": 1,
            "min_categorical": 0,
            "max_categories": 10,
        },
        "heatmap": {
            "name": "热力图",
            "description": "展示相关性矩阵，适合多变量分析",
            "min_numeric": 2,
            "min_categorical": 0,
            "max_categories": 0,
        },
        "violin": {
            "name": "小提琴图",
            "description": "展示分布密度，适合对比分析",
            "min_numeric": 1,
            "min_categorical": 1,
            "max_categories": 10,
        },
        "kde": {
            "name": "核密度图",
            "description": "展示概率密度分布",
            "min_numeric": 1,
            "min_categorical": 0,
            "max_categories": 0,
        },
        "stacked_bar": {
            "name": "堆叠条形图",
            "description": "展示多分类占比对比",
            "min_numeric": 1,
            "min_categorical": 2,
            "max_categories": 15,
        },
        "grouped_bar": {
            "name": "分组条形图",
            "description": "展示多分类数值对比",
            "min_numeric": 1,
            "min_categorical": 2,
            "max_categories": 15,
        },
        "area": {
            "name": "面积图",
            "description": "展示累积趋势",
            "min_numeric": 1,
            "min_categorical": 0,
            "max_categories": 0,
        },
        "stacked_area": {
            "name": "堆叠面积图",
            "description": "展示多变量累积趋势",
            "min_numeric": 2,
            "min_categorical": 0,
            "max_categories": 0,
        },
        "radar": {
            "name": "雷达图",
            "description": "展示多维对比，适合指标评估",
            "min_numeric": 3,
            "min_categorical": 0,
            "max_categories": 10,
        },
        "pairplot": {
            "name": "配对图",
            "description": "展示多变量两两关系",
            "min_numeric": 2,
            "min_categorical": 0,
            "max_categories": 10,
        },
        "population_pyramid": {
            "name": "人口金字塔图",
            "description": "展示两个对立分组（如男/女）在各类别上的对比分布",
            "min_numeric": 2,
            "min_categorical": 1,
            "max_categories": 20,
        },
        "percent_stacked_bar": {
            "name": "百分比堆叠柱状图",
            "description": "展示各类别内部各分组的百分比构成",
            "min_numeric": 1,
            "min_categorical": 2,
            "max_categories": 15,
        },
        # ── ACHIEVING ─────────────────────────────────────────────────────────
        "bullet": {
            "name": "子弹图",
            "description": "对比实际值与目标值，并显示背景预警区间（差/中/好）",
            "min_numeric": 2,      # 实际值 + 目标值
            "min_categorical": 1,
            "max_categories": 15,
        },
        "gauge": {
            "name": "仪表盘",
            "description": "进度/完成率展示，含三色区间，支持多类别分面（最多6个）",
            "min_numeric": 1,
            "min_categorical": 0,
            "max_categories": 6,
        },
        # ── COMPOSITION ───────────────────────────────────────────────────────
        "waterfall": {
            "name": "瀑布图",
            "description": "展示数值从起点到终点的逐步增减演变",
            "min_numeric": 1,
            "min_categorical": 1,
            "max_categories": 20,
        },
        "sunburst": {
            "name": "旭日图",
            "description": "多级层级结构占比展示（需至少两级分类列）",
            "min_numeric": 1,
            "min_categorical": 2,
            "max_categories": 0,   # 不限
        },
        # ── FLOW ─────────────────────────────────────────────────────────────
        "sankey": {
            "name": "桑基图",
            "description": "展示节点间复杂流向及流量大小（来源列 + 目标列 + 数量列）",
            "min_numeric": 1,
            "min_categorical": 2,  # 来源列 + 目标列
            "max_categories": 30,
        },
        "funnel": {
            "name": "漏斗图",
            "description": "多阶段转化率分析，清晰展示各环节损耗",
            "min_numeric": 1,
            "min_categorical": 1,
            "max_categories": 10,
        },
        # ── DISTRIBUTION ─────────────────────────────────────────────────────
        "choropleth": {
            "name": "地理地图",
            "description": "中国省级行政区数值分布（含省份列；需 GeoJSON，缺失时降级为条形图）",
            "min_numeric": 1,
            "min_categorical": 1,
            "max_categories": 34,  # 中国省级行政区数量上限
        },
        # ── CORRELATION ──────────────────────────────────────────────────────
        "correlation_heatmap": {
            "name": "相关性热力矩阵",
            "description": "多变量间相关系数可视化，支持 pearson/spearman/kendall",
            "min_numeric": 2,
            "min_categorical": 0,
            "max_categories": 0,
        },
    }

    # ── 分析逻辑 → 图表偏好加分表 ────────────────────────────────────────────
    # 当 recommend_charts() 收到 logic_pattern 参数时，对特定图表类型追加分数，
    # 使推荐结果与用户分析意图更精准对齐。
    LOGIC_CHART_BOOST: dict = {
        "ACHIEVING": {
            # 专业首选
            "bullet":      0.55,   # 实际 vs 目标 + 预警区间，最直接
            "gauge":       0.45,   # 进度表盘，直观易读
            # 通用补充
            "bar":         0.25,
            "grouped_bar": 0.30,
            "radar":       0.20,
            "line":        0.10,
        },
        "COMPOSITION": {
            # 专业首选
            "waterfall":          0.55,  # 增减演变，最能体现结构变化
            "sunburst":           0.50,  # 多层级构成
            # 通用补充
            "pie":                0.30,
            "stacked_bar":        0.35,
            "percent_stacked_bar": 0.40,
            "area":               0.20,
            "stacked_area":       0.30,
        },
        "FLOW": {
            # 专业首选
            "sankey":  0.60,  # 复杂流向，最具表达力
            "funnel":  0.55,  # 转化漏斗，阶段损耗清晰
            # 通用补充
            "bar":     0.15,
            "line":    0.10,
            "pie":     0.05,
        },
        "DISTRIBUTION": {
            # 专业首选
            "choropleth": 0.40,  # 地理分布（有省份列时）
            # 通用补充
            "histogram":  0.45,
            "boxplot":    0.45,
            "violin":     0.40,
            "kde":        0.35,
            "scatter":    0.15,
        },
        "TREND": {
            # 通用（趋势类无专属专业图表）
            "line":         0.50,
            "area":         0.40,
            "stacked_area": 0.30,
            "scatter":      0.15,
        },
        "CORRELATION": {
            # 专业首选
            "correlation_heatmap": 0.60,  # 精确量化多变量相关系数
            # 通用补充
            "scatter":   0.45,
            "heatmap":   0.30,   # 降低，避免与 correlation_heatmap 重复
            "pairplot":  0.40,
            "radar":     0.25,
        },
    }

    CHART_REQUIREMENTS = {
        "histogram": {
            "required_roles": ["values"],
            "optional_roles": [],
            "role_descriptions": {
                "values": "要分析分布的数值列"
            }
        },
        "scatter": {
            "required_roles": ["x_axis", "y_axis"],
            "optional_roles": ["color", "size"],
            "role_descriptions": {
                "x_axis": "X轴数值列",
                "y_axis": "Y轴数值列",
                "color": "颜色分组列（可选）",
                "size": "点大小映射列（可选）"
            }
        },
        "line": {
            "required_roles": ["x_axis", "y_axis"],
            "optional_roles": ["legend"],
            "role_descriptions": {
                "x_axis": "X轴（通常是时间或顺序）",
                "y_axis": "Y轴数值列",
                "legend": "图例分组列（可选）"
            }
        },
        "bar": {
            "required_roles": ["x_axis", "y_axis"],
            "optional_roles": ["legend"],
            "role_descriptions": {
                "x_axis": "分类列（条形类别）",
                "y_axis": "数值列（条形高度）",
                "legend": "图例分组列（可选）"
            }
        },
        "pie": {
            "required_roles": ["category", "values"],
            "optional_roles": [],
            "role_descriptions": {
                "category": "分类列（饼图扇区）",
                "values": "数值列（扇区大小）"
            }
        },
        "boxplot": {
            "required_roles": ["values"],
            "optional_roles": ["category"],
            "role_descriptions": {
                "values": "要分析分布的数值列",
                "category": "分组列（可选）"
            }
        },
        "heatmap": {
            "required_roles": ["values"],
            "optional_roles": [],
            "role_descriptions": {
                "values": "要分析相关性的数值列（多个）"
            }
        },
        "violin": {
            "required_roles": ["values", "category"],
            "optional_roles": [],
            "role_descriptions": {
                "values": "要分析分布的数值列",
                "category": "分组列"
            }
        },
        "kde": {
            "required_roles": ["values"],
            "optional_roles": [],
            "role_descriptions": {
                "values": "要分析密度的数值列"
            }
        },
        "stacked_bar": {
            "required_roles": ["x_axis", "y_axis", "legend"],
            "optional_roles": [],
            "role_descriptions": {
                "x_axis": "主分类列",
                "y_axis": "数值列",
                "legend": "堆叠分组列"
            }
        },
        "grouped_bar": {
            "required_roles": ["x_axis", "y_axis", "legend"],
            "optional_roles": [],
            "role_descriptions": {
                "x_axis": "主分类列",
                "y_axis": "数值列",
                "legend": "分组列"
            }
        },
        "area": {
            "required_roles": ["x_axis", "y_axis"],
            "optional_roles": ["legend"],
            "role_descriptions": {
                "x_axis": "X轴（通常是时间）",
                "y_axis": "Y轴数值列",
                "legend": "图例分组列（可选）"
            }
        },
        "stacked_area": {
            "required_roles": ["x_axis", "values"],
            "optional_roles": ["legend"],
            "role_descriptions": {
                "x_axis": "X轴（通常是时间）",
                "values": "数值列（多个）",
                "legend": "图例分组列"
            }
        },
        "radar": {
            "required_roles": ["values"],
            "optional_roles": ["category"],
            "role_descriptions": {
                "values": "各维度的数值列（多个）",
                "category": "分组列（可选）"
            }
        },
        "pairplot": {
            "required_roles": ["values"],
            "optional_roles": ["color"],
            "role_descriptions": {
                "values": "要分析两两关系的数值列（多个）",
                "color": "颜色分组列（可选）"
            }
        },
        "population_pyramid": {
            "required_roles": ["category"],
            "optional_roles": ["left_col", "right_col", "group_col", "value_col"],
            "role_descriptions": {
                "category":  "类别列（如年龄段），Y 轴",
                "left_col":  "【宽表】左侧数值列（如男性人数）",
                "right_col": "【宽表】右侧数值列（如女性人数）",
                "group_col": "【长表】分组列（如性别，恰好含2个值），自动 pivot 到宽表",
                "value_col": "【长表】数量/人口列",
            }
        },
        "percent_stacked_bar": {
            "required_roles": ["x_axis", "y_axis", "legend"],
            "optional_roles": [],
            "role_descriptions": {
                "x_axis": "主分类列",
                "y_axis": "数值列",
                "legend": "堆叠分组列",
            }
        },
        # ── ACHIEVING ─────────────────────────────────────────────────────────
        "bullet": {
            "required_roles": ["category", "actual", "target"],
            "optional_roles": [],
            "role_descriptions": {
                "category": "类别列（每行一个指标或部门）",
                "actual":   "实际值列",
                "target":   "目标值列",
            },
        },
        "gauge": {
            "required_roles": ["value"],
            "optional_roles": ["target", "group"],
            "role_descriptions": {
                "value":  "实际值/完成量列",
                "target": "目标值列（可选；缺省时以最大值为满量程）",
                "group":  "分面分组列（可选；最多6个）",
            },
        },
        # ── COMPOSITION ───────────────────────────────────────────────────────
        "waterfall": {
            "required_roles": ["category", "value"],
            "optional_roles": ["measure"],
            "role_descriptions": {
                "category": "类别列（X 轴各节点名称）",
                "value":    "数值列（正值=增加，负值=减少）",
                "measure":  "类型列（可选；值为 relative/total/absolute）",
            },
        },
        "sunburst": {
            "required_roles": ["path_cols", "value"],
            "optional_roles": [],
            "role_descriptions": {
                "path_cols": "层级路径列列表（从外到内，如 [大类, 中类, 小类]）",
                "value":     "数值列（决定扇区大小）",
            },
        },
        # ── FLOW ─────────────────────────────────────────────────────────────
        "sankey": {
            "required_roles": ["source", "target", "value"],
            "optional_roles": [],
            "role_descriptions": {
                "source": "来源节点列",
                "target": "目标节点列",
                "value":  "流量/数量列",
            },
        },
        "funnel": {
            "required_roles": ["stage", "value"],
            "optional_roles": ["group"],
            "role_descriptions": {
                "stage": "阶段列（Y 轴，保持数据原始顺序）",
                "value": "各阶段数量列",
                "group": "分组列（可选；多系列漏斗）",
            },
        },
        # ── DISTRIBUTION ─────────────────────────────────────────────────────
        "choropleth": {
            "required_roles": ["province", "value"],
            "optional_roles": [],
            "role_descriptions": {
                "province": "省份/地区名称列（支持简称，如'北京'、'广东'）",
                "value":    "数值列（填充颜色深浅）",
            },
        },
        # ── CORRELATION ──────────────────────────────────────────────────────
        "correlation_heatmap": {
            "required_roles": ["values"],
            "optional_roles": ["method"],
            "role_descriptions": {
                "values": "参与计算的数值列列表（至少 2 列，最多 20 列）",
                "method": "相关系数方法（可选；pearson/spearman/kendall，默认 pearson）",
            },
        },
    }
    
    TABLE_INFO = {
        "basic_stats": {
            "name": "基础统计表",
            "description": "显示均值、标准差、最小最大值等",
            "min_numeric": 1,
        },
        "crosstab": {
            "name": "交叉表",
            "description": "两个分类变量的频数统计",
            "min_categorical": 2,
        },
        "pivot": {
            "name": "透视表",
            "description": "按分类汇总数值",
            "min_numeric": 1,
            "min_categorical": 1,
        },
        "groupby": {
            "name": "分组汇总表",
            "description": "按分类统计数值",
            "min_numeric": 1,
            "min_categorical": 1,
        },
        "sorted": {
            "name": "排序表",
            "description": "按某列排序的数据",
            "min_numeric": 1,
        },
        "correlation": {
            "name": "相关性表",
            "description": "数值列相关系数矩阵",
            "min_numeric": 2,
        },
        "comparison": {
            "name": "对比表",
            "description": "多指标统计对比",
            "min_numeric": 2,
        },
        "trend": {
            "name": "趋势表",
            "description": "时间序列数据",
            "min_numeric": 1,
        },
    }
    
    def __init__(self, use_llm: bool = True):
        """
        初始化推荐引擎
        
        Args:
            use_llm: 是否使用 LLM 增强推荐
        """
        self.use_llm = use_llm
        self.client = None
        
        if use_llm:
            try:
                api_key = os.getenv("DEEPSEEK_API_KEY")
                api_base = os.getenv("DEEPSEEK_API_BASE")
                if api_key and api_base:
                    self.client = OpenAI(api_key=api_key, base_url=api_base)
                    logger.info("LLM 客户端初始化成功")
            except Exception as e:
                logger.warning(f"LLM 客户端初始化失败: {str(e)}")
    
    def analyze_column(self, df: pd.DataFrame, col: str) -> ColumnFeatures:
        """
        分析单列特征
        
        Args:
            df: 数据框
            col: 列名
        
        Returns:
            列特征对象
        """
        series = df[col]
        dtype = str(series.dtype)
        
        is_numeric = pd.api.types.is_numeric_dtype(series)
        is_categorical = pd.api.types.is_object_dtype(series) or pd.api.types.is_categorical_dtype(series)
        is_datetime = pd.api.types.is_datetime64_any_dtype(series)
        
        unique_count = series.nunique()
        unique_ratio = unique_count / len(series) if len(series) > 0 else 0
        missing_ratio = series.isna().sum() / len(series) if len(series) > 0 else 0
        
        features = ColumnFeatures(
            name=col,
            dtype=dtype,
            is_numeric=is_numeric,
            is_categorical=is_categorical,
            is_datetime=is_datetime,
            unique_count=unique_count,
            unique_ratio=unique_ratio,
            missing_ratio=missing_ratio,
        )
        
        if is_numeric:
            data = series.dropna()
            if len(data) > 2:
                try:
                    features.skewness = float(stats.skew(data))
                    features.kurtosis = float(stats.kurtosis(data))
                    
                    Q1 = data.quantile(0.25)
                    Q3 = data.quantile(0.75)
                    IQR = Q3 - Q1
                    outlier_count = ((data < Q1 - 1.5 * IQR) | (data > Q3 + 1.5 * IQR)).sum()
                    features.has_outliers = outlier_count > 0
                except Exception:
                    pass
        
        return features
    
    def _detect_datetime_columns(self, df: pd.DataFrame) -> List[str]:
        """
        智能检测时间列
        
        检测策略：
        1. pandas datetime64 类型
        2. 列名关键词（date, time, year, 日期, 时间, 年, 月）
        3. 字符串日期格式采样检测
        4. 整数年份范围检测（1900-2100）
        
        Args:
            df: 数据框
        
        Returns:
            时间列名列表
        """
        datetime_cols = []
        
        datetime_cols.extend(df.select_dtypes(include=['datetime64']).columns.tolist())
        
        time_keywords = [
            'date', 'time', 'year', 'month', 'day', 'week', 'quarter',
            '日期', '时间', '年', '月', '日', '周', '季度',
            'timestamp', 'datetime'
        ]
        
        for col in df.columns:
            if col in datetime_cols:
                continue
            
            col_lower = col.lower()
            if any(kw in col_lower for kw in time_keywords):
                datetime_cols.append(col)
                continue
            
            series = df[col].dropna()
            if len(series) == 0:
                continue
            
            if pd.api.types.is_string_dtype(series) or pd.api.types.is_object_dtype(series):
                sample = series.head(20)
                try:
                    parsed = pd.to_datetime(sample, errors='coerce')
                    if parsed.notna().sum() >= len(sample) * 0.8:
                        datetime_cols.append(col)
                        continue
                except Exception:
                    pass
            
            if pd.api.types.is_numeric_dtype(series):
                sample_vals = series.head(100)
                if sample_vals.min() >= 1900 and sample_vals.max() <= 2100:
                    unique_count = series.nunique()
                    if unique_count >= 2 and unique_count <= 300:
                        datetime_cols.append(col)
        
        return list(dict.fromkeys(datetime_cols))
    
    def analyze_data(self, df: pd.DataFrame) -> DataFeatures:
        """
        分析数据集特征
        
        Args:
            df: 数据框
        
        Returns:
            数据特征对象
        """
        numeric_cols = df.select_dtypes(include=['number']).columns.tolist()
        categorical_cols = df.select_dtypes(include=['object', 'category']).columns.tolist()
        datetime_cols = self._detect_datetime_columns(df)
        
        column_features = {}
        for col in df.columns:
            column_features[col] = self.analyze_column(df, col)
        
        correlation_matrix = None
        strong_correlation_pairs = []
        has_strong_correlations = False
        
        if len(numeric_cols) >= 2:
            try:
                correlation_matrix = df[numeric_cols].corr()
                
                for i, col1 in enumerate(numeric_cols):
                    for col2 in numeric_cols[i+1:]:
                        corr_value = abs(correlation_matrix.loc[col1, col2])
                        if corr_value > 0.5:
                            strong_correlation_pairs.append((col1, col2, corr_value))
                
                has_strong_correlations = len(strong_correlation_pairs) > 0
            except Exception:
                pass
        
        features = DataFeatures(
            row_count=len(df),
            col_count=len(df.columns),
            numeric_cols=numeric_cols,
            categorical_cols=categorical_cols,
            datetime_cols=datetime_cols,
            column_features=column_features,
            correlation_matrix=correlation_matrix,
            has_strong_correlations=has_strong_correlations,
            strong_correlation_pairs=strong_correlation_pairs,
        )
        
        logger.info(f"数据分析完成: {features.row_count} 行, {features.col_count} 列, "
                   f"{len(numeric_cols)} 数值列, {len(categorical_cols)} 分类列")
        
        return features
    
    def calculate_chart_score(self, chart_type: str, features: DataFeatures) -> float:
        """
        计算图表适配分数
        
        Args:
            chart_type: 图表类型
            features: 数据特征
        
        Returns:
            适配分数 (0-1)
        """
        if chart_type not in self.CHART_INFO:
            return 0.0
        
        info = self.CHART_INFO[chart_type]
        score = 0.0
        
        n_numeric = len(features.numeric_cols)
        n_categorical = len(features.categorical_cols)
        
        if n_numeric < info.get("min_numeric", 0):
            return 0.0
        
        if n_categorical < info.get("min_categorical", 0):
            return 0.0
        
        if n_categorical > 0:
            max_cat = info.get("max_categories", float('inf'))
            if max_cat > 0:
                cat_unique = features.column_features.get(
                    features.categorical_cols[0], 
                    ColumnFeatures("", "", False, False, False, 0, 0, 0)
                ).unique_count
                
                if cat_unique > max_cat:
                    score -= 0.3
        
        score += 0.3
        
        if chart_type == "histogram":
            if n_numeric >= 1:
                score += 0.3
            if any(f.skewness and abs(f.skewness) > 1 for f in features.column_features.values() if f.is_numeric):
                score += 0.2
        
        elif chart_type == "scatter":
            if features.has_strong_correlations:
                score += 0.4
            if n_numeric >= 2:
                score += 0.2
        
        elif chart_type == "line":
            if features.datetime_cols:
                score += 0.4
            if features.row_count > 10:
                score += 0.2
        
        elif chart_type == "bar":
            if n_categorical >= 1 and n_numeric >= 1:
                score += 0.4
                cat_unique = features.column_features.get(
                    features.categorical_cols[0],
                    ColumnFeatures("", "", False, False, False, 0, 0, 0)
                ).unique_count
                if 3 <= cat_unique <= 15:
                    score += 0.2
        
        elif chart_type == "pie":
            if n_categorical >= 1 and n_numeric >= 1:
                cat_unique = features.column_features.get(
                    features.categorical_cols[0],
                    ColumnFeatures("", "", False, False, False, 0, 0, 0)
                ).unique_count
                if 2 <= cat_unique <= 8:
                    score += 0.5
        
        elif chart_type == "boxplot":
            if n_numeric >= 1:
                score += 0.3
            if any(f.has_outliers for f in features.column_features.values() if f.is_numeric):
                score += 0.3
        
        elif chart_type == "heatmap":
            if n_numeric >= 3:
                score += 0.3
            if features.has_strong_correlations:
                score += 0.3
        
        elif chart_type == "violin":
            if n_categorical >= 1 and n_numeric >= 1:
                score += 0.4
        
        elif chart_type == "kde":
            if n_numeric >= 1:
                score += 0.4
        
        elif chart_type in ["stacked_bar", "grouped_bar"]:
            if n_categorical >= 2 and n_numeric >= 1:
                score += 0.4
        
        elif chart_type in ["area", "stacked_area"]:
            if features.datetime_cols:
                score += 0.4
            if n_numeric >= 2:
                score += 0.2
        
        elif chart_type == "radar":
            if n_numeric >= 3:
                score += 0.3
            if n_categorical >= 1:
                score += 0.2
        
        elif chart_type == "pairplot":
            if n_numeric >= 3:
                score += 0.4
            if features.has_strong_correlations:
                score += 0.2

        elif chart_type == "population_pyramid":
            all_col_names = " ".join(
                features.numeric_cols + features.categorical_cols
            ).lower()
            gender_kws = ["性别", "gender", "sex", "male", "female", "男", "女"]
            age_kws    = ["年龄", "age", "年龄段", "年龄组", "age_group", "agegroup"]
            has_gender = any(kw in all_col_names for kw in gender_kws)
            has_age    = any(kw in all_col_names for kw in age_kws)

            # 宽表格式：2+ 数值列 + 1+ 分类列
            if n_numeric >= 2 and n_categorical >= 1:
                score += 0.4
            # 长表格式：恰好有含2个值的分类列 + 1+ 数值列
            elif n_numeric >= 1 and n_categorical >= 1:
                for cat_col in features.categorical_cols:
                    feat = features.column_features.get(cat_col)
                    if feat and feat.unique_count == 2:
                        score += 0.4
                        break

            # 关键词加分：检测到性别/年龄相关列名
            if has_gender:
                score += 0.3
            if has_age:
                score += 0.2

        elif chart_type == "percent_stacked_bar":
            if n_categorical >= 2 and n_numeric >= 1:
                score += 0.4

        # ── 新增专业图表评分 ──────────────────────────────────────────────────

        elif chart_type == "bullet":
            # 需要：分类列 + 至少2个数值列（实际 + 目标）
            if n_numeric >= 2 and n_categorical >= 1:
                score += 0.4
            # 列名含"实际/目标/完成/达成"时额外加分
            all_col_names = " ".join(features.numeric_cols + features.categorical_cols).lower()
            target_kws = ["目标", "target", "plan", "计划", "预算", "budget"]
            actual_kws = ["实际", "actual", "完成", "达成", "result"]
            if any(kw in all_col_names for kw in target_kws) and \
               any(kw in all_col_names for kw in actual_kws):
                score += 0.2
            # 适合中等行数（5-50 个类别）
            if n_categorical >= 1:
                cat_feat = features.column_features.get(
                    features.categorical_cols[0],
                    ColumnFeatures("", "", False, False, False, 0, 0, 0)
                )
                if 3 <= cat_feat.unique_count <= 15:
                    score += 0.1

        elif chart_type == "gauge":
            # 主要适合：聚合后单一进度指标，或少量类别分面
            if n_numeric >= 1:
                score += 0.3
            # 有目标/完成率类列时加分
            all_col_names = " ".join(features.numeric_cols).lower()
            if any(kw in all_col_names for kw in ["完成率", "达成率", "rate", "ratio", "pct", "percent"]):
                score += 0.3
            # 类别数 ≤ 6 时适合分面展示
            if n_categorical >= 1:
                cat_feat = features.column_features.get(
                    features.categorical_cols[0],
                    ColumnFeatures("", "", False, False, False, 0, 0, 0)
                )
                if 1 <= cat_feat.unique_count <= 6:
                    score += 0.15

        elif chart_type == "waterfall":
            # 需要：分类列 + 数值列
            if n_categorical >= 1 and n_numeric >= 1:
                score += 0.3
            # 数值列含正负混合值时（增减演变场景）加分
            for col in features.numeric_cols[:3]:
                feat = features.column_features.get(col)
                if feat and feat.is_numeric:
                    # skewness 接近 0 且有负值可能时加分（增减混合）
                    if feat.skewness is not None and abs(feat.skewness) < 1.5:
                        score += 0.15
                    break
            # 行数适中（3-25 个节点）
            if 3 <= features.row_count <= 25:
                score += 0.1

        elif chart_type == "sunburst":
            # 需要：≥2 个分类列 + 1 个数值列
            if n_categorical >= 2 and n_numeric >= 1:
                score += 0.4
            # ≥3 个分类列时进一步加分（多层级）
            if n_categorical >= 3:
                score += 0.15

        elif chart_type == "sankey":
            # 需要：≥2 个分类列 + 1 个数值列
            if n_categorical >= 2 and n_numeric >= 1:
                score += 0.35
            # 两个分类列的唯一值数量适中（≥2 且不过多）时加分
            if n_categorical >= 2:
                src_feat = features.column_features.get(
                    features.categorical_cols[0],
                    ColumnFeatures("", "", False, False, False, 0, 0, 0)
                )
                tgt_feat = features.column_features.get(
                    features.categorical_cols[1],
                    ColumnFeatures("", "", False, False, False, 0, 0, 0)
                )
                if 2 <= src_feat.unique_count <= 20 and 2 <= tgt_feat.unique_count <= 20:
                    score += 0.2

        elif chart_type == "funnel":
            # 需要：分类列 + 数值列
            if n_categorical >= 1 and n_numeric >= 1:
                score += 0.3
            # 列名含"阶段/步骤/漏斗/环节/转化"时加分
            all_col_names = " ".join(features.categorical_cols).lower()
            funnel_kws = ["阶段", "步骤", "环节", "stage", "step", "phase", "转化", "funnel"]
            if any(kw in all_col_names for kw in funnel_kws):
                score += 0.25
            # 分类唯一值 ≤ 8 且行数较少时适合漏斗
            if n_categorical >= 1:
                cat_feat = features.column_features.get(
                    features.categorical_cols[0],
                    ColumnFeatures("", "", False, False, False, 0, 0, 0)
                )
                if 2 <= cat_feat.unique_count <= 8:
                    score += 0.1

        elif chart_type == "choropleth":
            # 需要：省份列 + 数值列
            if n_categorical >= 1 and n_numeric >= 1:
                # 检测分类列名是否含地理关键词
                geo_kws = ["省", "市", "区", "地区", "province", "region", "city",
                           "location", "地方", "行政区", "城市"]
                cat_col_names = " ".join(features.categorical_cols).lower()
                if any(kw in cat_col_names for kw in geo_kws):
                    score += 0.45  # 明确地理列时强力加分
                else:
                    score += 0.1   # 无地理信号，保守评分
            # 唯一值数量在省级范围（≥4 且 ≤ 34）
            if n_categorical >= 1:
                cat_feat = features.column_features.get(
                    features.categorical_cols[0],
                    ColumnFeatures("", "", False, False, False, 0, 0, 0)
                )
                if 4 <= cat_feat.unique_count <= 34:
                    score += 0.1

        elif chart_type == "correlation_heatmap":
            # 需要：≥2 个数值列
            if n_numeric >= 2:
                score += 0.3
            # 数值列越多，热力矩阵越有价值
            if n_numeric >= 4:
                score += 0.2
            if n_numeric >= 6:
                score += 0.1
            # 有强相关性时加分
            if features.has_strong_correlations:
                score += 0.25

        return min(1.0, max(0.0, score))
    
    def calculate_table_score(self, table_type: str, features: DataFeatures) -> float:
        """
        计算表格适配分数
        
        Args:
            table_type: 表格类型
            features: 数据特征
        
        Returns:
            适配分数 (0-1)
        """
        if table_type not in self.TABLE_INFO:
            return 0.0
        
        info = self.TABLE_INFO[table_type]
        score = 0.0
        
        n_numeric = len(features.numeric_cols)
        n_categorical = len(features.categorical_cols)
        
        if n_numeric < info.get("min_numeric", 0):
            return 0.0
        
        if n_categorical < info.get("min_categorical", 0):
            return 0.0
        
        score += 0.4
        
        if table_type == "basic_stats":
            if n_numeric >= 1:
                score += 0.4
        
        elif table_type == "crosstab":
            if n_categorical >= 2:
                score += 0.4
        
        elif table_type in ["pivot", "groupby"]:
            if n_categorical >= 1 and n_numeric >= 1:
                score += 0.4
        
        elif table_type == "sorted":
            if n_numeric >= 1:
                score += 0.3
        
        elif table_type == "correlation":
            if n_numeric >= 2:
                score += 0.3
            if features.has_strong_correlations:
                score += 0.2
        
        elif table_type == "comparison":
            if n_numeric >= 2:
                score += 0.4
        
        elif table_type == "trend":
            if features.datetime_cols:
                score += 0.4
        
        return min(1.0, max(0.0, score))
    
    def generate_reason(self, chart_type: str, features: DataFeatures, score: float) -> str:
        """
        生成推荐理由
        
        Args:
            chart_type: 图表类型
            features: 数据特征
            score: 适配分数
        
        Returns:
            推荐理由文本
        """
        info = self.CHART_INFO.get(chart_type, {})
        name = info.get("name", chart_type)
        desc = info.get("description", "")
        
        reasons = []
        
        if score >= 0.8:
            reasons.append(f"✓ {name}非常适合当前数据")
        elif score >= 0.6:
            reasons.append(f"○ {name}适合当前数据")
        else:
            reasons.append(f"△ {name}基本可用")
        
        reasons.append(desc)
        
        if chart_type == "histogram" and features.numeric_cols:
            reasons.append(f"可分析 {features.numeric_cols[0]} 的分布情况")
        
        elif chart_type == "scatter" and len(features.numeric_cols) >= 2:
            reasons.append(f"可分析 {features.numeric_cols[0]} 与 {features.numeric_cols[1]} 的关系")
            if features.has_strong_correlations:
                reasons.append("数据存在较强相关性")
        
        elif chart_type == "bar" and features.categorical_cols and features.numeric_cols:
            reasons.append(f"可对比不同 {features.categorical_cols[0]} 的 {features.numeric_cols[0]}")
        
        elif chart_type == "heatmap" and len(features.numeric_cols) >= 2:
            reasons.append(f"可分析 {len(features.numeric_cols)} 个数值变量间的相关性")
        
        return "；".join(reasons)
    
    def recommend_charts(self,
                         df: pd.DataFrame,
                         query: Optional[str] = None,
                         max_results: int = None,
                         logic_pattern: Optional[str] = None) -> List[ChartRecommendation]:
        """
        推荐图表类型

        Args:
            df: 数据框
            query: 用户查询（可选，用于 LLM 增强）
            max_results: 最大返回数量
            logic_pattern: 分析逻辑模式（来自路由器），取值为 LogicPattern 枚举值。
                           若提供，对该模式偏好的图表类型追加分数，使推荐更精准。

        Returns:
            ChartRecommendation 列表，按分数降序排列
        """
        max_results = max_results or Config.RECOMMEND_MAX_CHARTS
        features = self.analyze_data(df)

        # 获取当前 logic_pattern 对应的加分表（若无则空 dict）
        boost_map: dict = {}
        if logic_pattern:
            boost_map = self.LOGIC_CHART_BOOST.get(logic_pattern.upper(), {})

        recommendations = []

        for chart_type in self.CHART_INFO:
            score = self.calculate_chart_score(chart_type, features)

            # 应用分析逻辑加分（上限 1.0）
            if boost_map and chart_type in boost_map:
                score = min(1.0, score + boost_map[chart_type])

            if score >= Config.RECOMMEND_MIN_SCORE:
                reason = self.generate_reason(chart_type, features, score)

                required_cols = []
                suggested_cols = {}

                info = self.CHART_INFO[chart_type]

                if info["min_numeric"] > 0 and features.numeric_cols:
                    required_cols.extend(features.numeric_cols[:info["min_numeric"]])
                    suggested_cols["numeric"] = features.numeric_cols[0]

                if info["min_categorical"] > 0 and features.categorical_cols:
                    required_cols.extend(features.categorical_cols[:info["min_categorical"]])
                    suggested_cols["categorical"] = features.categorical_cols[0]

                recommendations.append(ChartRecommendation(
                    chart_type=chart_type,
                    score=score,
                    reason=reason,
                    required_columns=required_cols,
                    suggested_columns=suggested_cols,
                    priority=int(score * 10),
                ))

        recommendations.sort(key=lambda x: x.score, reverse=True)

        if query and self.client:
            recommendations = self._enhance_with_llm(query, features, recommendations)

        return recommendations[:max_results]
    
    def recommend_tables(self,
                         df: pd.DataFrame,
                         max_results: int = None) -> List[TableRecommendation]:
        """
        推荐表格类型
        
        Args:
            df: 数据框
            max_results: 最大返回数量
        
        Returns:
            推荐列表
        """
        max_results = max_results or Config.RECOMMEND_MAX_TABLES
        features = self.analyze_data(df)
        
        recommendations = []
        
        for table_type in self.TABLE_INFO:
            score = self.calculate_table_score(table_type, features)
            
            if score >= Config.RECOMMEND_MIN_SCORE:
                info = self.TABLE_INFO[table_type]
                
                required_cols = []
                if info.get("min_numeric", 0) > 0 and features.numeric_cols:
                    required_cols.extend(features.numeric_cols[:info["min_numeric"]])
                if info.get("min_categorical", 0) > 0 and features.categorical_cols:
                    required_cols.extend(features.categorical_cols[:info["min_categorical"]])
                
                recommendations.append(TableRecommendation(
                    table_type=table_type,
                    score=score,
                    reason=f"{info['name']}: {info['description']}",
                    required_columns=required_cols,
                ))
        
        recommendations.sort(key=lambda x: x.score, reverse=True)
        return recommendations[:max_results]
    
    def get_chart_requirements(self, chart_type: str) -> Dict[str, Any]:
        """
        获取图表所需的列属性
        
        Args:
            chart_type: 图表类型
        
        Returns:
            图表需求字典
        """
        return self.CHART_REQUIREMENTS.get(chart_type, {
            "required_roles": [],
            "optional_roles": [],
            "role_descriptions": {}
        })
    
    def infer_column_mapping(self,
                             chart_type: str,
                             df: pd.DataFrame,
                             query: Optional[str] = None) -> ChartInference:
        """
        使用 LLM 智能推断图表的列映射
        
        Args:
            chart_type: 图表类型
            df: 数据框
            query: 用户查询（可选）
        
        Returns:
            图表推断结果
        """
        features = self.analyze_data(df)
        requirements = self.get_chart_requirements(chart_type)
        chart_info = self.CHART_INFO.get(chart_type, {})
        
        if not requirements["required_roles"]:
            mapping = ChartColumnMapping()
            if features.numeric_cols:
                mapping.values = features.numeric_cols[:3]
            return ChartInference(
                chart_type=chart_type,
                column_mapping=mapping,
                confidence=1.0,
                reason="该图表类型无需特定列映射",
                needs_clarification=False
            )
        
        if not self.client:
            mapping = self._default_column_mapping(chart_type, features)
            return ChartInference(
                chart_type=chart_type,
                column_mapping=mapping,
                confidence=0.5,
                reason="使用默认列映射（LLM 不可用）",
                needs_clarification=True,
                alternative_options=self._get_alternative_options(chart_type, features)
            )
        
        try:
            prompt = self._build_inference_prompt(chart_type, features, query)
            
            response = self.client.chat.completions.create(
                model=get_model(ModelRole.STRUCT_JSON),
                messages=[
                    {"role": "system", "content": "你是数据可视化专家，能够准确判断图表所需的列映射。"},
                    {"role": "user", "content": prompt}
                ],
                temperature=0.3,
                timeout=get_timeout(ModelRole.STRUCT_JSON),
                max_tokens=800,
                response_format={"type": "json_object"},
            )
            
            import json
            result_text = extract_json_text(response.choices[0].message.content.strip())
            result = json.loads(result_text)
            
            mapping = ChartColumnMapping(
                x_axis=result.get("x_axis"),
                y_axis=result.get("y_axis"),
                z_axis=result.get("z_axis"),
                legend=result.get("legend"),
                color=result.get("color"),
                size=result.get("size"),
                category=result.get("category"),
                values=result.get("values")
            )
            
            confidence = result.get("confidence", 0.8)
            reason = result.get("reason", "")
            
            needs_clarification = confidence < 0.7
            
            return ChartInference(
                chart_type=chart_type,
                column_mapping=mapping,
                confidence=confidence,
                reason=reason,
                needs_clarification=needs_clarification,
                alternative_options=self._get_alternative_options(chart_type, features)
            )
            
        except Exception as e:
            logger.warning(f"LLM 推断失败: {str(e)}")
            mapping = self._default_column_mapping(chart_type, features)
            return ChartInference(
                chart_type=chart_type,
                column_mapping=mapping,
                confidence=0.5,
                reason=f"推断失败，使用默认映射: {str(e)}",
                needs_clarification=True,
                alternative_options=self._get_alternative_options(chart_type, features)
            )
    
    def _build_inference_prompt(self,
                                chart_type: str,
                                features: DataFeatures,
                                query: Optional[str]) -> str:
        """构建推断提示词"""
        requirements = self.get_chart_requirements(chart_type)
        chart_info = self.CHART_INFO.get(chart_type, {})
        
        role_desc = "\n".join([
            f"- {role}: {desc}" 
            for role, desc in requirements["role_descriptions"].items()
        ])
        
        prompt = f"""你是一个数据可视化专家。请根据数据特征和用户需求，为 {chart_info.get('name', chart_type)} 推断最合适的列映射。

【图表类型】
{chart_info.get('name', chart_type)}: {chart_info.get('description', '')}

【需要的列角色】
必需角色: {requirements['required_roles']}
可选角色: {requirements['optional_roles']}

角色说明:
{role_desc}

【数据特征】
- 行数: {features.row_count}
- 数值列: {', '.join(features.numeric_cols) if features.numeric_cols else '无'}
- 分类列: {', '.join(features.categorical_cols) if features.categorical_cols else '无'}
- 日期列: {', '.join(features.datetime_cols) if features.datetime_cols else '无'}
"""
        
        if query:
            prompt += f"""
【用户需求】
{query}
"""
        
        if features.has_strong_correlations:
            prompt += f"""
【强相关列对】
{', '.join([f"{p[0]}-{p[1]}({p[2]:.2f})" for p in features.strong_correlation_pairs[:3]])}
"""
        
        prompt += """
请根据以上信息，推断最合适的列映射，并给出置信度（0-1）。

返回 JSON 格式：
{
  "x_axis": "列名或null",
  "y_axis": "列名或null",
  "legend": "列名或null",
  "color": "列名或null",
  "size": "列名或null",
  "category": "列名或null",
  "values": ["列名1", "列名2"] 或 null,
  "confidence": 0.85,
  "reason": "推断理由"
}

只返回 JSON，不要其他内容。"""
        
        return prompt
    
    def _default_column_mapping(self,
                                chart_type: str,
                                features: DataFeatures) -> ChartColumnMapping:
        """生成默认列映射"""
        mapping = ChartColumnMapping()
        
        numeric = features.numeric_cols
        categorical = features.categorical_cols
        datetime = features.datetime_cols
        
        if chart_type == "histogram":
            mapping.values = numeric[:1] if numeric else None
        
        elif chart_type == "scatter":
            mapping.x_axis = numeric[0] if len(numeric) > 0 else None
            mapping.y_axis = numeric[1] if len(numeric) > 1 else numeric[0] if numeric else None
            mapping.color = categorical[0] if categorical else None
        
        elif chart_type == "line":
            mapping.x_axis = datetime[0] if datetime else (categorical[0] if categorical else None)
            mapping.y_axis = numeric[0] if numeric else None
            mapping.legend = categorical[0] if categorical and not datetime else None
        
        elif chart_type == "bar":
            mapping.x_axis = categorical[0] if categorical else None
            mapping.y_axis = numeric[0] if numeric else None
            mapping.legend = categorical[1] if len(categorical) > 1 else None
        
        elif chart_type == "pie":
            mapping.category = categorical[0] if categorical else None
            mapping.values = numeric[:1] if numeric else None
        
        elif chart_type == "boxplot":
            mapping.values = numeric[:1] if numeric else None
            mapping.category = categorical[0] if categorical else None
        
        elif chart_type == "heatmap":
            mapping.values = numeric[:5] if numeric else None
        
        elif chart_type == "violin":
            mapping.values = numeric[:1] if numeric else None
            mapping.category = categorical[0] if categorical else None
        
        elif chart_type in ["stacked_bar", "grouped_bar"]:
            mapping.x_axis = categorical[0] if categorical else None
            mapping.y_axis = numeric[0] if numeric else None
            mapping.legend = categorical[1] if len(categorical) > 1 else None
        
        elif chart_type in ["area", "stacked_area"]:
            mapping.x_axis = datetime[0] if datetime else None
            mapping.y_axis = numeric[0] if numeric else None
            mapping.values = numeric[:3] if numeric else None
            mapping.legend = categorical[0] if categorical else None
        
        elif chart_type == "radar":
            mapping.values = numeric[:5] if numeric else None
            mapping.category = categorical[0] if categorical else None
        
        elif chart_type == "pairplot":
            mapping.values = numeric[:4] if numeric else None
            mapping.color = categorical[0] if categorical else None

        elif chart_type == "population_pyramid":
            # 优先检测长表格式：找恰好有2个唯一值的分类列（性别列）
            gender_col = None
            for cat_col in categorical:
                feat = features.column_features.get(cat_col)
                if feat and feat.unique_count == 2:
                    gender_col = cat_col
                    break

            if gender_col and numeric:
                # 长表格式：category_col=年龄段, group_col=性别, value_col=人口数
                other_cats = [c for c in categorical if c != gender_col]
                mapping.category  = other_cats[0] if other_cats else (categorical[0] if categorical else None)
                mapping.group_col = gender_col
                mapping.value_col = numeric[0]
            else:
                # 宽表格式：category_col=年龄段, left_col=男, right_col=女
                mapping.category  = categorical[0] if categorical else None
                mapping.left_col  = numeric[0] if len(numeric) > 0 else None
                mapping.right_col = numeric[1] if len(numeric) > 1 else None

        elif chart_type == "percent_stacked_bar":
            mapping.x_axis = categorical[0] if categorical else None
            mapping.y_axis = numeric[0] if numeric else None
            mapping.legend = categorical[1] if len(categorical) > 1 else None

        # ── 新增专业图表默认映射 ──────────────────────────────────────────────

        elif chart_type == "bullet":
            # 分类列 → category（各指标/部门）
            # 第一个数值列 → actual，第二个 → target
            mapping.category   = categorical[0] if categorical else None
            mapping.actual_col = numeric[0] if len(numeric) > 0 else None
            mapping.target_col = numeric[1] if len(numeric) > 1 else None

        elif chart_type == "gauge":
            # 第一个数值列 → value（实际值）
            # 第二个数值列 → target（目标值，可选）
            # 分类列 → 分面分组
            mapping.y_axis     = numeric[0] if numeric else None
            mapping.target_col = numeric[1] if len(numeric) > 1 else None
            mapping.legend     = categorical[0] if categorical else None

        elif chart_type == "waterfall":
            # 分类列 → 各节点名称（X 轴）
            # 第一个数值列 → 增减值
            mapping.category    = categorical[0] if categorical else None
            mapping.y_axis      = numeric[0] if numeric else None
            mapping.measure_col = None  # 默认无 measure 列（自动首尾设为 absolute）

        elif chart_type == "sunburst":
            # 取最多 3 个分类列作为层级路径
            mapping.path_cols = categorical[:3] if len(categorical) >= 2 else None
            mapping.y_axis    = numeric[0] if numeric else None

        elif chart_type == "sankey":
            # 第一个分类列 → source，第二个 → target
            # 第一个数值列 → 流量
            mapping.source_col = categorical[0] if len(categorical) > 0 else None
            mapping.target_col = categorical[1] if len(categorical) > 1 else None
            mapping.y_axis     = numeric[0] if numeric else None

        elif chart_type == "funnel":
            # 分类列 → 阶段（保持数据顺序）
            # 数值列 → 各阶段数量
            # 第二个分类列 → 可选分组（多系列漏斗）
            mapping.category = categorical[0] if categorical else None
            mapping.y_axis   = numeric[0] if numeric else None
            mapping.legend   = categorical[1] if len(categorical) > 1 else None

        elif chart_type == "choropleth":
            # 第一个分类列 → 省份/地区名称
            # 第一个数值列 → 填充值
            mapping.province_col = categorical[0] if categorical else None
            mapping.y_axis       = numeric[0] if numeric else None

        elif chart_type == "correlation_heatmap":
            # 取最多 10 个数值列参与相关系数计算
            mapping.values = numeric[:10] if numeric else None

        return mapping
    
    def _get_alternative_options(self,
                                 chart_type: str,
                                 features: DataFeatures) -> Dict[str, List[str]]:
        """获取备选列选项"""
        requirements = self.get_chart_requirements(chart_type)
        options = {}
        
        for role in requirements["required_roles"] + requirements["optional_roles"]:
            if role in ["x_axis", "y_axis", "z_axis", "size"]:
                options[role] = features.numeric_cols + features.datetime_cols
            elif role in ["legend", "color", "category"]:
                options[role] = features.categorical_cols
            elif role == "values":
                options[role] = features.numeric_cols
        
        return options
    
    def check_clarification_needed(self,
                                   chart_type: str,
                                   features: DataFeatures,
                                   inference: Optional[ChartInference] = None) -> bool:
        """
        检查是否需要追问
        
        Args:
            chart_type: 图表类型
            features: 数据特征
            inference: 推断结果（可选）
        
        Returns:
            是否需要追问
        """
        if inference and inference.needs_clarification:
            return True
        
        requirements = self.get_chart_requirements(chart_type)
        
        for role in requirements["required_roles"]:
            if role in ["x_axis", "y_axis", "z_axis", "size"]:
                if len(features.numeric_cols) > 2:
                    return True
            elif role in ["legend", "color", "category"]:
                if len(features.categorical_cols) > 1:
                    return True
            elif role == "values":
                if len(features.numeric_cols) > 3:
                    return True
        
        return False
    
    def generate_clarification_questions(self,
                                         chart_type: str,
                                         df: pd.DataFrame,
                                         inference: Optional[ChartInference] = None) -> ChartClarification:
        """
        生成追问问题
        
        Args:
            chart_type: 图表类型
            df: 数据框
            inference: 当前推断结果（可选）
        
        Returns:
            追问数据对象
        """
        features = self.analyze_data(df)
        requirements = self.get_chart_requirements(chart_type)
        chart_info = self.CHART_INFO.get(chart_type, {})
        
        questions = []
        question_id = 0
        
        current_mapping = inference.column_mapping if inference else self._default_column_mapping(chart_type, features)
        alternatives = inference.alternative_options if inference else self._get_alternative_options(chart_type, features)
        
        for role in requirements["required_roles"]:
            options = alternatives.get(role, [])
            if len(options) <= 1:
                continue
            
            current_value = getattr(current_mapping, role, None)
            if isinstance(current_value, list):
                current_value = current_value[0] if current_value else None
            
            role_desc = requirements["role_descriptions"].get(role, role)
            
            questions.append(ClarificationQuestion(
                question_id=f"{chart_type}_{role}_{question_id}",
                question=f"请选择{role_desc}：",
                role=role,
                options=options,
                default=current_value,
                multi_select=(role == "values")
            ))
            question_id += 1
        
        if len(requirements["optional_roles"]) > 0 and len(features.categorical_cols) > 0:
            for role in requirements["optional_roles"]:
                if role in ["legend", "color"]:
                    options = ["不使用"] + features.categorical_cols
                    questions.append(ClarificationQuestion(
                        question_id=f"{chart_type}_{role}_{question_id}",
                        question=f"是否使用分类列作为{requirements['role_descriptions'].get(role, role)}？",
                        role=role,
                        options=options,
                        default="不使用",
                        multi_select=False
                    ))
                    question_id += 1
        
        context = f"为生成「{chart_info.get('name', chart_type)}」，需要确认以下配置："
        
        return ChartClarification(
            chart_type=chart_type,
            questions=questions,
            context=context
        )
    
    def process_clarification_answers(self,
                                      chart_type: str,
                                      answers: Dict[str, Any],
                                      df: pd.DataFrame) -> ChartInference:
        """
        处理用户回答并生成最终推断
        
        Args:
            chart_type: 图表类型
            answers: 用户回答字典 {role: value}
            df: 数据框
        
        Returns:
            最终推断结果
        """
        mapping = ChartColumnMapping()
        
        for role, value in answers.items():
            if value and value != "不使用":
                if role == "values" and isinstance(value, str):
                    setattr(mapping, role, [value])
                else:
                    setattr(mapping, role, value)
        
        return ChartInference(
            chart_type=chart_type,
            column_mapping=mapping,
            confidence=1.0,
            reason="用户确认的列映射",
            needs_clarification=False
        )
    
    def recommend_with_inference(self,
                                 df: pd.DataFrame,
                                 query: Optional[str] = None,
                                 max_results: int = None) -> List[Dict[str, Any]]:
        """
        推荐图表并包含智能推断结果
        
        Args:
            df: 数据框
            query: 用户查询
            max_results: 最大返回数量
        
        Returns:
            包含推断结果的推荐列表
        """
        max_results = max_results or Config.RECOMMEND_MAX_CHARTS
        recommendations = self.recommend_charts(df, query, max_results)
        
        results = []
        for rec in recommendations:
            inference = self.infer_column_mapping(rec.chart_type, df, query)
            
            results.append({
                "chart_type": rec.chart_type,
                "chart_name": self.CHART_INFO.get(rec.chart_type, {}).get("name", rec.chart_type),
                "score": rec.score,
                "reason": rec.reason,
                "inference": {
                    "column_mapping": {
                        "x_axis": inference.column_mapping.x_axis,
                        "y_axis": inference.column_mapping.y_axis,
                        "legend": inference.column_mapping.legend,
                        "color": inference.column_mapping.color,
                        "category": inference.column_mapping.category,
                        "values": inference.column_mapping.values,
                    },
                    "confidence": inference.confidence,
                    "reason": inference.reason,
                    "needs_clarification": inference.needs_clarification,
                    "alternative_options": inference.alternative_options
                }
            })
        
        return results
    
    def _enhance_with_llm(self,
                          query: str,
                          features: DataFeatures,
                          recommendations: List[ChartRecommendation]) -> List[ChartRecommendation]:
        """
        使用 LLM 增强推荐
        
        Args:
            query: 用户查询
            features: 数据特征
            recommendations: 初始推荐列表
        
        Returns:
            增强后的推荐列表
        """
        if not self.client:
            return recommendations
        
        try:
            chart_options = {r.chart_type: self.CHART_INFO[r.chart_type]["name"] for r in recommendations}
            
            prompt = f"""你是一个数据可视化专家。根据用户问题和数据特征，调整图表推荐顺序。

【用户问题】
{query}

【数据特征】
- 行数: {features.row_count}
- 数值列: {', '.join(features.numeric_cols) if features.numeric_cols else '无'}
- 分类列: {', '.join(features.categorical_cols) if features.categorical_cols else '无'}
- 是否有强相关性: {'是' if features.has_strong_correlations else '否'}

【候选图表】
{chart_options}

请根据用户问题，选择最相关的图表类型（最多3个），按重要性排序返回。

返回 JSON 格式：
{{"ordered_charts": ["chart_type1", "chart_type2", ...]}}
"""
            
            response = self.client.chat.completions.create(
                model=get_model(ModelRole.STRUCT_JSON),
                messages=[
                    {"role": "system", "content": "你是数据可视化专家。"},
                    {"role": "user", "content": prompt}
                ],
                temperature=0.3,
                timeout=get_timeout(ModelRole.STRUCT_JSON),
                max_tokens=500,
                response_format={"type": "json_object"},
            )
            
            import json
            result = json.loads(extract_json_text(response.choices[0].message.content.strip()))
            ordered_charts = result.get("ordered_charts", [])
            
            if ordered_charts:
                chart_order = {chart: i for i, chart in enumerate(ordered_charts)}
                
                for rec in recommendations:
                    if rec.chart_type in chart_order:
                        rec.score = min(1.0, rec.score + 0.2)
                        rec.priority = 10 - chart_order[rec.chart_type]
                
                recommendations.sort(key=lambda x: (x.priority, -x.score))
            
            logger.info(f"LLM 增强推荐完成: {ordered_charts}")
        
        except Exception as e:
            logger.warning(f"LLM 增强失败: {str(e)}")
        
        return recommendations
    
    def get_recommendation_summary(self, recommendations: List[ChartRecommendation]) -> str:
        """
        生成推荐摘要
        
        Args:
            recommendations: 推荐列表
        
        Returns:
            摘要文本
        """
        if not recommendations:
            return "暂无合适的图表推荐"
        
        lines = ["📊 智能推荐图表："]
        for i, rec in enumerate(recommendations, 1):
            info = self.CHART_INFO.get(rec.chart_type, {})
            name = info.get("name", rec.chart_type)
            lines.append(f"  {i}. {name} (匹配度: {rec.score:.0%})")
            lines.append(f"     {rec.reason}")
        
        return "\n".join(lines)


def create_recommender(use_llm: bool = True) -> ChartRecommender:
    """
    创建推荐器的便捷函数
    
    Args:
        use_llm: 是否使用 LLM
    
    Returns:
        ChartRecommender 实例
    """
    return ChartRecommender(use_llm=use_llm)


if __name__ == "__main__":
    print("=" * 60)
    print("智能图表推荐引擎 - 演示")
    print("=" * 60)
    
    sample_data = {
        '日期': pd.date_range('2024-01-01', periods=30, freq='D'),
        '销售额': np.random.randint(1000, 5000, 30),
        '访问量': np.random.randint(500, 2000, 30),
        '转化率': np.random.uniform(0.1, 0.3, 30),
        '渠道': np.random.choice(['直接', '搜索', '广告', '社交'], 30),
    }
    df = pd.DataFrame(sample_data)
    
    recommender = ChartRecommender(use_llm=False)
    
    print("\n1. 分析数据特征...")
    features = recommender.analyze_data(df)
    print(f"   行数: {features.row_count}, 列数: {features.col_count}")
    print(f"   数值列: {features.numeric_cols}")
    print(f"   分类列: {features.categorical_cols}")
    
    print("\n2. 推荐图表...")
    recommendations = recommender.recommend_charts(df, "分析销售数据")
    print(recommender.get_recommendation_summary(recommendations))
    
    print("\n3. 推荐表格...")
    tables = recommender.recommend_tables(df)
    for t in tables:
        print(f"   - {t.table_type}: {t.reason}")
    
    print("\n" + "=" * 60)
    print("演示完成！")
    print("=" * 60)
