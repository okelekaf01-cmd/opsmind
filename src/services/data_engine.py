"""
数据分析引擎 - 基于 DeepSeek LLM
用于处理 Excel 数据分析、统计、图表生成等任务
"""

import difflib
import hashlib
import inspect
import os
import logging
import json
import threading
from copy import deepcopy
from functools import wraps
from pathlib import Path
from typing import Union, Any, Dict, Optional, List, Callable
from datetime import datetime
import numpy as np
import pandas as pd
import matplotlib
# Force a headless backend so chart rendering in worker threads on macOS
# doesn't try to touch AppKit and crash the whole API process.
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import seaborn as sns
from openai import OpenAI
from dotenv import load_dotenv
from src.utils.llm_timeouts import LLM_TIMEOUT_SECONDS, extract_json_text, get_llm_timeout
from src.utils.model_config import (
    ModelRole, ModelPreset,
    get_model, get_timeout, get_preset, get_role_config, get_extra_body,
)

from .chart_recommender import ChartRecommender
from .interactive_charts import InteractiveChartGenerator
from .data_preprocessor import DataPreprocessor
from src.utils.chat_assets import strip_response_ref_markers
from src.utils.artifact_naming import ArtifactNamer

# 加载环境变量
load_dotenv()

# 配置日志
logger = logging.getLogger(__name__)

# 设置中文字体支持
plt.rcParams['font.sans-serif'] = ['SimHei', 'DejaVu Sans']
plt.rcParams['axes.unicode_minus'] = False

_STATIC_RENDER_LOCK = threading.Lock()


def _serialized_static_render(function):
    @wraps(function)
    def wrapped(*args, **kwargs):
        with _STATIC_RENDER_LOCK:
            return function(*args, **kwargs)

    return wrapped


# ── 图表类型 → 段落匹配关键词（后端组装 response_blocks 使用）────────────────
_CHART_MATCH_KEYWORDS: Dict[str, List[str]] = {
    # 对比 / 分布
    "bar":                 ["对比", "比较", "排名", "数量", "最多", "最少", "差异", "多少"],
    "grouped_bar":         ["分组", "多维", "分类对比", "多个"],
    "stacked_bar":         ["堆叠", "构成", "总计", "累加", "比例"],
    "mirror_bar":          ["正负", "左右对比", "双向"],
    "polar_bar":           ["极坐标", "环形对比"],
    "percent_stacked_bar": ["百分比", "构成比例", "堆叠占比"],
    # 趋势 / 时间
    "line":                ["趋势", "时间", "变化", "增长", "下降", "走势", "月份", "年度", "季度", "波动", "随时间"],
    "area":                ["趋势", "面积", "累计", "时间序列"],
    "stacked_area":        ["累计趋势", "叠加变化"],
    "step":                ["阶梯", "步进", "离散变化"],
    "candlestick":         ["K线", "开盘", "收盘", "股价", "金融"],
    # 构成 / 结构
    "pie":                 ["占比", "构成", "比例", "份额", "百分比", "百分"],
    "treemap":             ["构成", "层级", "树形", "面积", "嵌套", "结构"],
    "sunburst":            ["层级", "放射", "多层", "多级占比"],
    "waterfall":           ["增减", "瀑布", "累积变化", "贡献", "净增"],
    "funnel":              ["漏斗", "转化", "流失", "环节", "阶段"],
    "sankey":              ["流向", "流量", "来源", "去向", "路径"],
    "waffle":              ["格子", "网格比例"],
    # 分布
    "histogram":           ["分布", "频率", "集中", "分散", "区间", "频次"],
    "boxplot":             ["四分位", "中位数", "异常值", "离散", "偏差"],
    "violin":              ["分布形态", "密度", "对称"],
    "hexbin":              ["密度", "热点", "二维分布"],
    # 相关
    "scatter":             ["相关", "关系", "散点", "正相关", "负相关"],
    "bubble":              ["三维", "气泡", "规模", "多变量"],
    "radar":               ["雷达", "多维评估", "综合评分", "多指标"],
    "correlation_heatmap": ["相关系数", "相关矩阵", "相关性"],
    # 地理
    "choropleth":          ["地图", "省份", "地区", "地理", "空间", "区域"],
    # 质量 / 流程
    "pareto":              ["帕累托", "主因", "80", "20"],
    "control_chart":       ["控制图", "质量", "SPC", "UCL", "LCL", "管控"],
    "qqplot":              ["正态", "分布检验"],
    "gantt":               ["甘特", "进度", "项目", "时间线", "计划"],
    # KPI
    "kpi_card":            ["KPI", "关键指标", "核心数字", "达成"],
    "gauge":               ["仪表", "完成率", "达标", "进度"],
    "bullet":              ["目标对比", "基准"],
    # 人口
    "population_pyramid":  ["人口", "年龄段", "性别", "金字塔"],
}

_TABLE_MATCH_KEYWORDS: Dict[str, List[str]] = {
    "basic_stats":  ["统计", "均值", "方差", "最大", "最小", "平均", "基本信息"],
    "crosstab":     ["交叉", "两个维度", "行列", "分组统计"],
    "pivot":        ["透视", "汇总", "多维"],
    "groupby":      ["分组", "汇总", "聚合", "分类统计"],
    "sorted":       ["排名", "排序", "最高", "最低", "前", "Top"],
    "correlation":  ["相关性", "相关系数", "关联"],
    "comparison":   ["对比", "比较", "差异"],
    "trend":        ["趋势", "时间", "变化", "增减"],
}


_CHART_LOGIC_PRIORITY: Dict[str, int] = {
    # ACHIEVING（总览/KPI）最先看
    "kpi_card": 0, "bullet": 1, "gauge": 2,
    # COMPOSITION（构成/占比）
    "waterfall": 10, "treemap": 11, "waffle": 12, "sunburst": 13, "percent_stacked_bar": 14,
    # DISTRIBUTION（分布）
    "histogram": 20, "boxplot": 21, "violin": 22, "hexbin": 23,
    # COMPARISON（对比）
    "grouped_bar": 30, "bar": 31, "mirror_bar": 32, "polar_bar": 33,
    # CORRELATION（相关性）
    "scatter": 40, "bubble": 41, "correlation_heatmap": 42, "radar": 43,
    # TREND（趋势）
    "line": 50, "area": 51, "stacked_area": 52, "step": 53, "candlestick": 54,
    # FLOW（流转）
    "sankey": 60, "funnel": 61,
    # GEOSPATIAL（地图）
    "choropleth": 70,
    # QUALITY（质量）
    "pareto": 80, "control_chart": 81, "qqplot": 82,
    # PROCESS（流程）
    "gantt": 90,
}


class DataAnalysisEngine:
    """
    数据分析引擎类

    功能：
    - 读取和解析 Excel/CSV 文件
    - 使用 DeepSeek LLM 进行智能数据分析
    - 自动生成图表
    - 错误处理和日志记录
    """

    def __init__(self,
                 save_charts: bool = True,
                 charts_path: str = "./data/exports/charts",
                 log_level: str = "INFO",
                 use_interactive: bool = True,
                 use_smart_recommend: bool = True,
                 model_preset: str = "fast",
                 artifact_namer: Optional[ArtifactNamer] = None):
        """
        初始化数据分析引擎

        Args:
            save_charts: 是否保存生成的图表
            charts_path: 图表保存路径
            log_level: 日志级别
            use_interactive: 兼容旧测试参数，当前始终启用交互式图表生成器
            use_smart_recommend: 兼容旧测试参数，当前始终启用智能推荐器
            model_preset: 模型档位 "fast"|"deep"|"pro"
        """
        self.save_charts = save_charts
        self.charts_path = charts_path
        self.log_level = log_level
        self.use_interactive = use_interactive
        self.use_smart_recommend = use_smart_recommend
        self.artifact_namer = artifact_namer or ArtifactNamer()

        # 模型档位
        self._model_preset = model_preset

        # 配置日志
        logging.basicConfig(level=log_level)
        logger.setLevel(log_level)

        # 初始化 DeepSeek LLM
        self.client = self._initialize_client()

        # 初始化数据预处理器
        self.preprocessor = DataPreprocessor(client=self.client)

        # 初始化图表推荐器
        self.chart_recommender = ChartRecommender(use_llm=False)
        
        # 初始化交互式图表生成器
        self.interactive_chart_generator = InteractiveChartGenerator(export_path=charts_path)

        # 宽表转换配置（由 set_table_config() 设置，由 analyze() 传给 preprocessor）
        self._table_config = None
        self._preprocess_config = None
        self._analysis_artifact_cache: Dict[str, Dict[str, Any]] = {}
        
        # 创建图表保存目录
        if self.save_charts:
            Path(self.charts_path).mkdir(parents=True, exist_ok=True)
            logger.info(f"图表保存路径: {self.charts_path}")
    
    def set_model_preset(self, preset_name: str) -> None:
        """更新模型档位（由 Agent 在解析 preset 后调用）。"""
        self._model_preset = preset_name

    def _get_current_preset(self) -> ModelPreset:
        """获取当前 ModelPreset，用于 INSIGHT 等 thinking 角色。"""
        return get_preset(getattr(self, '_model_preset', None))

    def _insight_call_params(self) -> tuple:
        """返回 INSIGHT 角色的 (model, timeout, extra_body)。"""
        cfg = get_role_config(ModelRole.INSIGHT, self._get_current_preset())
        return cfg.model, cfg.timeout, get_extra_body(ModelRole.INSIGHT, self._get_current_preset())

    def _initialize_client(self) -> OpenAI:
        """初始化 DeepSeek OpenAI 兼容客户端"""
        try:
            api_key = os.getenv("DEEPSEEK_API_KEY")
            api_base = os.getenv("DEEPSEEK_API_BASE")
            
            if not api_key or not api_base:
                raise ValueError("DEEPSEEK_API_KEY 或 DEEPSEEK_API_BASE 未设置")
            
            # 创建兼容 OpenAI 的客户端
            client = OpenAI(
                api_key=api_key,
                base_url=api_base
            )
            
            logger.info("DeepSeek OpenAI 客户端初始化成功")
            return client
        
        except Exception as e:
            logger.error(f"客户端初始化失败: {str(e)}")
            raise

    def _prepare_dataframe(self, df: pd.DataFrame, query: str) -> tuple:
        """兼容旧版 fake preprocessor，仅透传其实际支持的参数。"""
        prepare_sig = inspect.signature(self.preprocessor.prepare)
        kwargs: Dict[str, Any] = {
            "query": query,
            "table_config": getattr(self, "_table_config", None),
            "preprocess_config": getattr(self, "_preprocess_config", None),
        }
        supported_kwargs = {
            key: value
            for key, value in kwargs.items()
            if key in prepare_sig.parameters
        }
        return self.preprocessor.prepare(df, **supported_kwargs)
    
    def set_table_config(self, config: Optional[Dict]) -> None:
        """设置宽表转换配置（由 UI 在上传文件后调用）。"""
        self._table_config = config
        self._invalidate_analysis_cache()
        logger.info(f"[table_config] 宽表配置已更新: action={config.get('action') if config else None}")

    def set_preprocess_config(self, config: Optional[Dict[str, Any]]) -> None:
        """设置 session 级预处理修复配置（仅 confirmed fixes 会参与分析）。"""
        self._preprocess_config = config
        self._invalidate_analysis_cache()
        fix_count = 0
        pending_count = 0
        if config:
            fix_count = len(config.get("fixes", []) or [])
            pending_count = len(config.get("pending_confirmations", []) or [])
        logger.info(f"[preprocess_config] 已更新: fixes={fix_count}, pending={pending_count}")

    def _invalidate_analysis_cache(self) -> None:
        self._analysis_artifact_cache.clear()

    def _get_analysis_artifact_cache_key(self, file_path: str, query: str) -> str:
        try:
            stat = os.stat(file_path)
            mtime_ns = getattr(stat, "st_mtime_ns", int(stat.st_mtime * 1_000_000_000))
            size = stat.st_size
        except FileNotFoundError:
            mtime_ns = None
            size = None
        cache_payload = {
            "file_path": os.path.abspath(file_path),
            "mtime_ns": mtime_ns,
            "size": size,
            "query": query,
            "table_config": getattr(self, "_table_config", None),
            "preprocess_config": getattr(self, "_preprocess_config", None),
        }
        serialized = json.dumps(cache_payload, ensure_ascii=False, sort_keys=True, default=str)
        return hashlib.sha1(serialized.encode("utf-8")).hexdigest()

    def _resolve_analysis_artifact(self, file_path: str, query: str) -> Dict[str, Any]:
        if not hasattr(self, "_analysis_artifact_cache"):
            self._analysis_artifact_cache = {}
        cache_key = self._get_analysis_artifact_cache_key(file_path, query)
        cached = self._analysis_artifact_cache.get(cache_key)
        if cached is not None:
            return {
                "df": cached["df"].copy(deep=True),
                "cleaning_report": deepcopy(cached["cleaning_report"]),
                "preprocess_report": deepcopy(cached["preprocess_report"]),
                "preprocess_fingerprint": cached["preprocess_fingerprint"],
            }

        raw_df = self.load_data(file_path)
        preprocess_report = self.preprocessor.diagnose(raw_df)
        prepared_df, cleaning_report = self._prepare_dataframe(raw_df, query)

        artifact = {
            "df": prepared_df.copy(deep=True),
            "cleaning_report": deepcopy(cleaning_report),
            "preprocess_report": deepcopy(preprocess_report),
            "preprocess_fingerprint": cache_key,
        }
        self._analysis_artifact_cache[cache_key] = artifact
        return {
            "df": prepared_df,
            "cleaning_report": cleaning_report,
            "preprocess_report": preprocess_report,
            "preprocess_fingerprint": cache_key,
        }

    @staticmethod
    def _emit_progress_note(
        progress_callback: Optional[Callable[[Dict[str, Any]], None]],
        message: str,
        *,
        phase: str,
        level: str = "info",
    ) -> None:
        if progress_callback is None:
            return
        try:
            progress_callback({
                "message": message,
                "phase": phase,
                "level": level,
            })
        except Exception:
            logger.debug("[data_engine] progress_callback 发送失败", exc_info=True)

    def load_data(self, file_path: str) -> pd.DataFrame:
        """
        加载 Excel 或 CSV 文件
        
        Args:
            file_path: 文件路径
        
        Returns:
            DataFrame 对象
        
        Raises:
            FileNotFoundError: 文件不存在
            ValueError: 不支持的文件格式
        """
        try:
            file_path = str(file_path)
            
            if not os.path.exists(file_path):
                raise FileNotFoundError(f"文件不存在: {file_path}")
            
            file_ext = os.path.splitext(file_path)[1].lower()
            
            if file_ext in ['.xlsx', '.xls']:
                df = pd.read_excel(file_path)
                logger.info(f"成功加载 Excel 文件: {file_path}, 行数: {len(df)}, 列数: {len(df.columns)}")
            
            elif file_ext == '.csv':
                df = pd.read_csv(file_path)
                logger.info(f"成功加载 CSV 文件: {file_path}, 行数: {len(df)}, 列数: {len(df.columns)}")

            elif file_ext == '.parquet':
                df = pd.read_parquet(file_path)
                logger.info(f"成功加载 Parquet 文件: {file_path}, 行数: {len(df)}, 列数: {len(df.columns)}")

            else:
                raise ValueError(f"不支持的文件格式: {file_ext}，仅支持 .xlsx, .xls, .csv, .parquet")
            
            return df
        
        except Exception as e:
            logger.error(f"加载数据文件失败: {str(e)}")
            raise
    
    
    def create_smart_dataframe(self, df: pd.DataFrame) -> Dict[str, Any]:
        """
        将 DataFrame 转换为分析摘要（用于传递给 LLM）
        
        Args:
            df: pandas DataFrame
        
        Returns:
            数据摘要字典
        """
        try:
            summary = {
                "rows": len(df),
                "columns": len(df.columns),
                "column_names": list(df.columns),
                "dtypes": {col: str(dtype) for col, dtype in zip(df.columns, df.dtypes)},
                "preview": df.head(10).to_string(),
                "basic_stats": df.describe().to_string()
            }
            logger.info("数据摘要创建成功")
            return summary
        
        except Exception as e:
            logger.error(f"创建数据摘要失败: {str(e)}")
            raise

    def _build_business_context_block(
        self,
        business_context: Optional[str],
        heading: str = "业务上下文",
        max_chars: int = 1200,
    ) -> str:
        """
        将外部传入的业务规则/知识库摘要整理成可注入 prompt 的文本块。

        该上下文通常来自混合场景中的知识库结果，用来帮助图表规划、
        列映射和最终洞察更贴近企业制度、口径或阈值约束。
        """
        if business_context is None:
            return ""

        text = str(business_context).strip()
        if not text:
            return ""

        if len(text) > max_chars:
            text = text[:max_chars] + "…（上下文已截断）"

        return f"\n【{heading}】\n{text}\n"
    
    def _determine_chart_types(self, query: str, df: pd.DataFrame,
                               domain: Optional[str] = None,
                               logic: Optional[str] = None,
                               business_context: Optional[str] = None) -> List[str]:
        """
        使用 LLM 智能判断需要生成什么类型的图表

        Args:
            query: 用户查询
            df: 数据 DataFrame
            domain: 业务领域（来自路由器，可为 None）
            logic: 分析逻辑模式（来自路由器，可为 None）

        Returns:
            包含 chart_types / binned_columns / column_mappings 的字典
        """
        try:
            numeric_cols = df.select_dtypes(include=['number']).columns.tolist()
            categorical_cols = df.select_dtypes(include=['object', 'category']).columns.tolist()

            chart_types = {
                # ── 通用基础图表 ──────────────────────────────────────────
                "histogram":        "直方图 - 查看数值分布",
                "boxplot":          "箱线图 - 查看数值分布和异常值",
                "heatmap":          "热力图 - 查看特征相关性（基础版）",
                "line":             "折线图 - 查看趋势变化",
                "bar":              "条形图 - 对比分类数据",
                "scatter":          "散点图 - 查看变量关系",
                "pie":              "饼图 - 显示占比（需要分类列）",
                "stacked_bar":      "堆叠条形图 - 多分类对比",
                "grouped_bar":      "分组条形图 - 分组对比",
                "violin":           "小提琴图 - 查看分布",
                "kde":              "核密度图 - 查看概率密度",
                "area":             "面积图 - 显示累积",
                "stacked_area":     "堆叠面积图 - 多变量累积",
                "radar":            "雷达图 - 多维对比",
                "pairplot":         "配对图 - 多变量关系",
                "population_pyramid":    "人口金字塔图 - 对比两组数据在各类别的分布",
                "percent_stacked_bar":   "百分比堆叠柱状图 - 展示各类别中各分组的百分比构成（总和100%）",
                # ── ACHIEVING（进度与达成） ────────────────────────────────
                "kpi_card": "KPI指标卡 - 突出展示单个或多个关键数字指标及达成率",
                "bullet":   "子弹图 - 对比实际值与目标值，并显示背景预警区间（差/中/好）",
                "gauge":    "仪表盘 - 展示单指标或多类别的完成进度，含颜色区间",
                # ── COMPOSITION（结构与演变） ─────────────────────────────
                "waterfall":  "瀑布图 - 展示数值从起点到终点的逐步增减演变",
                "treemap":    "矩形树图 - 用面积大小展示层级结构占比（含多级分类）",
                "waffle":     "华夫饼图 - 用10×10方格展示各类别的百分比构成",
                "sunburst":   "旭日图 - 展示多级层级结构的占比（如大类→中类→小类）",
                # ── FLOW（流转与损耗） ────────────────────────────────────
                "sankey":  "桑基图 - 展示复杂流向及流量大小（source→target）",
                "funnel":  "漏斗图 - 展示多阶段转化率分析",
                # ── DISTRIBUTION（分布与集中） ────────────────────────────
                "hexbin":        "蜂巢图 - 大数据集双变量密度分布（六边形分箱）",
                "choropleth":    "地理地图 - 展示各省份/地区的数值分布（需 GeoJSON）",
                # ── CORRELATION（关联与对比） ─────────────────────────────
                "bubble":              "气泡图 - 三维变量关系（X轴、Y轴、气泡大小）",
                "correlation_heatmap": "相关性热力矩阵 - 展示多变量间相关系数（pearson/spearman）",
                # ── COMPARISON（排名对比） ────────────────────────────────
                "polar_bar":   "极坐标柱状图 - 展示各方向/类别的数值强度（罗盘式）",
                "mirror_bar":  "镜像条形图 - 两组指标的背靠背水平对比（如男/女、实际/预算）",
                # ── TREND 新增 ────────────────────────────────────────────
                "candlestick": "蜡烛图 - 展示金融OHLC价格数据（K线图）",
                "step":        "阶梯图 - 展示离散时间步长的阶梯式变化（阶跃折线）",
                # ── QUALITY（工程/质量） ──────────────────────────────────
                "pareto":          "帕累托图 - 柱状图降序+累计占比折线，识别主要问题（80/20法则）",
                "control_chart":   "控制图 - SPC质量控制图，含均值线和±Nσ控制限，识别过程异常",
                "qqplot":          "Q-Q图 - 检验数值列是否符合正态分布",
                # ── PROCESS（流程/进度） ──────────────────────────────────
                "gantt":  "甘特图 - 展示项目任务的时间进度和里程碑（需开始/结束日期列）",
            }
            
            # 构建领域/逻辑上下文注入块（有则显示，无则省略）
            from src.router import DOMAIN_CONTEXT, LOGIC_CONTEXT
            domain_hint = f"\n【业务领域背景】\n{DOMAIN_CONTEXT[domain]}" if domain and domain in DOMAIN_CONTEXT else ""
            logic_hint  = f"\n【分析逻辑导向】\n{LOGIC_CONTEXT[logic]}" if logic and logic in LOGIC_CONTEXT else ""
            business_hint = self._build_business_context_block(
                business_context,
                heading="业务规则与口径上下文",
            )

            prompt = f"""你是一个数据可视化专家。根据用户的问题和数据特征，判断需要生成哪些图表类型（列映射配置由独立的配置步骤完成）。{domain_hint}{logic_hint}{business_hint}

【用户问题】
{query}

【数据特征】
- 数值列: {', '.join(numeric_cols) if numeric_cols else '无'}
- 分类列: {', '.join(categorical_cols) if categorical_cols else '无'}
- 数据行数: {len(df)}

【可选图表类型】
{json.dumps(chart_types, ensure_ascii=False, indent=2)}

请根据用户问题，选择合适的图表类型。注意：
1. **用户明确要求的图表类型必须选择**，例如用户说"饼图"、"柱状图"、"折线图"等，必须包含对应类型
2. 图表数量原则：
   - 用户**明确指定数量**（如"画3张图"）→ 严格按用户要求
   - 用户**指定了具体类型**但未提数量 → 只生成用户要求的类型，1-2 个为佳
   - 用户要求**综合分析/全面分析** → 推荐 4-6 个互补图表
   - 其他一般分析 → 推荐 2-4 个相关图表，优先与 LogicPattern 对齐
3. 【Logic维度优先推荐】若有分析逻辑导向，优先选择对应逻辑的专业图表：
   - ACHIEVING → kpi_card / bullet / gauge
   - COMPARISON → mirror_bar / polar_bar / grouped_bar / radar
   - COMPOSITION → treemap / waffle / waterfall / sunburst
   - DISTRIBUTION → hexbin / histogram / boxplot
   - FLOW → sankey / funnel
   - GEOSPATIAL → choropleth
   - PROCESS → gantt / waterfall
   - QUALITY → pareto / control_chart / qqplot
   - TREND → candlestick / step / line / area
   - CORRELATION → bubble / correlation_heatmap / scatter
4. candlestick 仅在数据含 open/high/low/close 四列时选择；gantt 仅在含任务名+日期列时选择
5. 即使数据特征不完全匹配，只要用户要求，也要尝试生成

请以 JSON 格式返回（只返回 JSON，不要其他内容）：
{{
  "chart_types": ["bar", "pie"],
  "binned_columns": [],
  "reason": "用户询问各城市销售占比，需要条形图和饼图"
}}"""
            
            result_text = ""
            for _retry in range(3):
                response = self.client.chat.completions.create(
                    model=get_model(ModelRole.STRUCT_JSON),
                    messages=[
                        {
                            "role": "system",
                            "content": "你是一个数据可视化专家，能够准确判断需要什么类型的图表。"
                        },
                        {
                            "role": "user",
                            "content": prompt
                        }
                    ],
                    temperature=0.3,
                    timeout=get_llm_timeout(self._model_preset),
                    max_tokens=500,
                    response_format={"type": "json_object"},
                )
                result_text = response.choices[0].message.content or ""
                if result_text.strip():
                    break
                logger.warning("[chart_types] JSON mode 返回空 content，重试 %d/2", _retry + 1)

            try:
                result = json.loads(extract_json_text(result_text))
                chart_types_needed = result.get("chart_types", [])
                binned_columns = result.get("binned_columns", [])
                reason = result.get("reason", "")

                if not chart_types_needed:
                    logger.warning("LLM 返回空的图表类型列表，使用默认图表")
                    if numeric_cols:
                        chart_types_needed = ["histogram"]
                        if len(numeric_cols) >= 2:
                            chart_types_needed.append("scatter")
                        if categorical_cols:
                            chart_types_needed.append("bar")
                    logger.info(f"使用默认图表: {chart_types_needed}")

                logger.info(f"LLM 判断需要生成图表: {chart_types_needed}, 分箱列: {binned_columns}, 原因: {reason}")
                return {"chart_types": chart_types_needed, "binned_columns": binned_columns}

            except json.JSONDecodeError:
                logger.warning(f"无法解析 LLM 返回的 JSON: {result_text}，使用默认图表")
                default_charts = []
                if numeric_cols:
                    default_charts = ["histogram"]
                    if len(numeric_cols) >= 2:
                        default_charts.append("scatter")
                    if categorical_cols:
                        default_charts.append("bar")
                return {"chart_types": default_charts, "binned_columns": []}

        except Exception as e:
            logger.error(f"判断图表类型失败: {str(e)}")
            default_charts = ["histogram", "bar"] if numeric_cols else []
            return {"chart_types": default_charts, "binned_columns": []}

    def _generate_chart_config(self, query: str, df: pd.DataFrame,
                                chart_types: List[str],
                                binned_columns: Optional[List[str]] = None,
                                domain: Optional[str] = None,
                                logic: Optional[str] = None,
                                business_context: Optional[str] = None) -> Dict[str, Any]:
        """
        使用 LLM 为已确定的图表类型生成精确的列映射配置，并保存为 JSON 配置文件。

        这是图表生成前的独立配置环节，专注于为每种图表类型精确指定列角色映射。

        Args:
            query: 用户查询
            df: 数据 DataFrame
            chart_types: 已确定需要生成的图表类型列表
            binned_columns: 分箱列列表
            domain: 业务领域（可选）
            logic: 分析逻辑模式（可选）

        Returns:
            {
              "column_mappings": {图表类型 -> 列角色映射字典},
              "config_file": 保存的 JSON 配置文件绝对路径（或 None）
            }
        """
        if binned_columns is None:
            binned_columns = []

        numeric_cols     = df.select_dtypes(include=['number']).columns.tolist()
        categorical_cols = df.select_dtypes(include=['object', 'category']).columns.tolist()
        datetime_cols    = df.select_dtypes(include=['datetime64']).columns.tolist()
        all_cols         = set(df.columns.tolist())

        # ── 检测"时序候选列"：三种来源 ────────────────────────────────────────
        # 1) pandas 已识别的 datetime64 列
        # 2) 列名含时间关键词（年/month/date 等）
        # 3) 整数列且值域落在年份范围 [1900, 2100]
        _TIME_KW = {'年', '年份', 'year', 'date', '日期', '月', '月份', 'month',
                    '季度', 'quarter', '时间', 'time', '周', 'week', '日', '期'}
        time_like_cols: List[str] = list(datetime_cols)
        for _col in df.columns:
            if _col in time_like_cols:
                continue
            if any(kw in _col.lower() for kw in _TIME_KW):
                time_like_cols.append(_col)
            elif _col in numeric_cols:
                _vals = df[_col].dropna()
                if (len(_vals) > 0
                        and str(_vals.dtype).startswith('int')
                        and int(_vals.min()) >= 1900
                        and int(_vals.max()) <= 2100):
                    time_like_cols.append(_col)

        if not chart_types:
            return {"column_mappings": {}, "config_file": None}

        # ── 1. 引用渲染规范（字段名与 create_*() 方法签名完全对齐）─────────────
        CHART_RENDER_SPEC = InteractiveChartGenerator.CHART_RENDER_SPEC

        # ── 2. 构建丰富的数据上下文供 LLM 决策 ──────────────────────────────
        numeric_ctx = []
        for col in numeric_cols:
            try:
                s = df[col].describe()
                time_flag = "【时序列，勿用作 y 轴】" if col in time_like_cols else ""
                numeric_ctx.append(
                    f"  {col}{time_flag}: min={s['min']:.4g}, max={s['max']:.4g}, "
                    f"mean={s['mean']:.4g}, std={s['std']:.4g}"
                )
            except Exception:
                numeric_ctx.append(f"  {col}: (统计失败)")

        cat_ctx = []
        for col in categorical_cols:
            unique_vals = df[col].dropna().unique()
            n = len(unique_vals)
            sample = list(unique_vals[:20])
            suffix = " …（已截断）" if n > 20 else ""
            cat_ctx.append(f"  {col}: {n}个唯一值 → {sample}{suffix}")

        time_col_hint = (
            "⚠️ 时序候选列（折线图/面积图/堆叠面积图/阶梯图 的 x_col 必须优先选此处）: "
            + (", ".join(time_like_cols) if time_like_cols else "(无)")
        )

        # 高基数分类列检测（唯一值 > 30，禁止直接用作 bar/pie 主分组轴）
        high_card_cat = {
            col: int(df[col].nunique())
            for col in categorical_cols
            if df[col].nunique() > 30
        }
        high_card_hint = ""
        if high_card_cat:
            hc_items = ", ".join(f"{c}({n}个唯一值)" for c, n in high_card_cat.items())
            high_card_hint = (
                f"\n\n⚠️ 高基数分类列（唯一值>30，禁止直接用作 bar/pie/grouped_bar 的主分组轴；"
                f"若必须使用请配合 top_n 参数，或改用数值列作分组依据）: {hc_items}"
            )

        data_context = (
            f"数值列（共 {len(numeric_cols)} 列）:\n"
            + ("\n".join(numeric_ctx) or "  (无)") + "\n\n"
            + f"分类列（共 {len(categorical_cols)} 列）:\n"
            + ("\n".join(cat_ctx) or "  (无)") + "\n\n"
            + f"日期时间列（pandas datetime64）: "
            + (", ".join(datetime_cols) if datetime_cols else "(无)") + "\n\n"
            + time_col_hint
            + high_card_hint
        )

        # ── 3. 构建各图表的字段规范文本（从 CHART_RENDER_SPEC 生成）───────────
        config_targets = [ct for ct in chart_types if ct != "binned_pie" and ct in CHART_RENDER_SPEC]
        schema_lines = []
        for ct in config_targets:
            s = CHART_RENDER_SPEC[ct]
            lines = [f"─── {ct} " + "─" * max(0, 44 - len(ct))]
            if s.get("note"):
                lines.append(f"  【图表语义】{s['note']}")
            lines.append(f"  绘图条件: {s.get('cond', '')}")
            # 固定必填字段（所有图表）
            if s.get("required"):
                lines.append("  必填字段:")
                for field, desc in s["required"].items():
                    lines.append(f"    {field}: {desc}")
            # population_pyramid 的二选一格式组
            if "one_of" in s:
                lines.append("  二选一格式组（优先第一种）:")
                for variant in s["one_of"]:
                    lines.append(f"    {variant.get('note', '')}")
                    for k, v in variant.items():
                        if k == "note":
                            continue
                        lines.append(f"      {k}: {v}")
            # 可选字段
            if s.get("optional"):
                lines.append("  可选字段:")
                for field, desc in s["optional"].items():
                    lines.append(f"    {field}: {desc}")
            schema_lines.append("\n".join(lines))
        schema_text = "\n\n".join(schema_lines) if schema_lines else "(无需配置图表)"

        # ── 4. domain/logic 上下文 ────────────────────────────────────────────
        domain_hint = logic_hint = ""
        try:
            from src.router import DOMAIN_CONTEXT, LOGIC_CONTEXT
            if domain and domain in DOMAIN_CONTEXT:
                domain_hint = f"\n【业务领域背景】\n{DOMAIN_CONTEXT[domain]}"
            if logic and logic in LOGIC_CONTEXT:
                logic_hint = f"\n【分析逻辑导向】\n{LOGIC_CONTEXT[logic]}"
        except Exception:
            pass
        business_hint = self._build_business_context_block(
            business_context,
            heading="业务规则与口径上下文",
        )

        # ── 5. 构建 Prompt ────────────────────────────────────────────────────
        prompt = f"""你是数据可视化配置专家。根据下方数据详情与各图表字段规范，为每个图表生成精确的列映射配置。{domain_hint}{logic_hint}{business_hint}

【用户问题】
{query}

【数据列详情】
{data_context}

【数据前10行】
{df.head(10).to_string()}

【各图表字段规范（仅为下列图表生成配置）】
{schema_text}

【配置规则】
1. 所有列名须来自"数据列详情"中真实存在的列，禁止虚构列名
2. 根据用户问题语义选取最相关的列（勿默认第一列）
3. 若数据不满足绘图条件，设 "status":"skip" 并简述原因
4. 列表字段（y_cols, numeric_cols, path_cols 等）使用 JSON 数组
5. population_pyramid 优先选长表格式
6. 时序图表（line / area / stacked_area / step）：x_col 必须填"时序候选列"中的列，禁止填 null 或将时序列放入 y_cols
7. 每个图表必须包含 "title" 字段：一句简洁的中文名称（≤15字），描述该图表的核心内容（如"月度销售额趋势"、"产品类别占比分布"），用于文件命名和图表标题

【输出格式】仅返回 JSON，不包含任何其他内容：
{{
  "<chart_type>": {{"status":"ok", "title":"<图表名称>", "<field>":"<value>", ...}},
  "<chart_type2>": {{"status":"skip", "reason":"<原因>"}}
}}"""

        # ── 6. LLM 调用 ───────────────────────────────────────────────────────
        raw_output: Dict[str, Any] = {}
        try:
            result_text = ""
            for _retry in range(3):
                response = self.client.chat.completions.create(
                    model=get_model(ModelRole.STRUCT_JSON),
                    messages=[
                        {"role": "system",
                         "content": "你是数据可视化配置专家，根据数据详情和字段规范输出精确的列映射 JSON，不输出其他内容。"},
                        {"role": "user", "content": prompt}
                    ],
                    temperature=0.05,
                    timeout=get_llm_timeout(self._model_preset),
                    max_tokens=2000,
                    response_format={"type": "json_object"},
                )
                result_text = response.choices[0].message.content or ""
                if result_text.strip():
                    break
                logger.warning("[chart_config] JSON mode 返回空 content，重试 %d/2", _retry + 1)
            raw_output = json.loads(extract_json_text(result_text))
            logger.info(f"[chart_config] LLM 返回 keys: {list(raw_output.keys())}")
        except Exception as e:
            logger.warning(f"[chart_config] LLM 调用/解析失败: {e}，全部图表设为 skip")
            raw_output = {ct: {"status": "skip", "reason": f"LLM 配置生成失败: {e}"}
                          for ct in config_targets}

        # ── 7. Schema 验证：必填字段存在 + 列名有效 → 决定 status ─────────────
        # 非列名字段（值不是列名，跳过列名校验）
        NON_COL_FIELDS = {"agg_func", "method", "left_label", "right_label", "sigma", "gridsize", "label", "title"}
        validated_mappings: Dict[str, Any] = {}

        for ct in chart_types:
            if ct == "binned_pie":
                continue

            raw_m = raw_output.get(ct, {})

            if raw_m.get("status") == "skip":
                validated_mappings[ct] = raw_m
                logger.info(f"[chart_config] {ct} → skip: {raw_m.get('reason', '')}")
                continue

            spec = CHART_RENDER_SPEC.get(ct)
            if not spec:
                # 未知图表类型：透传，不验证
                validated_mappings[ct] = {"status": "ok", **raw_m}
                continue

            # 确定必填字段列表
            # 基础必填（所有图表统一的 required 部分）
            base_required = list(spec.get("required", {}).keys())

            # one_of 格式组：检测 LLM 选择了哪种变体（以实际提供的字段判断）
            one_of_required: List[str] = []
            if "one_of" in spec:
                for variant in spec["one_of"]:
                    group_fields = [k for k in variant if k != "note"]
                    if all(raw_m.get(f) for f in group_fields):
                        one_of_required = group_fields
                        break
                if not one_of_required:
                    # 两种格式都不满足
                    validated_mappings[ct] = {
                        "status": "skip",
                        "reason": "population_pyramid 需要提供长表(group_col+value_col)或宽表(left_col+right_col)字段"
                    }
                    logger.warning(f"[chart_config] {ct} → skip: one_of 格式均不满足")
                    continue

            req_fields = base_required + one_of_required

            # 对必填字段做模糊列名修正（先于错误判断，尽量自愈）
            corrected_m = dict(raw_m)
            for field in req_fields:
                val = corrected_m.get(field)
                if isinstance(val, str) and field not in NON_COL_FIELDS and val not in all_cols:
                    close = difflib.get_close_matches(val, list(all_cols), n=1, cutoff=0.7)
                    if close:
                        logger.warning(
                            f"[chart_config] {ct}.{field}: '{val}' → 模糊修正为 '{close[0]}'"
                        )
                        corrected_m[field] = close[0]
                elif isinstance(val, list):
                    new_list = []
                    for item in val:
                        if item in all_cols:
                            new_list.append(item)
                        else:
                            close = difflib.get_close_matches(item, list(all_cols), n=1, cutoff=0.7)
                            if close:
                                logger.warning(
                                    f"[chart_config] {ct}.{field}[]: '{item}' → 模糊修正为 '{close[0]}'"
                                )
                                new_list.append(close[0])
                    corrected_m[field] = new_list

            # 检验必填字段（使用修正后的 corrected_m）
            errors: List[str] = []
            for field in req_fields:
                val = corrected_m.get(field)
                if val is None or val == "":
                    errors.append(f"缺少必填字段 '{field}'")
                elif isinstance(val, str) and field not in NON_COL_FIELDS and val not in all_cols:
                    errors.append(f"'{field}'='{val}' 不是有效列名")
                elif isinstance(val, list):
                    if not val:
                        errors.append(f"'{field}' 数组为空")

            if errors:
                reason = "; ".join(errors)
                validated_mappings[ct] = {"status": "skip", "reason": f"字段验证失败: {reason}"}
                logger.warning(f"[chart_config] {ct} → skip (验证): {reason}")
                continue

            # 验证通过：清洗可选字段中的无效列名（基于 corrected_m）
            clean_m: Dict[str, Any] = {"status": "ok"}
            for k, v in corrected_m.items():
                if k in ("status", "reason"):
                    continue
                if v is None:
                    clean_m[k] = None
                elif isinstance(v, list):
                    clean_m[k] = [c for c in v if c in all_cols]
                elif isinstance(v, str) and k not in NON_COL_FIELDS:
                    clean_m[k] = v if v in all_cols else None
                else:
                    clean_m[k] = v
            # ── 时序图表后处理：强制保证 x_col 正确 ──────────────────────────────
            # 对 line / area / stacked_area / step：
            #   a) y_cols 中含时序列 → 将其移至 x_col，从 y_cols 删除
            #   b) x_col 为 None/null 且存在时序候选列 → 自动补填最优时序列
            if ct in ("line", "area", "stacked_area", "step") and time_like_cols:
                y_cols = clean_m.get("y_cols") or []

                # a) y_cols 中混入了时序列 → 取第一个移出，赋给 x_col
                time_in_y = [c for c in y_cols if c in time_like_cols]
                if time_in_y:
                    auto_x = time_in_y[0]
                    clean_m["y_cols"] = [c for c in y_cols if c not in time_like_cols]
                    if not clean_m.get("x_col"):
                        clean_m["x_col"] = auto_x
                    logger.warning(
                        f"[chart_config] {ct}: 时序列 '{auto_x}' 误入 y_cols，"
                        f"已移至 x_col"
                    )

                # b) x_col 仍为空 → 从候选列中选最优时序列
                if not clean_m.get("x_col"):
                    # 优先选 datetime64 列，其次按 time_like_cols 顺序
                    best_x = next(
                        (c for c in time_like_cols if c in datetime_cols),
                        time_like_cols[0]
                    )
                    clean_m["x_col"] = best_x
                    logger.warning(
                        f"[chart_config] {ct}: x_col 为空，自动补填时序列 '{best_x}'"
                    )

                # c) 如果修正后 y_cols 为空，从剩余数值列补一列
                if not clean_m.get("y_cols"):
                    remaining_num = [c for c in numeric_cols
                                     if c not in time_like_cols and c != clean_m.get("x_col")]
                    if remaining_num:
                        clean_m["y_cols"] = [remaining_num[0]]
                        logger.warning(
                            f"[chart_config] {ct}: y_cols 修正后为空，自动补填 '{remaining_num[0]}'"
                        )

            validated_mappings[ct] = clean_m
            logger.info(f"[chart_config] {ct} → ok")

        # ── 8. 重试：对验证失败的图表，带错误原因重新请求 LLM（temperature=0）──────
        retry_needed = {
            ct: validated_mappings[ct].get("reason", "")
            for ct in validated_mappings
            if isinstance(validated_mappings[ct], dict)
            and validated_mappings[ct].get("status") == "skip"
            and "字段验证失败" in validated_mappings[ct].get("reason", "")
        }

        if retry_needed:
            logger.info(f"[chart_config] 重试 {len(retry_needed)} 个验证失败图表: {list(retry_needed.keys())}")
            retry_schema_lines = []
            for ct in retry_needed:
                s = CHART_RENDER_SPEC.get(ct, {})
                lines = [f"─── {ct} ───"]
                if s.get("required"):
                    lines.append("  必填字段: " + ", ".join(
                        f"{k}({v})" for k, v in s["required"].items()
                    ))
                if s.get("optional"):
                    lines.append("  可选字段: " + ", ".join(s["optional"].keys()))
                retry_schema_lines.append("\n".join(lines))

            retry_prompt = f"""上次图表列映射生成有错误，请仅修正以下图表的配置。

【严格可用列名（只能从中选择，不得使用其他列名）】
数值列: {numeric_cols}
分类列: {categorical_cols}
时序列: {time_like_cols}

【上次错误原因】
{json.dumps(retry_needed, ensure_ascii=False, indent=2)}

【需要重新配置的图表规范】
{chr(10).join(retry_schema_lines)}

【用户问题】{query}

【输出格式】仅返回 JSON，不含任何说明文字：
{{
  "<chart_type>": {{"status":"ok", "title":"<简洁中文名称≤15字>", "<field>":"<列名>", ...}}
}}"""
            try:
                retry_text = ""
                for _r2 in range(3):
                    retry_resp = self.client.chat.completions.create(
                        model=get_model(ModelRole.STRUCT_JSON),
                        messages=[
                            {"role": "system", "content": "你是数据可视化配置专家，只返回JSON，不返回其他内容。"},
                            {"role": "user", "content": retry_prompt},
                        ],
                        temperature=0,
                        timeout=get_llm_timeout(self._model_preset),
                        max_tokens=2000,
                        response_format={"type": "json_object"},
                    )
                    retry_text = retry_resp.choices[0].message.content or ""
                    if retry_text.strip():
                        break
                    logger.warning("[chart_config] 重试 JSON mode 返回空 content，%d/2", _r2 + 1)
                retry_output = json.loads(extract_json_text(retry_text))

                for ct, retry_m in retry_output.items():
                    if ct not in retry_needed or retry_m.get("status") == "skip":
                        continue
                    spec = CHART_RENDER_SPEC.get(ct)
                    if not spec:
                        continue
                    req_fields_r = list(spec.get("required", {}).keys())
                    corrected_r = dict(retry_m)
                    # 对重试结果也做模糊修正
                    for field in req_fields_r:
                        val = corrected_r.get(field)
                        if isinstance(val, str) and field not in NON_COL_FIELDS and val not in all_cols:
                            close = difflib.get_close_matches(val, list(all_cols), n=1, cutoff=0.7)
                            if close:
                                corrected_r[field] = close[0]
                    errors_r = [
                        f"缺少 '{f}'"
                        for f in req_fields_r
                        if not corrected_r.get(f) or (
                            isinstance(corrected_r.get(f), str)
                            and f not in NON_COL_FIELDS
                            and corrected_r[f] not in all_cols
                        )
                    ]
                    if not errors_r:
                        clean_r: Dict[str, Any] = {"status": "ok"}
                        for k, v in corrected_r.items():
                            if k in ("status", "reason"):
                                continue
                            if isinstance(v, list):
                                clean_r[k] = [c for c in v if c in all_cols]
                            elif isinstance(v, str) and k not in NON_COL_FIELDS:
                                clean_r[k] = v if v in all_cols else None
                            else:
                                clean_r[k] = v
                        # 重试成功后同样做时序后处理
                        if ct in ("line", "area", "stacked_area", "step") and time_like_cols:
                            y_cols_r = clean_r.get("y_cols") or []
                            time_in_y_r = [c for c in y_cols_r if c in time_like_cols]
                            if time_in_y_r:
                                auto_x_r = time_in_y_r[0]
                                clean_r["y_cols"] = [c for c in y_cols_r if c not in time_like_cols]
                                if not clean_r.get("x_col"):
                                    clean_r["x_col"] = auto_x_r
                            if not clean_r.get("x_col"):
                                best_x_r = next(
                                    (c for c in time_like_cols if c in datetime_cols),
                                    time_like_cols[0]
                                )
                                clean_r["x_col"] = best_x_r
                            if not clean_r.get("y_cols"):
                                remaining_r = [c for c in numeric_cols
                                               if c not in time_like_cols and c != clean_r.get("x_col")]
                                if remaining_r:
                                    clean_r["y_cols"] = [remaining_r[0]]
                        validated_mappings[ct] = clean_r
                        logger.info(f"[chart_config] {ct} → 重试成功")
                    else:
                        logger.warning(f"[chart_config] {ct} → 重试仍失败: {errors_r}")
            except Exception as e:
                logger.warning(f"[chart_config] 重试异常: {e}")

        # ── 9. title 封闭：保证所有 ok 图表都有中文名称（此处是唯一兜底点）────────
        _CHART_CN: Dict[str, str] = {
            "histogram": "数值分布直方图", "boxplot": "数据分布箱线图",
            "heatmap": "特征热力图", "line": "趋势折线图",
            "bar": "分类对比条形图", "scatter": "变量关系散点图",
            "pie": "占比饼图", "stacked_bar": "堆叠条形图",
            "grouped_bar": "分组对比柱状图", "violin": "分布小提琴图",
            "kde": "核密度分布图", "area": "面积趋势图",
            "stacked_area": "堆叠面积图", "radar": "多维雷达图",
            "pairplot": "多变量配对图", "population_pyramid": "人口金字塔图",
            "percent_stacked_bar": "百分比堆叠柱图",
            "kpi_card": "KPI指标卡", "bullet": "目标达成子弹图",
            "gauge": "进度仪表盘", "waterfall": "增减瀑布图",
            "treemap": "层级矩形树图", "waffle": "华夫饼图",
            "sunburst": "旭日层级图", "sankey": "流向桑基图",
            "funnel": "转化漏斗图", "hexbin": "密度蜂巢图",
            "choropleth": "地区分布图", "bubble": "气泡关系图",
            "correlation_heatmap": "相关性热力图", "polar_bar": "极坐标柱图",
            "mirror_bar": "镜像对比图", "candlestick": "K线蜡烛图",
            "step": "阶梯趋势图", "pareto": "帕累托分析图",
            "control_chart": "SPC控制图", "qqplot": "正态QQ图",
            "gantt": "项目甘特图",
        }
        for ct, m in validated_mappings.items():
            if isinstance(m, dict) and m.get("status") == "ok" and not m.get("title"):
                m["title"] = _CHART_CN.get(ct, ct)

        # ── 10. 保存配置文件 ──────────────────────────────────────────────────
        config_file = None
        try:
            if self.save_charts:
                timestamp = self.artifact_namer.timestamp_token()
                config_data = {
                    "timestamp": timestamp,
                    "query": query,
                    "data_columns": {
                        "numeric": numeric_cols,
                        "categorical": categorical_cols,
                        "datetime": datetime_cols,
                    },
                    "chart_types": chart_types,
                    "binned_columns": binned_columns,
                    "column_mappings": validated_mappings,
                }
                config_path = os.path.join(self.charts_path, f"chart_config_{timestamp}.json")
                with open(config_path, "w", encoding="utf-8") as f:
                    json.dump(config_data, f, ensure_ascii=False, indent=2)
                config_file = config_path
                logger.info(f"[chart_config] 配置文件已保存: {config_path}")
        except Exception as e:
            logger.warning(f"[chart_config] 配置文件保存失败: {e}")

        ok_n   = sum(1 for m in validated_mappings.values() if isinstance(m, dict) and m.get("status") == "ok")
        skip_n = sum(1 for m in validated_mappings.values() if isinstance(m, dict) and m.get("status") == "skip")
        logger.info(f"[chart_config] 完成: {ok_n} ok, {skip_n} skip")
        return {"column_mappings": validated_mappings, "config_file": config_file}

    # ── 表格渲染规范（字段名与 create_table_*() 方法签名完全对齐）─────────────────
    TABLE_RENDER_SPEC: Dict[str, Any] = {
        "basic_stats": {
            "cond": "≥1 数值列",
            "required": {"value_cols": "List[str] : 需要计算统计量的数值列名列表"},
            "optional": {},
        },
        "crosstab": {
            "cond": "≥2 分类列",
            "required": {
                "row_col": "str : 行索引的分类列名",
                "col_col": "str : 列索引的分类列名（须与 row_col 不同）",
            },
            "optional": {"value_col": "str|null : 聚合的数值列名（不填则按计数）"},
        },
        "pivot": {
            "cond": "≥1 分类列 + ≥1 数值列",
            "required": {
                "index_col":  "str : 透视表行索引的分类列名",
                "value_cols": "List[str] : 聚合的数值列名列表",
            },
            "optional": {
                "columns_col": "str|null : 透视表列索引的分类列名",
                "agg_func":    "str : 聚合函数 mean/sum/count/min/max，默认 mean",
            },
        },
        "groupby": {
            "cond": "≥1 分类列 + ≥1 数值列",
            "required": {
                "group_col":  "str : 分组的分类列名",
                "value_cols": "List[str] : 聚合的数值列名列表",
            },
            "optional": {
                "agg_funcs": "List[str] : 聚合函数列表 sum/mean/count/min/max，默认 [sum, mean, count]",
            },
        },
        "sorted": {
            "cond": "≥1 列（数值或分类均可）",
            "required": {"sort_col": "str : 排序依据的列名"},
            "optional": {
                "ascending": "bool : 是否升序，默认 false（降序）",
                "top_n":     "int : 取前 N 行，默认 20",
            },
        },
        "correlation": {
            "cond": "≥2 数值列",
            "required": {"value_cols": "List[str] : 计算相关系数的数值列名列表（至少2列）"},
            "optional": {"method": "str : pearson/spearman/kendall，默认 pearson"},
        },
        "comparison": {
            "cond": "≥2 数值列",
            "required": {"value_cols": "List[str] : 对比的数值列名列表（至少2列）"},
            "optional": {},
        },
        "trend": {
            "cond": "≥1 数值列（推荐含时间列）",
            "required": {"value_cols": "List[str] : 趋势分析的数值列名列表"},
            "optional": {
                "time_col": "str|null : 时间/序号列名（若有则按该列排序）",
                "top_n":    "int : 取前 N 行，默认 20",
            },
        },
    }

    def _determine_table_types(self, query: str, df: pd.DataFrame) -> List[str]:
        """
        使用 LLM 智能判断需要生成什么类型的表格
        
        Args:
            query: 用户查询
            df: 数据 DataFrame
        
        Returns:
            需要生成的表格类型列表
        """
        try:
            numeric_cols = df.select_dtypes(include=['number']).columns.tolist()
            categorical_cols = df.select_dtypes(include=['object', 'category']).columns.tolist()
            
            table_types = {
                "basic_stats": "基础统计表 - 显示基本统计信息",
                "crosstab": "交叉表 - 两个分类变量的交叉统计",
                "pivot": "透视表 - 数据透视分析",
                "groupby": "分组汇总表 - 按分组统计",
                "sorted": "排序表 - 按某个指标排序",
                "correlation": "相关性表 - 显示相关系数",
                "comparison": "对比表 - 多个指标的对比",
                "trend": "趋势表 - 时间序列数据"
            }
            
            prompt = f"""你是一个数据分析专家。根据用户的问题和数据特征，判断需要生成哪些表格。

【用户问题】
{query}

【数据特征】
- 数值列: {', '.join(numeric_cols) if numeric_cols else '无'}
- 分类列: {', '.join(categorical_cols) if categorical_cols else '无'}
- 数据行数: {len(df)}

【可选表格类型】
{json.dumps(table_types, ensure_ascii=False, indent=2)}

请根据用户问题，选择合适的表格类型。注意：
1. 数据分析类问题**默认生成 1-2 个辅助表格**（如 groupby 或 basic_stats），帮助用户看到真实数字
2. 只选择与问题真正相关的表格类型
3. 最多选择 2-3 个表格，避免冗余
4. 如果数据不适合某种表格，不要选择
5. 用户明确说"不需要表格"时，返回空列表

请以 JSON 格式返回，格式示例：
{{
  "table_types": ["basic_stats", "groupby"],
  "reason": "用户询问统计信息和分组汇总"
}}

只返回 JSON，不要其他内容。"""
            
            result_text = ""
            for _retry in range(3):
                response = self.client.chat.completions.create(
                    model=get_model(ModelRole.STRUCT_JSON),
                    messages=[
                        {
                            "role": "system",
                            "content": "你是一个数据分析专家，能够准确判断需要什么类型的表格。"
                        },
                        {
                            "role": "user",
                            "content": prompt
                        }
                    ],
                    temperature=0.3,
                    timeout=get_llm_timeout(self._model_preset),
                    max_tokens=500,
                    response_format={"type": "json_object"},
                )
                result_text = response.choices[0].message.content or ""
                if result_text.strip():
                    break
                logger.warning("[table_types] JSON mode 返回空 content，重试 %d/2", _retry + 1)

            try:
                result = json.loads(extract_json_text(result_text))
                table_types_needed = result.get("table_types", [])
                reason = result.get("reason", "")

                logger.info(f"LLM 判断需要生成表格: {table_types_needed}, 原因: {reason}")
                return table_types_needed

            except json.JSONDecodeError:
                logger.warning(f"无法解析 LLM 返回的 JSON: {result_text}")
                return []
        
        except Exception as e:
            logger.error(f"判断表格类型失败: {str(e)}")
            return []

    def _generate_table_config(self, query: str, df: pd.DataFrame,
                                table_types: List[str]) -> Dict[str, Any]:
        """
        使用 LLM 为已确定的表格类型生成精确的列映射配置，并保存为 JSON 配置文件。

        Args:
            query: 用户查询
            df: 数据 DataFrame
            table_types: 已确定需要生成的表格类型列表

        Returns:
            {
              "column_mappings": {表格类型 -> 列角色映射字典},
              "config_file": 保存的 JSON 配置文件绝对路径（或 None）
            }
        """
        if not table_types:
            return {"column_mappings": {}, "config_file": None}

        numeric_cols     = df.select_dtypes(include=['number']).columns.tolist()
        categorical_cols = df.select_dtypes(include=['object', 'category']).columns.tolist()
        datetime_cols    = df.select_dtypes(include=['datetime64']).columns.tolist()
        all_cols         = set(df.columns.tolist())

        TABLE_RENDER_SPEC = DataAnalysisEngine.TABLE_RENDER_SPEC

        # ── 1. 构建数据上下文 ─────────────────────────────────────────────────
        numeric_ctx = []
        for col in numeric_cols:
            try:
                s = df[col].describe()
                numeric_ctx.append(
                    f"  {col}: min={s['min']:.4g}, max={s['max']:.4g}, "
                    f"mean={s['mean']:.4g}, std={s['std']:.4g}"
                )
            except Exception:
                numeric_ctx.append(f"  {col}: (统计失败)")

        cat_ctx = []
        for col in categorical_cols:
            unique_vals = df[col].dropna().unique()
            n = len(unique_vals)
            sample = list(unique_vals[:20])
            suffix = " …（已截断）" if n > 20 else ""
            cat_ctx.append(f"  {col}: {n}个唯一值 → {sample}{suffix}")

        data_context = (
            f"数值列（共 {len(numeric_cols)} 列）:\n"
            + ("\n".join(numeric_ctx) or "  (无)") + "\n\n"
            + f"分类列（共 {len(categorical_cols)} 列）:\n"
            + ("\n".join(cat_ctx) or "  (无)") + "\n\n"
            + f"日期时间列: " + (", ".join(datetime_cols) if datetime_cols else "(无)")
        )

        # ── 2. 构建字段规范文本 ───────────────────────────────────────────────
        config_targets = [tt for tt in table_types if tt in TABLE_RENDER_SPEC]
        schema_lines = []
        for tt in config_targets:
            s = TABLE_RENDER_SPEC[tt]
            lines = [f"─── {tt} " + "─" * max(0, 44 - len(tt))]
            lines.append(f"  生成条件: {s.get('cond', '')}")
            if s.get("required"):
                lines.append("  必填字段:")
                for field, desc in s["required"].items():
                    lines.append(f"    {field}: {desc}")
            if s.get("optional"):
                lines.append("  可选字段:")
                for field, desc in s["optional"].items():
                    lines.append(f"    {field}: {desc}")
            schema_lines.append("\n".join(lines))
        schema_text = "\n\n".join(schema_lines) if schema_lines else "(无需配置表格)"

        # ── 3. 构建 Prompt ────────────────────────────────────────────────────
        prompt = f"""你是数据分析配置专家。根据下方数据详情与各表格字段规范，为每个表格生成精确的列映射配置。

【用户问题】
{query}

【数据列详情】
{data_context}

【数据前10行】
{df.head(10).to_string()}

【各表格字段规范（仅为下列表格生成配置）】
{schema_text}

【配置规则】
1. 所有列名须来自"数据列详情"中真实存在的列，禁止虚构列名
2. 根据用户问题语义选取最相关的列（勿默认第一列）
3. 若数据不满足生成条件，设 "status":"skip" 并简述原因
4. 列表字段（value_cols, agg_funcs 等）使用 JSON 数组
5. bool/int 类型字段（ascending, top_n）输出对应 JSON 类型（非字符串）
6. 每个表格必须包含 "title" 字段：一句简洁的中文名称（≤15字），描述该表格的核心内容（如"各区域销售汇总"、"产品相关性分析"），用于文件命名

【输出格式】仅返回 JSON，不包含任何其他内容：
{{
  "<table_type>": {{"status":"ok", "title":"<表格名称>", "<field>":"<value>", ...}},
  "<table_type2>": {{"status":"skip", "reason":"<原因>"}}
}}"""

        # ── 4. LLM 调用 ───────────────────────────────────────────────────────
        raw_output: Dict[str, Any] = {}
        try:
            result_text = ""
            for _retry in range(3):
                response = self.client.chat.completions.create(
                    model=get_model(ModelRole.STRUCT_JSON),
                    messages=[
                        {"role": "system",
                         "content": "你是数据分析配置专家，根据数据详情和字段规范输出精确的列映射 JSON，不输出其他内容。"},
                        {"role": "user", "content": prompt}
                    ],
                    temperature=0.05,
                    timeout=get_llm_timeout(self._model_preset),
                    max_tokens=2000,
                    response_format={"type": "json_object"},
                )
                result_text = response.choices[0].message.content or ""
                if result_text.strip():
                    break
                logger.warning("[table_config] JSON mode 返回空 content，重试 %d/2", _retry + 1)
            raw_output = json.loads(extract_json_text(result_text))
            logger.info(f"[table_config] LLM 返回 keys: {list(raw_output.keys())}")
        except Exception as e:
            logger.warning(f"[table_config] LLM 调用/解析失败: {e}，全部表格设为 skip")
            raw_output = {tt: {"status": "skip", "reason": f"LLM 配置生成失败: {e}"}
                          for tt in config_targets}

        # ── 5. Schema 验证 ─────────────────────────────────────────────────────
        # 非列名字段，跳过列名校验
        NON_COL_FIELDS = {"agg_func", "agg_funcs", "method", "ascending", "top_n", "title"}
        validated_mappings: Dict[str, Any] = {}

        for tt in table_types:
            raw_m = raw_output.get(tt, {})

            if raw_m.get("status") == "skip":
                validated_mappings[tt] = raw_m
                logger.info(f"[table_config] {tt} → skip: {raw_m.get('reason', '')}")
                continue

            spec = TABLE_RENDER_SPEC.get(tt)
            if not spec:
                validated_mappings[tt] = {"status": "ok", **raw_m}
                continue

            req_fields = list(spec.get("required", {}).keys())
            errors: List[str] = []
            for field in req_fields:
                val = raw_m.get(field)
                if val is None or val == "":
                    errors.append(f"缺少必填字段 '{field}'")
                elif isinstance(val, str) and field not in NON_COL_FIELDS and val not in all_cols:
                    errors.append(f"'{field}'='{val}' 不是有效列名")
                elif isinstance(val, list):
                    invalid = [c for c in val if isinstance(c, str) and c not in all_cols]
                    if invalid:
                        errors.append(f"'{field}' 含无效列名 {invalid}")
                    if not val:
                        errors.append(f"'{field}' 数组为空")

            if errors:
                reason = "; ".join(errors)
                validated_mappings[tt] = {"status": "skip", "reason": f"字段验证失败: {reason}"}
                logger.warning(f"[table_config] {tt} → skip (验证): {reason}")
                continue

            # 验证通过：清洗可选字段中的无效列名
            clean_m: Dict[str, Any] = {"status": "ok"}
            for k, v in raw_m.items():
                if k in ("status", "reason"):
                    continue
                if v is None:
                    clean_m[k] = None
                elif isinstance(v, list):
                    if k in NON_COL_FIELDS:
                        clean_m[k] = v
                    else:
                        clean_m[k] = [c for c in v if isinstance(c, str) and c in all_cols]
                elif isinstance(v, str) and k not in NON_COL_FIELDS:
                    clean_m[k] = v if v in all_cols else None
                else:
                    clean_m[k] = v
            validated_mappings[tt] = clean_m
            logger.info(f"[table_config] {tt} → ok")

        # ── 6. title 封闭：保证所有 ok 表格都有中文名称（此处是唯一兜底点）────────
        _TABLE_CN: Dict[str, str] = {
            "basic_stats": "基础统计表", "crosstab": "交叉分析表",
            "pivot": "数据透视表", "groupby": "分组汇总表",
            "sorted": "排序排名表", "correlation": "相关性分析表",
            "comparison": "多指标对比表", "trend": "趋势分析表",
        }
        for tt, m in validated_mappings.items():
            if isinstance(m, dict) and m.get("status") == "ok" and not m.get("title"):
                m["title"] = _TABLE_CN.get(tt, tt)

        # ── 7. 保存配置文件 ───────────────────────────────────────────────────
        config_file = None
        try:
            if self.save_charts:
                timestamp = self.artifact_namer.timestamp_token()
                config_data = {
                    "timestamp": timestamp,
                    "query": query,
                    "data_columns": {
                        "numeric": numeric_cols,
                        "categorical": categorical_cols,
                        "datetime": datetime_cols,
                    },
                    "table_types": table_types,
                    "column_mappings": validated_mappings,
                }
                config_path = os.path.join(self.charts_path, f"table_config_{timestamp}.json")
                with open(config_path, "w", encoding="utf-8") as f:
                    json.dump(config_data, f, ensure_ascii=False, indent=2)
                config_file = config_path
                logger.info(f"[table_config] 配置文件已保存: {config_path}")
        except Exception as e:
            logger.warning(f"[table_config] 配置文件保存失败: {e}")

        ok_n   = sum(1 for m in validated_mappings.values() if isinstance(m, dict) and m.get("status") == "ok")
        skip_n = sum(1 for m in validated_mappings.values() if isinstance(m, dict) and m.get("status") == "skip")
        logger.info(f"[table_config] 完成: {ok_n} ok, {skip_n} skip")
        return {"column_mappings": validated_mappings, "config_file": config_file}

    @_serialized_static_render
    def generate_charts(self, df: pd.DataFrame, chart_types: Optional[List[str]] = None, binned_columns: Optional[List[str]] = None, column_mappings: Optional[Dict[str, Any]] = None) -> List[str]:
        """
        根据数据自动生成常见图表

        Args:
            df: pandas DataFrame
            chart_types: 需要生成的图表类型列表，如果为 None 则生成所有图表
            binned_columns: 需要分箱的数值列名称列表
            column_mappings: 各图表类型的列映射字典，由 LLM 推断的最优列分配

        Returns:
            生成的图表文件列表
        """
        chart_files = []

        if not self.save_charts:
            return chart_files

        try:
            if chart_types is None:
                chart_types = ["histogram", "boxplot", "heatmap", "line", "bar", "scatter"]

            if binned_columns is None:
                binned_columns = []

            if column_mappings is None:
                column_mappings = {}

            if not chart_types:
                logger.info("没有需要生成的图表")
                return chart_files

            # 生成时间戳
            timestamp = self.artifact_namer.timestamp_token()

            def _skip(ct: str, m: dict) -> bool:
                """status 不为 ok 时记录日志并返回 True（跳过绘制）"""
                if m.get("status") != "ok":
                    logger.info(f"跳过 {ct}: {m.get('reason', '无有效配置')}")
                    return True
                return False

            # 1. 直方图
            if "histogram" in chart_types:
                m = column_mappings.get("histogram", {})
                if not _skip("histogram", m):
                    try:
                        col       = m["col"]
                        color_col = m.get("color_col")
                        hist_cols = [col] if col and col in df.columns else []
                        if hist_cols:
                            if color_col and color_col in df.columns and len(hist_cols) == 1:
                                categories = df[color_col].dropna().unique()[:5]
                                fig, ax = plt.subplots(figsize=(10, 5))
                                for cat in categories:
                                    data = df[df[color_col] == cat][hist_cols[0]].dropna()
                                    ax.hist(data, bins=20, alpha=0.6, label=str(cat), edgecolor='black')
                                ax.set_title(f'{hist_cols[0]} 分布直方图 (按 {color_col} 分组)')
                                ax.set_xlabel(hist_cols[0])
                                ax.set_ylabel('频数')
                                ax.legend()
                                ax.grid(axis='y', alpha=0.3)
                            else:
                                fig, axes = plt.subplots(1, min(3, len(hist_cols)), figsize=(15, 4))
                                if len(hist_cols) == 1:
                                    axes = [axes]
                                for idx, col in enumerate(hist_cols):
                                    axes[idx].hist(df[col].dropna(), bins=20, color='steelblue', edgecolor='black', alpha=0.7)
                                    axes[idx].set_title(f'{col} - 直方图')
                                    axes[idx].set_xlabel(col)
                                    axes[idx].set_ylabel('频数')
                                    axes[idx].grid(axis='y', alpha=0.3)
                            plt.tight_layout()
                            chart_path = os.path.join(self.charts_path, f'chart_{timestamp}_histogram.png')
                            plt.savefig(chart_path, dpi=100, bbox_inches='tight')
                            plt.close()
                            chart_files.append(f'chart_{timestamp}_histogram.png')
                            logger.info(f"生成直方图: {chart_path}")
                    except Exception as e:
                        logger.warning(f"生成直方图失败: {str(e)}")

            # 1.5 箱线图
            if "boxplot" in chart_types:
                m = column_mappings.get("boxplot", {})
                if not _skip("boxplot", m):
                    try:
                        y_col = m["y_col"]
                        x_col = m.get("x_col")
                        fig, ax = plt.subplots(figsize=(10, 6))
                        if x_col and x_col in df.columns:
                            categories   = df[x_col].dropna().unique()[:8]
                            data_groups  = [df[df[x_col] == cat][y_col].dropna().values for cat in categories]
                            ax.boxplot(data_groups, labels=[str(c) for c in categories])
                            ax.set_title(f'{y_col} 箱线图 (按 {x_col} 分组)')
                            ax.set_xlabel(x_col)
                        else:
                            ax.boxplot(df[y_col].dropna().values)
                            ax.set_title(f'{y_col} 箱线图')
                        ax.set_ylabel(y_col)
                        ax.grid(axis='y', alpha=0.3)
                        plt.tight_layout()
                        chart_path = os.path.join(self.charts_path, f'chart_{timestamp}_boxplot.png')
                        plt.savefig(chart_path, dpi=100, bbox_inches='tight')
                        plt.close()
                        chart_files.append(f'chart_{timestamp}_boxplot.png')
                        logger.info(f"生成箱线图: {chart_path}")
                    except Exception as e:
                        logger.warning(f"生成箱线图失败: {str(e)}")

            # 1.6 热力图
            if "heatmap" in chart_types:
                m = column_mappings.get("heatmap", {})
                if not _skip("heatmap", m):
                    try:
                        heatmap_cols = m["numeric_cols"]
                        if len(heatmap_cols) >= 2:
                            fig, ax = plt.subplots(figsize=(10, 8))
                            corr_matrix = df[heatmap_cols].corr()
                            sns.heatmap(corr_matrix, annot=True, fmt='.2f', cmap='coolwarm',
                                        center=0, square=True, ax=ax, cbar_kws={'label': '相关系数'})
                            ax.set_title('相关性热力图')
                            plt.tight_layout()
                            chart_path = os.path.join(self.charts_path, f'chart_{timestamp}_heatmap.png')
                            plt.savefig(chart_path, dpi=100, bbox_inches='tight')
                            plt.close()
                            chart_files.append(f'chart_{timestamp}_heatmap.png')
                            logger.info(f"生成热力图: {chart_path}")
                    except Exception as e:
                        logger.warning(f"生成热力图失败: {str(e)}")

            # 1.7 折线图
            if "line" in chart_types:
                m = column_mappings.get("line", {})
                if not _skip("line", m):
                    try:
                        y_cols     = m["y_cols"]
                        x_col      = m.get("x_col")
                        color_col  = m.get("color_col")
                        fig, ax    = plt.subplots(figsize=(12, 6))

                        if color_col and color_col in df.columns:
                            # 长表模式：按 color_col 分组，每组一条折线
                            y_col  = y_cols[0] if y_cols else df.select_dtypes(include="number").columns[0]
                            groups = df[color_col].unique()
                            colors_line = plt.cm.tab10.colors
                            for i, grp in enumerate(groups):
                                sub = df[df[color_col] == grp]
                                x_data = sub[x_col] if x_col and x_col in df.columns else range(len(sub))
                                ax.plot(x_data, sub[y_col],
                                        marker='o', label=str(grp),
                                        color=colors_line[i % 10], linewidth=2, alpha=0.85)
                            ax.set_xlabel(x_col or '索引')
                            ax.set_ylabel(y_col)
                            ax.set_title(f'{y_col} 趋势（按 {color_col} 分组）')
                        else:
                            # 宽表模式：y_cols 中每列各绘一条线
                            x_data = df[x_col] if x_col and x_col in df.columns else range(len(df))
                            for col in y_cols:
                                if col in df.columns:
                                    ax.plot(x_data, df[col], marker='o', label=col, linewidth=2, alpha=0.7)
                            ax.set_xlabel(x_col or '行索引')
                            ax.set_ylabel('数值')
                            ax.set_title('趋势图')

                        ax.legend()
                        ax.grid(True, alpha=0.3)
                        plt.tight_layout()
                        chart_path = os.path.join(self.charts_path, f'chart_{timestamp}_line.png')
                        plt.savefig(chart_path, dpi=100, bbox_inches='tight')
                        plt.close()
                        chart_files.append(f'chart_{timestamp}_line.png')
                        logger.info(f"生成趋势图: {chart_path}")
                    except Exception as e:
                        logger.warning(f"生成趋势图失败: {str(e)}")

            # 2. 条形图
            if "bar" in chart_types:
                m = column_mappings.get("bar", {})
                if not _skip("bar", m):
                    try:
                        x_col    = m["x_col"]
                        y_col    = m["y_col"]
                        agg_func = m.get("agg_func", "mean")
                        if agg_func not in ("mean", "sum", "count"):
                            agg_func = "mean"
                        group_data = df.groupby(x_col)[y_col].agg(agg_func).sort_values(ascending=False)
                        fig, ax = plt.subplots(figsize=(12, 5))
                        ax.bar(range(len(group_data)), group_data.values, color='coral', alpha=0.7, edgecolor='black')
                        ax.set_title(f'{x_col} vs {y_col} ({agg_func})')
                        ax.set_xlabel(x_col)
                        ax.set_ylabel(y_col)
                        ax.set_xticks(range(len(group_data)))
                        ax.set_xticklabels(group_data.index, rotation=45, ha='right')
                        ax.grid(axis='y', alpha=0.3)
                        plt.tight_layout()
                        chart_path = os.path.join(self.charts_path, f'chart_{timestamp}_bar.png')
                        plt.savefig(chart_path, dpi=100, bbox_inches='tight')
                        plt.close()
                        chart_files.append(f'chart_{timestamp}_bar.png')
                        logger.info(f"生成条形图: {chart_path}")
                    except Exception as e:
                        logger.warning(f"生成条形图失败: {str(e)}")

            # 3. 散点图
            if "scatter" in chart_types:
                m = column_mappings.get("scatter", {})
                if not _skip("scatter", m):
                    try:
                        x_col     = m["x_col"]
                        y_col     = m["y_col"]
                        color_col = m.get("color_col")
                        fig, ax = plt.subplots(figsize=(10, 6))
                        if color_col and color_col in df.columns:
                            for cat in df[color_col].dropna().unique()[:8]:
                                mask = df[color_col] == cat
                                ax.scatter(df.loc[mask, x_col], df.loc[mask, y_col], alpha=0.6, s=50, label=str(cat))
                            ax.legend(title=color_col)
                        else:
                            ax.scatter(df[x_col], df[y_col], alpha=0.6, s=50, color='green', edgecolors='black')
                        ax.set_title(f'{x_col} vs {y_col}')
                        ax.set_xlabel(x_col)
                        ax.set_ylabel(y_col)
                        ax.grid(True, alpha=0.3)
                        plt.tight_layout()
                        chart_path = os.path.join(self.charts_path, f'chart_{timestamp}_scatter.png')
                        plt.savefig(chart_path, dpi=100, bbox_inches='tight')
                        plt.close()
                        chart_files.append(f'chart_{timestamp}_scatter.png')
                        logger.info(f"生成散点图: {chart_path}")
                    except Exception as e:
                        logger.warning(f"生成散点图失败: {str(e)}")

            # 4. 饼图
            if "pie" in chart_types:
                m = column_mappings.get("pie", {})
                if not _skip("pie", m):
                    try:
                        cat_col = m["names_col"]
                        num_col = m["values_col"]
                        unique_cats = df[cat_col].nunique()
                        pie_data    = df.groupby(cat_col)[num_col].sum()
                        if unique_cats > 10:
                            pie_data  = pie_data.nlargest(8)
                            other_sum = df.groupby(cat_col)[num_col].sum().sum() - pie_data.sum()
                            if other_sum > 0:
                                pie_data['其他'] = other_sum
                            logger.info(f"饼图分类值过多({unique_cats}个)，取Top 8 + 其他")
                        fig, ax = plt.subplots(figsize=(10, 8))
                        colors = plt.cm.Set3.colors[:len(pie_data)]
                        ax.pie(pie_data.values, labels=pie_data.index, autopct='%1.1f%%',
                               startangle=90, colors=colors)
                        ax.set_title(f'{cat_col} - {num_col} 占比')
                        plt.tight_layout()
                        chart_path = os.path.join(self.charts_path, f'chart_{timestamp}_pie.png')
                        plt.savefig(chart_path, dpi=100, bbox_inches='tight')
                        plt.close()
                        chart_files.append(f'chart_{timestamp}_pie.png')
                        logger.info(f"生成饼图: {chart_path}")
                    except Exception as e:
                        logger.warning(f"生成饼图失败: {str(e)}")
            
            # 5. 堆叠条形图
            if "stacked_bar" in chart_types:
                m = column_mappings.get("stacked_bar", {})
                if not _skip("stacked_bar", m):
                    try:
                        x_col     = m["x_col"]
                        y_col     = m["y_col"]
                        color_col = m["color_col"]
                        fig, ax = plt.subplots(figsize=(12, 6))
                        pivot_data = df.pivot_table(index=x_col, columns=color_col, values=y_col, aggfunc='sum')
                        pivot_data.plot(kind='bar', stacked=True, ax=ax, colormap='viridis')
                        ax.set_title(f'{x_col} vs {color_col} - 堆叠条形图')
                        ax.set_xlabel(x_col)
                        ax.set_ylabel(y_col)
                        ax.legend(title=color_col)
                        plt.tight_layout()
                        chart_path = os.path.join(self.charts_path, f'chart_{timestamp}_stacked_bar.png')
                        plt.savefig(chart_path, dpi=100, bbox_inches='tight')
                        plt.close()
                        chart_files.append(f'chart_{timestamp}_stacked_bar.png')
                        logger.info(f"生成堆叠条形图: {chart_path}")
                    except Exception as e:
                        logger.warning(f"生成堆叠条形图失败: {str(e)}")

            # 6. 分组条形图
            if "grouped_bar" in chart_types:
                m = column_mappings.get("grouped_bar", {})
                if not _skip("grouped_bar", m):
                    try:
                        x_col     = m["x_col"]
                        y_col     = m["y_col"]
                        color_col = m["color_col"]
                        fig, ax = plt.subplots(figsize=(12, 6))
                        pivot_data = df.pivot_table(index=x_col, columns=color_col, values=y_col, aggfunc='mean')
                        pivot_data.plot(kind='bar', ax=ax, colormap='plasma')
                        ax.set_title(f'{x_col} vs {color_col} - 分组条形图')
                        ax.set_xlabel(x_col)
                        ax.set_ylabel(y_col)
                        ax.legend(title=color_col)
                        plt.tight_layout()
                        chart_path = os.path.join(self.charts_path, f'chart_{timestamp}_grouped_bar.png')
                        plt.savefig(chart_path, dpi=100, bbox_inches='tight')
                        plt.close()
                        chart_files.append(f'chart_{timestamp}_grouped_bar.png')
                        logger.info(f"生成分组条形图: {chart_path}")
                    except Exception as e:
                        logger.warning(f"生成分组条形图失败: {str(e)}")

            # 7. 小提琴图
            if "violin" in chart_types:
                m = column_mappings.get("violin", {})
                if not _skip("violin", m):
                    try:
                        y_col = m["y_col"]
                        x_col = m["x_col"]
                        fig, ax = plt.subplots(figsize=(10, 6))
                        categories   = df[x_col].dropna().unique()[:5]
                        data_to_plot = [df[df[x_col] == cat][y_col].dropna().values for cat in categories]
                        ax.violinplot(data_to_plot, positions=range(len(categories)), showmeans=True)
                        ax.set_xticks(range(len(categories)))
                        ax.set_xticklabels(categories, rotation=45, ha='right')
                        ax.set_title(f'{x_col} - {y_col} 小提琴图')
                        ax.set_ylabel(y_col)
                        ax.grid(True, alpha=0.3)
                        plt.tight_layout()
                        chart_path = os.path.join(self.charts_path, f'chart_{timestamp}_violin.png')
                        plt.savefig(chart_path, dpi=100, bbox_inches='tight')
                        plt.close()
                        chart_files.append(f'chart_{timestamp}_violin.png')
                        logger.info(f"生成小提琴图: {chart_path}")
                    except Exception as e:
                        logger.warning(f"生成小提琴图失败: {str(e)}")

            # 8. 核密度图
            if "kde" in chart_types:
                m = column_mappings.get("kde", {})
                if not _skip("kde", m):
                    try:
                        kde_cols = m["cols"]
                        fig, ax = plt.subplots(figsize=(12, 6))
                        for col in kde_cols:
                            if col in df.columns:
                                df[col].plot(kind='kde', ax=ax, label=col, linewidth=2)
                        ax.set_title('核密度图')
                        ax.set_xlabel('数值')
                        ax.set_ylabel('密度')
                        ax.legend()
                        ax.grid(True, alpha=0.3)
                        plt.tight_layout()
                        chart_path = os.path.join(self.charts_path, f'chart_{timestamp}_kde.png')
                        plt.savefig(chart_path, dpi=100, bbox_inches='tight')
                        plt.close()
                        chart_files.append(f'chart_{timestamp}_kde.png')
                        logger.info(f"生成核密度图: {chart_path}")
                    except Exception as e:
                        logger.warning(f"生成核密度图失败: {str(e)}")

            # 9. 面积图
            if "area" in chart_types:
                m = column_mappings.get("area", {})
                if not _skip("area", m):
                    try:
                        y_cols = m["y_cols"]
                        x_col  = m.get("x_col")
                        fig, ax = plt.subplots(figsize=(12, 6))
                        for col in y_cols:
                            if col in df.columns:
                                ax.fill_between(range(len(df)), df[col], alpha=0.5, label=col)
                                ax.plot(range(len(df)), df[col], linewidth=1)
                        ax.set_title('面积图')
                        ax.set_xlabel(x_col if x_col else '索引')
                        ax.set_ylabel('数值')
                        ax.legend()
                        ax.grid(True, alpha=0.3)
                        plt.tight_layout()
                        chart_path = os.path.join(self.charts_path, f'chart_{timestamp}_area.png')
                        plt.savefig(chart_path, dpi=100, bbox_inches='tight')
                        plt.close()
                        chart_files.append(f'chart_{timestamp}_area.png')
                        logger.info(f"生成面积图: {chart_path}")
                    except Exception as e:
                        logger.warning(f"生成面积图失败: {str(e)}")

            # 10. 堆叠面积图
            if "stacked_area" in chart_types:
                m = column_mappings.get("stacked_area", {})
                if not _skip("stacked_area", m):
                    try:
                        sa_y_cols = m["y_cols"]
                        x_col     = m.get("x_col")
                        if len(sa_y_cols) >= 2:
                            fig, ax = plt.subplots(figsize=(12, 6))
                            df[sa_y_cols].plot(kind='area', stacked=True, ax=ax, colormap='coolwarm', alpha=0.7)
                            ax.set_title('堆叠面积图')
                            ax.set_xlabel(x_col if x_col else '索引')
                            ax.set_ylabel('累积数值')
                            ax.legend(title='系列')
                            plt.tight_layout()
                            chart_path = os.path.join(self.charts_path, f'chart_{timestamp}_stacked_area.png')
                            plt.savefig(chart_path, dpi=100, bbox_inches='tight')
                            plt.close()
                            chart_files.append(f'chart_{timestamp}_stacked_area.png')
                            logger.info(f"生成堆叠面积图: {chart_path}")
                    except Exception as e:
                        logger.warning(f"生成堆叠面积图失败: {str(e)}")

            # 11. 雷达图
            if "radar" in chart_types:
                m = column_mappings.get("radar", {})
                if not _skip("radar", m):
                    try:
                        from math import pi
                        radar_cols = m["numeric_cols"]
                        group_col  = m.get("group_col")
                        if len(radar_cols) >= 3:
                            fig, ax = plt.subplots(figsize=(10, 10), subplot_kw=dict(projection='polar'))
                            N      = len(radar_cols)
                            angles = [n / float(N) * 2 * pi for n in range(N)]
                            angles += angles[:1]
                            if group_col and group_col in df.columns:
                                groups = df[group_col].dropna().unique()[:5]
                                for grp in groups:
                                    grp_df = df[df[group_col] == grp][radar_cols]
                                    values = grp_df.mean().values.tolist()
                                    values += values[:1]
                                    ax.plot(angles, values, 'o-', linewidth=2, label=str(grp))
                                    ax.fill(angles, values, alpha=0.1)
                            else:
                                for idx in range(min(5, len(df))):
                                    values = df[radar_cols].iloc[idx].values.tolist()
                                    values += values[:1]
                                    ax.plot(angles, values, 'o-', linewidth=2, label=f'行 {idx+1}')
                                    ax.fill(angles, values, alpha=0.1)
                            ax.set_xticks(angles[:-1])
                            ax.set_xticklabels(radar_cols)
                            ax.set_title('雷达图')
                            ax.legend(loc='upper right', bbox_to_anchor=(1.3, 1.0))
                            plt.tight_layout()
                            chart_path = os.path.join(self.charts_path, f'chart_{timestamp}_radar.png')
                            plt.savefig(chart_path, dpi=100, bbox_inches='tight')
                            plt.close()
                            chart_files.append(f'chart_{timestamp}_radar.png')
                            logger.info(f"生成雷达图: {chart_path}")
                    except Exception as e:
                        logger.warning(f"生成雷达图失败: {str(e)}")

            # 12. 配对图
            if "pairplot" in chart_types:
                m = column_mappings.get("pairplot", {})
                if not _skip("pairplot", m):
                    try:
                        pair_cols = m["numeric_cols"]
                        color_col = m.get("color_col")
                        if len(pair_cols) >= 2:
                            plot_df = df[pair_cols + ([color_col] if color_col and color_col in df.columns else [])].dropna()
                            hue     = color_col if color_col and color_col in plot_df.columns else None
                            fig = sns.pairplot(plot_df, hue=hue, diag_kind='hist', plot_kws={'alpha': 0.6})
                            fig.suptitle('配对图', y=1.02)
                            plt.tight_layout()
                            chart_path = os.path.join(self.charts_path, f'chart_{timestamp}_pairplot.png')
                            plt.savefig(chart_path, dpi=100, bbox_inches='tight')
                            plt.close()
                            chart_files.append(f'chart_{timestamp}_pairplot.png')
                            logger.info(f"生成配对图: {chart_path}")
                    except Exception as e:
                        logger.warning(f"生成配对图失败: {str(e)}")

            # 13. 人口金字塔图（Back-to-back 水平条形图，支持宽表/长表两种格式）
            if "population_pyramid" in chart_types:
                m = column_mappings.get("population_pyramid", {})
                if not _skip("population_pyramid", m):
                    try:
                        cat_col      = m.get("category_col")
                        group_col_pp = m.get("group_col")   # 长表：分组列
                        value_col_pp = m.get("value_col")   # 长表：数量列
                        left_col_pp  = m.get("left_col")    # 宽表：左侧
                        right_col_pp = m.get("right_col")   # 宽表：右侧

                        plot_df = df.copy()
                        left_label_pp = right_label_pp = None

                        # ── 长表：自动 pivot 转宽表 ────────────────────────────────
                        if group_col_pp and value_col_pp and cat_col:
                            unique_groups = plot_df[group_col_pp].dropna().unique()
                            if len(unique_groups) >= 2:
                                male_kws = {'男', '男性', 'male', 'm', 'man', 'men', '男生', 'boy', 'boys'}
                                left_group, right_group = None, None
                                for g in unique_groups[:2]:
                                    if str(g).strip().lower() in male_kws:
                                        left_group = g
                                    else:
                                        right_group = g
                                if left_group is None:
                                    left_group, right_group = unique_groups[0], unique_groups[1]
                                elif right_group is None:
                                    right_group = next(g for g in unique_groups[:2] if g != left_group)

                                pivot = (
                                    plot_df.groupby([cat_col, group_col_pp])[value_col_pp]
                                    .sum().unstack(fill_value=0).reset_index()
                                )
                                pivot.columns = [str(c) for c in pivot.columns]
                                plot_df       = pivot
                                left_col_pp   = str(left_group)
                                right_col_pp  = str(right_group)
                                left_label_pp  = str(left_group)
                                right_label_pp = str(right_group)

                        if cat_col and left_col_pp and right_col_pp and left_col_pp != right_col_pp:
                            if left_col_pp not in plot_df.columns or right_col_pp not in plot_df.columns:
                                raise ValueError(f"列不存在: left='{left_col_pp}', right='{right_col_pp}'")

                            left_label_pp  = left_label_pp  or left_col_pp
                            right_label_pp = right_label_pp or right_col_pp

                            grouped = plot_df.groupby(cat_col)[[left_col_pp, right_col_pp]].sum().reset_index()
                            try:
                                grouped = grouped.sort_values(cat_col).reset_index(drop=True)
                            except TypeError:
                                pass

                            total_pop = grouped[left_col_pp].sum() + grouped[right_col_pp].sum()
                            if total_pop == 0:
                                total_pop = 1
                            left_pct  = grouped[left_col_pp]  / total_pop * 100
                            right_pct = grouped[right_col_pp] / total_pop * 100
                            max_pct   = max(left_pct.max(), right_pct.max())
                            x_range   = max_pct * 1.2

                            fig, ax = plt.subplots(figsize=(10, max(6, len(grouped) * 0.5 + 2)))
                            y_pos = range(len(grouped))

                            ax.barh(y_pos, -left_pct,  color='#4C72B0', alpha=0.85,
                                    label=left_label_pp, height=0.7)
                            ax.barh(y_pos,  right_pct, color='#DD8452', alpha=0.85,
                                    label=right_label_pp, height=0.7)
                            ax.axvline(0, color='#333333', linewidth=1.5)
                            ax.set_xlim(-x_range, x_range)
                            ax.xaxis.set_major_formatter(
                                plt.FuncFormatter(lambda x, _: f'{abs(x):.1f}%')
                            )
                            ax.set_yticks(list(y_pos))
                            ax.set_yticklabels(grouped[cat_col], fontsize=10)
                            y_max = len(grouped) - 0.5
                            ax.text(-x_range * 0.95, y_max, left_label_pp,
                                    ha='left', va='top', fontsize=11,
                                    color='#4C72B0', fontweight='bold')
                            ax.text( x_range * 0.95, y_max, right_label_pp,
                                    ha='right', va='top', fontsize=11,
                                    color='#DD8452', fontweight='bold')
                            ax.set_title(f'{left_label_pp} / {right_label_pp} 人口金字塔', fontsize=14, pad=15)
                            ax.set_xlabel('占总人口百分比 (%)', fontsize=11)
                            ax.set_ylabel(cat_col, fontsize=11)
                            ax.legend(loc='lower center', bbox_to_anchor=(0.5, -0.12),
                                      ncol=2, framealpha=0.8)
                            ax.grid(axis='x', alpha=0.3, linestyle='--')
                            ax.set_facecolor('#f8f8f8')
                            plt.tight_layout()
                            chart_path = os.path.join(self.charts_path, f'chart_{timestamp}_population_pyramid.png')
                            plt.savefig(chart_path, dpi=120, bbox_inches='tight')
                            plt.close()
                            chart_files.append(f'chart_{timestamp}_population_pyramid.png')
                            logger.info(f"生成人口金字塔图: {chart_path}")
                    except Exception as e:
                        logger.warning(f"生成人口金字塔图失败: {str(e)}")

            # 14. 百分比堆叠柱状图
            if "percent_stacked_bar" in chart_types:
                m = column_mappings.get("percent_stacked_bar", {})
                if not _skip("percent_stacked_bar", m):
                    try:
                        x_col     = m["x_col"]
                        y_col     = m["y_col"]
                        color_col = m["color_col"]
                        pivot   = df.pivot_table(index=x_col, columns=color_col, values=y_col, aggfunc='sum', fill_value=0)
                        percent = pivot.div(pivot.sum(axis=1), axis=0) * 100
                        fig, ax = plt.subplots(figsize=(12, 6))
                        percent.plot(kind='bar', stacked=True, ax=ax, colormap='Set2')
                        ax.set_ylabel('百分比 (%)')
                        ax.set_ylim(0, 100)
                        ax.yaxis.set_major_formatter(plt.FuncFormatter(lambda y, _: f'{y:.0f}%'))
                        ax.set_title(f'{x_col} vs {color_col} 百分比堆叠柱状图')
                        ax.set_xlabel(x_col)
                        ax.legend(title=color_col)
                        ax.tick_params(axis='x', rotation=45)
                        plt.tight_layout()
                        chart_path = os.path.join(self.charts_path, f'chart_{timestamp}_percent_stacked_bar.png')
                        plt.savefig(chart_path, dpi=100, bbox_inches='tight')
                        plt.close()
                        chart_files.append(f'chart_{timestamp}_percent_stacked_bar.png')
                        logger.info(f"生成百分比堆叠柱状图: {chart_path}")
                    except Exception as e:
                        logger.warning(f"生成百分比堆叠柱状图失败: {str(e)}")

            # 15. 相关性矩阵热力图（支持 pearson/spearman/kendall）
            if "correlation_heatmap" in chart_types:
                m = column_mappings.get("correlation_heatmap", {})
                if not _skip("correlation_heatmap", m):
                    try:
                        corr_cols = m["numeric_cols"]
                        method    = m.get("method", "pearson")
                        if method not in ("pearson", "spearman", "kendall"):
                            method = "pearson"
                        if len(corr_cols) >= 2:
                            n = len(corr_cols)
                            corr_matrix = df[corr_cols].corr(method=method)
                            fig, ax = plt.subplots(figsize=(max(8, n), max(6, n - 2)))
                            sns.heatmap(corr_matrix, annot=True, fmt='.2f', cmap='coolwarm',
                                        center=0, square=True, ax=ax,
                                        cbar_kws={'label': f'{method} 相关系数'})
                            ax.set_title(f'相关性矩阵 ({method})')
                            plt.tight_layout()
                            chart_path = os.path.join(self.charts_path, f'chart_{timestamp}_correlation_heatmap.png')
                            plt.savefig(chart_path, dpi=100, bbox_inches='tight')
                            plt.close()
                            chart_files.append(f'chart_{timestamp}_correlation_heatmap.png')
                            logger.info(f"生成相关性矩阵热力图: {chart_path}")
                    except Exception as e:
                        logger.warning(f"生成相关性矩阵热力图失败: {str(e)}")

            # 16. 漏斗图
            if "funnel" in chart_types:
                m = column_mappings.get("funnel", {})
                if not _skip("funnel", m):
                    try:
                        stage_col = m["stage_col"]
                        val_col   = m["value_col"]
                        funnel_df = df.groupby(stage_col)[val_col].sum().reset_index()
                        funnel_df = funnel_df.sort_values(val_col, ascending=False).reset_index(drop=True)
                        max_val   = funnel_df[val_col].max()
                        n_stages  = len(funnel_df)
                        fig, ax   = plt.subplots(figsize=(12, max(5, n_stages * 0.8)))
                        cmap_f    = plt.cm.Blues_r
                        for i, row in funnel_df.iterrows():
                            pct   = row[val_col] / max_val
                            left  = (1 - pct) / 2 * 100
                            w     = pct * 100
                            color = cmap_f(0.3 + 0.5 * i / max(n_stages - 1, 1))
                            ax.barh(n_stages - 1 - i, w, left=left, height=0.6,
                                    color=color, edgecolor='white', linewidth=1.5)
                            ax.text(50, n_stages - 1 - i,
                                    f"{row[stage_col]}  {row[val_col]:,.0f}",
                                    ha='center', va='center', fontsize=10,
                                    fontweight='bold', color='white')
                        ax.set_xlim(0, 100)
                        ax.set_yticks([])
                        ax.set_xlabel('相对比例 (%)')
                        ax.set_title(f'{stage_col} 漏斗图')
                        ax.grid(axis='x', alpha=0.3)
                        plt.tight_layout()
                        chart_path = os.path.join(self.charts_path, f'chart_{timestamp}_funnel.png')
                        plt.savefig(chart_path, dpi=100, bbox_inches='tight')
                        plt.close()
                        chart_files.append(f'chart_{timestamp}_funnel.png')
                        logger.info(f"生成漏斗图: {chart_path}")
                    except Exception as e:
                        logger.warning(f"生成漏斗图失败: {str(e)}")

            # 17. 瀑布图
            if "waterfall" in chart_types:
                m = column_mappings.get("waterfall", {})
                if not _skip("waterfall", m):
                    try:
                        cat_col = m["category_col"]
                        val_col = m["value_col"]
                        wf_df   = df.groupby(cat_col)[val_col].sum().reset_index()
                        running = 0.0
                        bottoms: List[float] = []
                        heights: List[float] = []
                        colors_wf: List[str] = []
                        for val in wf_df[val_col]:
                            if val >= 0:
                                bottoms.append(running)
                                colors_wf.append('#2ecc71')
                            else:
                                bottoms.append(running + val)
                                colors_wf.append('#e74c3c')
                            heights.append(abs(val))
                            running += val
                        x = range(len(wf_df))
                        fig, ax = plt.subplots(figsize=(max(10, len(wf_df)), 6))
                        ax.bar(x, heights, bottom=bottoms, color=colors_wf,
                               edgecolor='white', linewidth=1.5, width=0.6)
                        for i in range(len(wf_df) - 1):
                            y_top = bottoms[i] + heights[i]
                            ax.plot([i + 0.3, i + 0.7], [y_top, y_top],
                                    color='#555555', linewidth=1, linestyle='--')
                        ax.set_xticks(list(x))
                        ax.set_xticklabels(wf_df[cat_col], rotation=45, ha='right')
                        ax.set_ylabel(val_col)
                        ax.set_title(f'{val_col} 瀑布图')
                        ax.axhline(0, color='black', linewidth=0.8)
                        ax.grid(axis='y', alpha=0.3)
                        plt.tight_layout()
                        chart_path = os.path.join(self.charts_path, f'chart_{timestamp}_waterfall.png')
                        plt.savefig(chart_path, dpi=100, bbox_inches='tight')
                        plt.close()
                        chart_files.append(f'chart_{timestamp}_waterfall.png')
                        logger.info(f"生成瀑布图: {chart_path}")
                    except Exception as e:
                        logger.warning(f"生成瀑布图失败: {str(e)}")

            # 18. 子弹图
            if "bullet" in chart_types:
                m = column_mappings.get("bullet", {})
                if not _skip("bullet", m):
                    try:
                        cat_col    = m["category_col"]
                        actual_col = m["actual_col"]
                        target_col = m["target_col"]
                        bullet_df  = df.groupby(cat_col)[[actual_col, target_col]].mean().reset_index()
                        n          = len(bullet_df)
                        max_val    = max(bullet_df[actual_col].max(), bullet_df[target_col].max()) * 1.2
                        y_pos      = list(range(n))
                        fig, ax    = plt.subplots(figsize=(12, max(4, n * 0.8)))
                        ax.barh(y_pos, [max_val] * n, color='#e8e8e8', height=0.6, zorder=1)
                        ax.barh(y_pos, bullet_df[actual_col].tolist(), color='#4C72B0',
                                height=0.35, zorder=2)
                        for i, row in bullet_df.iterrows():
                            ax.vlines(row[target_col], i - 0.35, i + 0.35,
                                      colors='#e74c3c', linewidth=3, zorder=3)
                        ax.set_yticks(y_pos)
                        ax.set_yticklabels(bullet_df[cat_col].tolist())
                        ax.set_xlim(0, max_val)
                        ax.set_xlabel(actual_col)
                        ax.set_title(f'{actual_col} vs 目标值 ({target_col}) 子弹图')
                        ax.grid(axis='x', alpha=0.3, zorder=0)
                        from matplotlib.lines import Line2D
                        legend_elements = [
                            plt.Rectangle((0, 0), 1, 1, color='#4C72B0', label=actual_col),
                            Line2D([0], [0], color='#e74c3c', linewidth=3, label=target_col),
                        ]
                        ax.legend(handles=legend_elements, loc='lower right')
                        plt.tight_layout()
                        chart_path = os.path.join(self.charts_path, f'chart_{timestamp}_bullet.png')
                        plt.savefig(chart_path, dpi=100, bbox_inches='tight')
                        plt.close()
                        chart_files.append(f'chart_{timestamp}_bullet.png')
                        logger.info(f"生成子弹图: {chart_path}")
                    except Exception as e:
                        logger.warning(f"生成子弹图失败: {str(e)}")

            # 19. 仪表盘图（半圆甜甜圈）
            if "gauge" in chart_types:
                m = column_mappings.get("gauge", {})
                if not _skip("gauge", m):
                    try:
                        val_col = m["value_col"]
                        tgt_col = m.get("target_col")
                        cat_col = m.get("category_col")

                        def _draw_gauge(gax, value, target, title, vmin, vmax):
                            pct = max(0.0, min(1.0, (value - vmin) / max(vmax - vmin, 1e-9)))
                            sizes  = [pct, 1.0 - pct, 1.0]
                            colors_g = ['#4C72B0', '#e0e0e0', '#FFFFFF']
                            wedges, _ = gax.pie(sizes, colors=colors_g, startangle=180,
                                                counterclock=False,
                                                wedgeprops=dict(width=0.35, edgecolor='white'))
                            wedges[2].set_visible(False)
                            gax.text(0, -0.05, f"{value:.1f}", ha='center', va='center',
                                     fontsize=18, fontweight='bold', color='#333333')
                            if target is not None:
                                gax.text(0, -0.28, f"目标: {target:.1f}",
                                         ha='center', va='center', fontsize=9, color='#e74c3c')
                            gax.text(0, 0.55, title, ha='center', va='center', fontsize=10)
                            gax.set_xlim(-1.2, 1.2)
                            gax.set_ylim(-0.6, 1.1)

                        vmin_g = df[val_col].min()
                        vmax_g = df[val_col].max() * 1.1
                        if cat_col and cat_col in df.columns:
                            cats  = df[cat_col].dropna().unique()[:6]
                            ncols = min(3, len(cats))
                            nrows = (len(cats) + ncols - 1) // ncols
                            fig, axes = plt.subplots(nrows, ncols,
                                                     figsize=(5 * ncols, 4 * nrows))
                            axes_flat = np.array(axes).flatten() if len(cats) > 1 else [axes]
                            for i, cat in enumerate(cats):
                                sub = df[df[cat_col] == cat]
                                val = sub[val_col].mean()
                                tgt = sub[tgt_col].mean() if tgt_col and tgt_col in df.columns else None
                                _draw_gauge(axes_flat[i], val, tgt, str(cat), vmin_g, vmax_g)
                            for j in range(len(cats), len(axes_flat)):
                                axes_flat[j].set_visible(False)
                        else:
                            val = df[val_col].mean()
                            tgt = df[tgt_col].mean() if tgt_col and tgt_col in df.columns else None
                            fig, ax = plt.subplots(figsize=(6, 5))
                            _draw_gauge(ax, val, tgt, val_col, vmin_g, vmax_g)
                        plt.suptitle(f'{val_col} 仪表盘', y=1.02)
                        plt.tight_layout()
                        chart_path = os.path.join(self.charts_path, f'chart_{timestamp}_gauge.png')
                        plt.savefig(chart_path, dpi=100, bbox_inches='tight')
                        plt.close()
                        chart_files.append(f'chart_{timestamp}_gauge.png')
                        logger.info(f"生成仪表盘图: {chart_path}")
                    except Exception as e:
                        logger.warning(f"生成仪表盘图失败: {str(e)}")

            # 20. 旭日图（两级嵌套环形图）
            if "sunburst" in chart_types:
                m = column_mappings.get("sunburst", {})
                if not _skip("sunburst", m):
                    try:
                        path_cols = m["path_cols"]
                        val_col   = m["value_col"]
                        if len(path_cols) >= 2:
                            outer_col, inner_col = path_cols[0], path_cols[1]
                            inner_data   = df.groupby(outer_col)[val_col].sum()
                            outer_data   = df.groupby([outer_col, inner_col])[val_col].sum()
                            n_inner      = len(inner_data)
                            inner_colors = plt.cm.tab10(np.linspace(0, 1, n_inner))
                            outer_colors = []
                            for i, (cat, _) in enumerate(inner_data.items()):
                                sub = outer_data.get(cat, pd.Series(dtype=float))
                                n_sub = len(sub) if hasattr(sub, '__len__') else 1
                                for j in range(n_sub):
                                    c = list(inner_colors[i])
                                    c[3] = 0.5 + 0.4 * j / max(n_sub - 1, 1)
                                    outer_colors.append(c)
                            fig, ax = plt.subplots(figsize=(10, 10))
                            ax.pie(inner_data.values, labels=inner_data.index,
                                   colors=inner_colors, radius=0.6,
                                   wedgeprops=dict(width=0.35, edgecolor='white'),
                                   textprops={'fontsize': 11})
                            outer_vals   = [v for v in outer_data.values]
                            outer_labels = [str(k[1]) for k in outer_data.index]
                            ax.pie(outer_vals, labels=outer_labels,
                                   colors=outer_colors, radius=1.0,
                                   wedgeprops=dict(width=0.35, edgecolor='white'),
                                   textprops={'fontsize': 8}, labeldistance=1.05)
                            ax.set_title(f'{outer_col} / {inner_col} 旭日图', pad=20)
                            plt.tight_layout()
                            chart_path = os.path.join(self.charts_path, f'chart_{timestamp}_sunburst.png')
                            plt.savefig(chart_path, dpi=100, bbox_inches='tight')
                            plt.close()
                            chart_files.append(f'chart_{timestamp}_sunburst.png')
                            logger.info(f"生成旭日图: {chart_path}")
                    except Exception as e:
                        logger.warning(f"生成旭日图失败: {str(e)}")

            # 21. 桑基图（双列节点 + 流量多边形）
            if "sankey" in chart_types:
                m = column_mappings.get("sankey", {})
                if not _skip("sankey", m):
                    try:
                        src_col = m["source_col"]
                        tgt_col = m["target_col"]
                        val_col = m["value_col"]
                        flows   = df.groupby([src_col, tgt_col])[val_col].sum().reset_index()
                        flows   = flows.nlargest(30, val_col)
                        sources = flows.groupby(src_col)[val_col].sum().sort_values(ascending=False)
                        targets = flows.groupby(tgt_col)[val_col].sum().sort_values(ascending=False)
                        total   = max(sources.sum(), 1e-9)

                        def _node_pos(series):
                            pos, offset = {}, 0.0
                            for name, val in series.items():
                                h = val / total
                                pos[name] = (offset, h)
                                offset += h + 0.015
                            return pos

                        src_pos = _node_pos(sources)
                        tgt_pos = _node_pos(targets)
                        cmap_s  = plt.cm.tab20
                        src_keys = list(src_pos.keys())

                        fig, ax = plt.subplots(figsize=(14, max(8, max(len(sources), len(targets)))))
                        for i, (src, (y, h)) in enumerate(src_pos.items()):
                            color = cmap_s(i / max(len(src_pos), 1))
                            ax.barh(y + h / 2, 0.07, height=h, left=0.0,
                                    color=color, align='center', zorder=3)
                            ax.text(-0.01, y + h / 2, str(src), ha='right', va='center', fontsize=9)
                        for tgt, (y, h) in tgt_pos.items():
                            ax.barh(y + h / 2, 0.07, height=h, left=0.93,
                                    color='#aaaaaa', align='center', zorder=3)
                            ax.text(1.01, y + h / 2, str(tgt), ha='left', va='center', fontsize=9)

                        from matplotlib.patches import Polygon as MplPolygon
                        src_off = {k: v[0] for k, v in src_pos.items()}
                        tgt_off = {k: v[0] for k, v in tgt_pos.items()}
                        for _, row in flows.sort_values(val_col, ascending=False).iterrows():
                            src, tgt, val = row[src_col], row[tgt_col], row[val_col]
                            if src not in src_pos or tgt not in tgt_pos:
                                continue
                            h    = val / total
                            y0s  = src_off[src]
                            y1s  = tgt_off[tgt]
                            y0e, y1e = y0s + h, y1s + h
                            src_off[src] += h
                            tgt_off[tgt] += h
                            idx   = src_keys.index(src)
                            c     = list(cmap_s(idx / max(len(src_keys), 1)))
                            c[3]  = 0.4
                            poly  = MplPolygon(
                                [(0.07, y0e), (0.07, y0s), (0.93, y1s), (0.93, y1e)],
                                closed=True, facecolor=c, edgecolor='none', zorder=1
                            )
                            ax.add_patch(poly)

                        last_src = list(src_pos.values())[-1]
                        last_tgt = list(tgt_pos.values())[-1]
                        ymax = max(last_src[0] + last_src[1], last_tgt[0] + last_tgt[1]) + 0.05
                        ax.set_xlim(-0.2, 1.2)
                        ax.set_ylim(-0.05, ymax)
                        ax.axis('off')
                        ax.set_title(f'{src_col} → {tgt_col} 桑基图', pad=15)
                        plt.tight_layout()
                        chart_path = os.path.join(self.charts_path, f'chart_{timestamp}_sankey.png')
                        plt.savefig(chart_path, dpi=100, bbox_inches='tight')
                        plt.close()
                        chart_files.append(f'chart_{timestamp}_sankey.png')
                        logger.info(f"生成桑基图: {chart_path}")
                    except Exception as e:
                        logger.warning(f"生成桑基图失败: {str(e)}")

            # 22. 地理分布图（以省份条形图代替，matplotlib 无内置中国地图）
            if "choropleth" in chart_types:
                m = column_mappings.get("choropleth", {})
                if not _skip("choropleth", m):
                    try:
                        province_col = m["province_col"]
                        val_col      = m["value_col"]
                        geo_df = df.groupby(province_col)[val_col].sum().sort_values(ascending=True)
                        n      = len(geo_df)
                        fig, ax = plt.subplots(figsize=(12, max(6, n * 0.4)))
                        colors_c = plt.cm.YlOrRd(np.linspace(0.3, 0.9, n))
                        ax.barh(range(n), geo_df.values, color=colors_c,
                                edgecolor='white', linewidth=0.5)
                        ax.set_yticks(range(n))
                        ax.set_yticklabels(geo_df.index)
                        ax.set_xlabel(val_col)
                        ax.set_title(f'{province_col} - {val_col} 地区分布')
                        ax.grid(axis='x', alpha=0.3)
                        plt.tight_layout()
                        chart_path = os.path.join(self.charts_path, f'chart_{timestamp}_choropleth.png')
                        plt.savefig(chart_path, dpi=100, bbox_inches='tight')
                        plt.close()
                        chart_files.append(f'chart_{timestamp}_choropleth.png')
                        logger.info(f"生成地区分布图: {chart_path}")
                    except Exception as e:
                        logger.warning(f"生成地区分布图失败: {str(e)}")

            # 23. 蜡烛图 (K线图)
            if "candlestick" in chart_types:
                m = column_mappings.get("candlestick", {})
                if not _skip("candlestick", m):
                    try:
                        import mplfinance as mpf
                        date_col  = m["date_col"]
                        open_col  = m["open_col"]
                        high_col  = m["high_col"]
                        low_col   = m["low_col"]
                        close_col = m["close_col"]
                        ohlc = df[[date_col, open_col, high_col, low_col, close_col]].copy()
                        ohlc[date_col] = pd.to_datetime(ohlc[date_col])
                        ohlc = ohlc.set_index(date_col)
                        ohlc.columns = ["Open", "High", "Low", "Close"]
                        chart_path = os.path.join(self.charts_path, f'chart_{timestamp}_candlestick.png')
                        mpf.plot(ohlc, type='candle', style='charles',
                                 savefig=chart_path, figsize=(14, 6))
                        chart_files.append(f'chart_{timestamp}_candlestick.png')
                        logger.info(f"生成蜡烛图: {chart_path}")
                    except ImportError:
                        # mplfinance 未安装时降级为折线图
                        try:
                            date_col  = m["date_col"]
                            close_col = m["close_col"]
                            sub = df[[date_col, close_col]].dropna()
                            fig, ax = plt.subplots(figsize=(14, 6))
                            ax.plot(range(len(sub)), sub[close_col], color='#2563EB', linewidth=1.5)
                            ax.set_xticks(range(0, len(sub), max(1, len(sub)//10)))
                            ax.set_xticklabels(sub[date_col].iloc[::max(1, len(sub)//10)], rotation=30)
                            ax.set_title(f'{close_col} 价格走势（降级折线图，请安装 mplfinance）')
                            plt.tight_layout()
                            chart_path = os.path.join(self.charts_path, f'chart_{timestamp}_candlestick.png')
                            plt.savefig(chart_path, dpi=100, bbox_inches='tight')
                            plt.close()
                            chart_files.append(f'chart_{timestamp}_candlestick.png')
                        except Exception as e2:
                            logger.warning(f"生成蜡烛图(降级)失败: {str(e2)}")
                    except Exception as e:
                        logger.warning(f"生成蜡烛图失败: {str(e)}")

            # 24. 阶梯图
            if "step" in chart_types:
                m = column_mappings.get("step", {})
                if not _skip("step", m):
                    try:
                        y_cols_s = m["y_cols"]
                        x_col_s  = m.get("x_col")
                        x_vals   = df[x_col_s] if x_col_s and x_col_s in df.columns else df.index
                        fig, ax  = plt.subplots(figsize=(12, 6))
                        colors_s = plt.cm.tab10.colors
                        for i, col in enumerate(y_cols_s[:4]):
                            if col in df.columns:
                                ax.step(x_vals, df[col], where='post',
                                        color=colors_s[i], label=col, linewidth=2)
                        ax.legend()
                        ax.set_title('阶梯图')
                        ax.grid(alpha=0.3)
                        plt.tight_layout()
                        chart_path = os.path.join(self.charts_path, f'chart_{timestamp}_step.png')
                        plt.savefig(chart_path, dpi=100, bbox_inches='tight')
                        plt.close()
                        chart_files.append(f'chart_{timestamp}_step.png')
                        logger.info(f"生成阶梯图: {chart_path}")
                    except Exception as e:
                        logger.warning(f"生成阶梯图失败: {str(e)}")

            # 25. 矩形树图
            if "treemap" in chart_types:
                m = column_mappings.get("treemap", {})
                if not _skip("treemap", m):
                    try:
                        import squarify
                        path_cols_t = m["path_cols"]
                        val_col_t   = m["value_col"]
                        # 聚合到第一级分类
                        grp_col = path_cols_t[0]
                        agg = df.groupby(grp_col)[val_col_t].sum().sort_values(ascending=False)
                        total = agg.sum()
                        sizes = agg.values
                        labels = [f"{k}\n{v:,.0f}\n({v/total*100:.1f}%)"
                                  for k, v in zip(agg.index, sizes)]
                        colors_t = plt.cm.Set3(np.linspace(0, 1, len(sizes)))
                        fig, ax = plt.subplots(figsize=(14, 8))
                        squarify.plot(sizes=sizes, label=labels, color=colors_t,
                                      alpha=0.85, ax=ax, text_kwargs={'fontsize': 9})
                        ax.axis('off')
                        ax.set_title(f'{grp_col} - {val_col_t} 矩形树图', pad=15)
                        plt.tight_layout()
                        chart_path = os.path.join(self.charts_path, f'chart_{timestamp}_treemap.png')
                        plt.savefig(chart_path, dpi=100, bbox_inches='tight')
                        plt.close()
                        chart_files.append(f'chart_{timestamp}_treemap.png')
                        logger.info(f"生成矩形树图: {chart_path}")
                    except ImportError:
                        logger.warning("生成矩形树图失败: squarify 未安装，请 pip install squarify")
                    except Exception as e:
                        logger.warning(f"生成矩形树图失败: {str(e)}")

            # 26. 华夫饼图
            if "waffle" in chart_types:
                m = column_mappings.get("waffle", {})
                if not _skip("waffle", m):
                    try:
                        cat_col_w = m["category_col"]
                        val_col_w = m["value_col"]
                        agg_f_w   = m.get("agg_func", "sum")
                        agg = df.groupby(cat_col_w)[val_col_w].agg(agg_f_w)
                        pcts = (agg / agg.sum() * 100).round(0).astype(int)
                        diff = 100 - pcts.sum()
                        if diff != 0:
                            pcts.iloc[pcts.values.argmax()] += diff
                        grid = []
                        cats_w = list(pcts.index)
                        for cat, cnt in pcts.items():
                            grid.extend([cat] * int(cnt))
                        grid = (grid + [''] * 100)[:100]
                        cmap_w = plt.cm.Set2(np.linspace(0, 1, len(cats_w)))
                        cat_color = dict(zip(cats_w, cmap_w))
                        fig, ax = plt.subplots(figsize=(10, 5))
                        for k, val in enumerate(grid):
                            r, c = divmod(k, 10)
                            color = cat_color.get(val, (0.95, 0.95, 0.95, 1))
                            ax.add_patch(plt.Rectangle((c, 9 - r), 0.9, 0.9,
                                                        facecolor=color, edgecolor='white', lw=1.5))
                        ax.set_xlim(0, 10)
                        ax.set_ylim(0, 10)
                        ax.set_aspect('equal')
                        ax.axis('off')
                        handles = [plt.Rectangle((0, 0), 1, 1, facecolor=cat_color[c])
                                   for c in cats_w]
                        ax.legend(handles, [f"{c} ({pcts[c]}%)" for c in cats_w],
                                  loc='upper right', bbox_to_anchor=(1.25, 1))
                        ax.set_title(f'{cat_col_w} 华夫饼图', pad=15)
                        plt.tight_layout()
                        chart_path = os.path.join(self.charts_path, f'chart_{timestamp}_waffle.png')
                        plt.savefig(chart_path, dpi=100, bbox_inches='tight')
                        plt.close()
                        chart_files.append(f'chart_{timestamp}_waffle.png')
                        logger.info(f"生成华夫饼图: {chart_path}")
                    except Exception as e:
                        logger.warning(f"生成华夫饼图失败: {str(e)}")

            # 27. 气泡图
            if "bubble" in chart_types:
                m = column_mappings.get("bubble", {})
                if not _skip("bubble", m):
                    try:
                        x_col_b    = m["x_col"]
                        y_col_b    = m["y_col"]
                        size_col_b = m["size_col"]
                        color_col_b = m.get("color_col")
                        sub_b = df[[x_col_b, y_col_b, size_col_b]
                                   + ([color_col_b] if color_col_b and color_col_b in df.columns else [])
                                  ].dropna()
                        sizes_b = (sub_b[size_col_b] - sub_b[size_col_b].min())
                        sizes_b = (sizes_b / sizes_b.max() * 800 + 20) if sizes_b.max() > 0 else [200] * len(sub_b)
                        fig, ax = plt.subplots(figsize=(10, 8))
                        if color_col_b and color_col_b in sub_b.columns:
                            groups_b = sub_b[color_col_b].unique()
                            cmap_b   = plt.cm.tab10.colors
                            for i, grp in enumerate(groups_b[:10]):
                                mask = sub_b[color_col_b] == grp
                                ax.scatter(sub_b.loc[mask, x_col_b],
                                           sub_b.loc[mask, y_col_b],
                                           s=sizes_b[mask], alpha=0.65,
                                           color=cmap_b[i % 10], label=str(grp), edgecolors='white', lw=0.5)
                            ax.legend()
                        else:
                            sc = ax.scatter(sub_b[x_col_b], sub_b[y_col_b],
                                            s=sizes_b, alpha=0.65,
                                            c=sub_b[size_col_b], cmap='Blues',
                                            edgecolors='white', lw=0.5)
                            plt.colorbar(sc, ax=ax, label=size_col_b)
                        ax.set_xlabel(x_col_b)
                        ax.set_ylabel(y_col_b)
                        ax.set_title(f'{x_col_b} vs {y_col_b} 气泡图（大小={size_col_b}）')
                        ax.grid(alpha=0.3)
                        plt.tight_layout()
                        chart_path = os.path.join(self.charts_path, f'chart_{timestamp}_bubble.png')
                        plt.savefig(chart_path, dpi=100, bbox_inches='tight')
                        plt.close()
                        chart_files.append(f'chart_{timestamp}_bubble.png')
                        logger.info(f"生成气泡图: {chart_path}")
                    except Exception as e:
                        logger.warning(f"生成气泡图失败: {str(e)}")

            # 28. 蜂巢图（六边形分箱）
            if "hexbin" in chart_types:
                m = column_mappings.get("hexbin", {})
                if not _skip("hexbin", m):
                    try:
                        x_col_h  = m["x_col"]
                        y_col_h  = m["y_col"]
                        gridsize_h = int(m.get("gridsize") or 20)
                        sub_h = df[[x_col_h, y_col_h]].dropna()
                        fig, ax = plt.subplots(figsize=(10, 8))
                        hb = ax.hexbin(sub_h[x_col_h], sub_h[y_col_h],
                                       gridsize=gridsize_h, cmap='Blues', mincnt=1)
                        plt.colorbar(hb, ax=ax, label='频次')
                        ax.set_xlabel(x_col_h)
                        ax.set_ylabel(y_col_h)
                        ax.set_title(f'{x_col_h} vs {y_col_h} 蜂巢密度图')
                        plt.tight_layout()
                        chart_path = os.path.join(self.charts_path, f'chart_{timestamp}_hexbin.png')
                        plt.savefig(chart_path, dpi=100, bbox_inches='tight')
                        plt.close()
                        chart_files.append(f'chart_{timestamp}_hexbin.png')
                        logger.info(f"生成蜂巢图: {chart_path}")
                    except Exception as e:
                        logger.warning(f"生成蜂巢图失败: {str(e)}")

            # 29. 极坐标柱状图
            if "polar_bar" in chart_types:
                m = column_mappings.get("polar_bar", {})
                if not _skip("polar_bar", m):
                    try:
                        cat_col_p = m["category_col"]
                        val_col_p = m["value_col"]
                        agg_f_p   = m.get("agg_func", "sum")
                        agg_p = df.groupby(cat_col_p)[val_col_p].agg(agg_f_p).sort_values(ascending=False)
                        n_p   = len(agg_p)
                        theta = np.linspace(0, 2 * np.pi, n_p, endpoint=False)
                        width = 2 * np.pi / n_p * 0.8
                        fig, ax = plt.subplots(figsize=(8, 8), subplot_kw=dict(projection='polar'))
                        colors_p = plt.cm.viridis(np.linspace(0.2, 0.9, n_p))
                        bars_p   = ax.bar(theta, agg_p.values, width=width,
                                          color=colors_p, alpha=0.85, edgecolor='white')
                        ax.set_xticks(theta)
                        ax.set_xticklabels(agg_p.index, fontsize=9)
                        ax.set_title(f'{cat_col_p} 极坐标图', pad=20)
                        plt.tight_layout()
                        chart_path = os.path.join(self.charts_path, f'chart_{timestamp}_polar_bar.png')
                        plt.savefig(chart_path, dpi=100, bbox_inches='tight')
                        plt.close()
                        chart_files.append(f'chart_{timestamp}_polar_bar.png')
                        logger.info(f"生成极坐标柱状图: {chart_path}")
                    except Exception as e:
                        logger.warning(f"生成极坐标柱状图失败: {str(e)}")

            # 30. 镜像条形图
            if "mirror_bar" in chart_types:
                m = column_mappings.get("mirror_bar", {})
                if not _skip("mirror_bar", m):
                    try:
                        cat_col_mb  = m["category_col"]
                        left_col_mb = m["left_col"]
                        right_col_mb = m["right_col"]
                        left_label_mb  = m.get("left_label")  or left_col_mb
                        right_label_mb = m.get("right_label") or right_col_mb
                        agg_mb = df.groupby(cat_col_mb)[[left_col_mb, right_col_mb]].sum()
                        cats_mb = agg_mb.index.tolist()
                        y_pos = range(len(cats_mb))
                        fig, ax = plt.subplots(figsize=(12, max(5, len(cats_mb) * 0.4)))
                        ax.barh(y_pos, -agg_mb[left_col_mb], color='#2563EB',
                                alpha=0.85, label=left_label_mb)
                        ax.barh(y_pos,  agg_mb[right_col_mb], color='#16A34A',
                                alpha=0.85, label=right_label_mb)
                        ax.set_yticks(y_pos)
                        ax.set_yticklabels(cats_mb)
                        ax.axvline(0, color='black', linewidth=0.8)
                        max_val_mb = max(agg_mb[left_col_mb].max(), agg_mb[right_col_mb].max())
                        ax.set_xlim(-max_val_mb * 1.15, max_val_mb * 1.15)
                        # 将负值 X 轴标签转为正数
                        ticks_mb = ax.get_xticks()
                        ax.set_xticklabels([f'{abs(t):,.0f}' for t in ticks_mb])
                        ax.legend()
                        ax.set_title(f'{left_label_mb} vs {right_label_mb} 镜像图')
                        ax.grid(axis='x', alpha=0.3)
                        plt.tight_layout()
                        chart_path = os.path.join(self.charts_path, f'chart_{timestamp}_mirror_bar.png')
                        plt.savefig(chart_path, dpi=100, bbox_inches='tight')
                        plt.close()
                        chart_files.append(f'chart_{timestamp}_mirror_bar.png')
                        logger.info(f"生成镜像条形图: {chart_path}")
                    except Exception as e:
                        logger.warning(f"生成镜像条形图失败: {str(e)}")

            # 31. KPI 指标卡
            if "kpi_card" in chart_types:
                m = column_mappings.get("kpi_card", {})
                if not _skip("kpi_card", m):
                    try:
                        val_col_k    = m["value_col"]
                        target_col_k = m.get("target_col")
                        cat_col_k    = m.get("category_col")
                        lbl_k        = m.get("label") or val_col_k
                        if cat_col_k and cat_col_k in df.columns:
                            groups_k   = df.groupby(cat_col_k)[val_col_k].sum()
                            targets_k  = (df.groupby(cat_col_k)[target_col_k].sum()
                                          if target_col_k and target_col_k in df.columns else None)
                            n_k = min(len(groups_k), 8)
                            cols_k = min(n_k, 4)
                            rows_k = (n_k + 3) // 4
                            fig, axes_k = plt.subplots(rows_k, cols_k,
                                                        figsize=(cols_k * 3.5, rows_k * 2.5))
                            axes_k = np.array(axes_k).flatten()
                            for i, (cat, val) in enumerate(groups_k.items()):
                                if i >= n_k:
                                    break
                                ax_k = axes_k[i]
                                ax_k.axis('off')
                                ax_k.text(0.5, 0.6, f'{val:,.1f}',
                                          ha='center', va='center', fontsize=22,
                                          color='#2563EB', fontweight='bold',
                                          transform=ax_k.transAxes)
                                ax_k.text(0.5, 0.2, str(cat),
                                          ha='center', va='center', fontsize=10,
                                          color='#6B7280', transform=ax_k.transAxes)
                                if targets_k is not None and cat in targets_k:
                                    pct = val / targets_k[cat] * 100
                                    color_a = '#16A34A' if pct >= 100 else '#DC2626'
                                    ax_k.text(0.5, 0.85, f'{pct:.1f}%',
                                              ha='center', va='center', fontsize=11,
                                              color=color_a, transform=ax_k.transAxes)
                            for i in range(n_k, len(axes_k)):
                                axes_k[i].axis('off')
                        else:
                            total_k  = df[val_col_k].sum()
                            fig, ax_k = plt.subplots(figsize=(5, 3))
                            ax_k.axis('off')
                            ax_k.text(0.5, 0.6, f'{total_k:,.1f}',
                                      ha='center', va='center', fontsize=40,
                                      color='#2563EB', fontweight='bold',
                                      transform=ax_k.transAxes)
                            ax_k.text(0.5, 0.2, lbl_k,
                                      ha='center', va='center', fontsize=13,
                                      color='#6B7280', transform=ax_k.transAxes)
                            if target_col_k and target_col_k in df.columns:
                                tgt = df[target_col_k].sum()
                                pct = total_k / tgt * 100 if tgt != 0 else 0
                                color_a = '#16A34A' if pct >= 100 else '#DC2626'
                                ax_k.text(0.5, 0.85, f'达成率 {pct:.1f}%',
                                          ha='center', va='center', fontsize=12,
                                          color=color_a, transform=ax_k.transAxes)
                        plt.suptitle('KPI 指标卡', y=1.02)
                        plt.tight_layout()
                        chart_path = os.path.join(self.charts_path, f'chart_{timestamp}_kpi_card.png')
                        plt.savefig(chart_path, dpi=100, bbox_inches='tight')
                        plt.close()
                        chart_files.append(f'chart_{timestamp}_kpi_card.png')
                        logger.info(f"生成 KPI 指标卡: {chart_path}")
                    except Exception as e:
                        logger.warning(f"生成 KPI 指标卡失败: {str(e)}")

            # 32. 帕累托图
            if "pareto" in chart_types:
                m = column_mappings.get("pareto", {})
                if not _skip("pareto", m):
                    try:
                        cat_col_pa = m["category_col"]
                        val_col_pa = m["value_col"]
                        agg_f_pa   = m.get("agg_func", "sum")
                        agg_pa = df.groupby(cat_col_pa)[val_col_pa].agg(agg_f_pa).sort_values(ascending=False)
                        cumsum_pa  = agg_pa.cumsum() / agg_pa.sum() * 100
                        x_pos_pa   = range(len(agg_pa))
                        fig, ax1_pa = plt.subplots(figsize=(12, 6))
                        colors_pa = plt.cm.Blues(np.linspace(0.4, 0.8, len(agg_pa)))[::-1]
                        ax1_pa.bar(x_pos_pa, agg_pa.values, color=colors_pa, edgecolor='white')
                        ax1_pa.set_xticks(x_pos_pa)
                        ax1_pa.set_xticklabels(agg_pa.index, rotation=30, ha='right', fontsize=9)
                        ax1_pa.set_ylabel(val_col_pa)
                        ax2_pa = ax1_pa.twinx()
                        ax2_pa.plot(x_pos_pa, cumsum_pa.values, 'r-o', markersize=5, linewidth=2)
                        ax2_pa.axhline(80, linestyle='--', color='orange', linewidth=1.2,
                                       label='80% 线')
                        ax2_pa.set_ylabel('累计占比 %')
                        ax2_pa.set_ylim(0, 105)
                        ax2_pa.legend(loc='center right')
                        ax1_pa.set_title(f'{cat_col_pa} 帕累托图')
                        ax1_pa.grid(axis='y', alpha=0.3)
                        plt.tight_layout()
                        chart_path = os.path.join(self.charts_path, f'chart_{timestamp}_pareto.png')
                        plt.savefig(chart_path, dpi=100, bbox_inches='tight')
                        plt.close()
                        chart_files.append(f'chart_{timestamp}_pareto.png')
                        logger.info(f"生成帕累托图: {chart_path}")
                    except Exception as e:
                        logger.warning(f"生成帕累托图失败: {str(e)}")

            # 33. 控制图 (SPC)
            if "control_chart" in chart_types:
                m = column_mappings.get("control_chart", {})
                if not _skip("control_chart", m):
                    try:
                        val_col_cc  = m["value_col"]
                        x_col_cc    = m.get("x_col")
                        group_col_cc = m.get("group_col")
                        sigma_cc    = int(m.get("sigma") or 3)

                        def _plot_spc(sub_cc, ax_cc, x_cc, name_cc):
                            vals_cc = sub_cc[val_col_cc].values
                            mean_cc = np.mean(vals_cc)
                            std_cc  = np.std(vals_cc, ddof=1)
                            ucl_cc  = mean_cc + sigma_cc * std_cc
                            lcl_cc  = mean_cc - sigma_cc * std_cc
                            out_cc  = (vals_cc > ucl_cc) | (vals_cc < lcl_cc)
                            c_cc    = ['#DC2626' if o else '#2563EB' for o in out_cc]
                            ax_cc.plot(x_cc, vals_cc, '-', color='#2563EB', lw=1.2, zorder=1)
                            ax_cc.scatter(x_cc, vals_cc, c=c_cc, s=40, zorder=2)
                            ax_cc.axhline(mean_cc, color='gray',   lw=1.2, label=f'均值 {mean_cc:.2f}')
                            ax_cc.axhline(ucl_cc,  color='red',    lw=1,   linestyle='--',
                                          label=f'UCL {ucl_cc:.2f}')
                            ax_cc.axhline(lcl_cc,  color='red',    lw=1,   linestyle='--',
                                          label=f'LCL {lcl_cc:.2f}')
                            ax_cc.set_title(name_cc)
                            ax_cc.legend(fontsize=8)
                            ax_cc.grid(alpha=0.3)

                        if group_col_cc and group_col_cc in df.columns:
                            groups_cc = df[group_col_cc].unique()
                            fig, axes_cc = plt.subplots(len(groups_cc), 1,
                                                        figsize=(14, 4 * len(groups_cc)),
                                                        sharex=False)
                            axes_cc = [axes_cc] if len(groups_cc) == 1 else axes_cc
                            for i, grp_cc in enumerate(groups_cc):
                                sub_cc = df[df[group_col_cc] == grp_cc]
                                x_cc = (sub_cc[x_col_cc].values if x_col_cc and x_col_cc in df.columns
                                        else range(len(sub_cc)))
                                _plot_spc(sub_cc, axes_cc[i], x_cc, str(grp_cc))
                        else:
                            fig, ax_cc = plt.subplots(figsize=(14, 5))
                            x_cc = (df[x_col_cc].values if x_col_cc and x_col_cc in df.columns
                                    else range(len(df)))
                            _plot_spc(df, ax_cc, x_cc, f'{val_col_cc} 控制图 (±{sigma_cc}σ)')
                        plt.tight_layout()
                        chart_path = os.path.join(self.charts_path, f'chart_{timestamp}_control_chart.png')
                        plt.savefig(chart_path, dpi=100, bbox_inches='tight')
                        plt.close()
                        chart_files.append(f'chart_{timestamp}_control_chart.png')
                        logger.info(f"生成控制图: {chart_path}")
                    except Exception as e:
                        logger.warning(f"生成控制图失败: {str(e)}")

            # 34. Q-Q 图
            if "qqplot" in chart_types:
                m = column_mappings.get("qqplot", {})
                if not _skip("qqplot", m):
                    try:
                        import scipy.stats as stats
                        val_col_qq   = m["value_col"]
                        group_col_qq = m.get("group_col")
                        if group_col_qq and group_col_qq in df.columns:
                            groups_qq = df[group_col_qq].unique()
                            n_qq = len(groups_qq)
                            fig, axes_qq = plt.subplots(1, n_qq,
                                                        figsize=(5 * n_qq, 5),
                                                        sharey=False)
                            axes_qq = [axes_qq] if n_qq == 1 else axes_qq
                            for i, grp_qq in enumerate(groups_qq):
                                vals_qq = df[df[group_col_qq] == grp_qq][val_col_qq].dropna()
                                stats.probplot(vals_qq, dist="norm", plot=axes_qq[i])
                                axes_qq[i].set_title(f'Q-Q 图 ({grp_qq})')
                        else:
                            vals_qq = df[val_col_qq].dropna()
                            fig, ax_qq = plt.subplots(figsize=(6, 6))
                            stats.probplot(vals_qq, dist="norm", plot=ax_qq)
                            ax_qq.set_title(f'{val_col_qq} Q-Q 图')
                        plt.tight_layout()
                        chart_path = os.path.join(self.charts_path, f'chart_{timestamp}_qqplot.png')
                        plt.savefig(chart_path, dpi=100, bbox_inches='tight')
                        plt.close()
                        chart_files.append(f'chart_{timestamp}_qqplot.png')
                        logger.info(f"生成 Q-Q 图: {chart_path}")
                    except ImportError:
                        logger.warning("生成 Q-Q 图失败: scipy 未安装，请 pip install scipy")
                    except Exception as e:
                        logger.warning(f"生成 Q-Q 图失败: {str(e)}")

            # 35. 甘特图
            if "gantt" in chart_types:
                m = column_mappings.get("gantt", {})
                if not _skip("gantt", m):
                    try:
                        task_col_g  = m["task_col"]
                        start_col_g = m["start_col"]
                        end_col_g   = m["end_col"]
                        group_col_g = m.get("group_col")
                        sub_g = df[[task_col_g, start_col_g, end_col_g]
                                   + ([group_col_g] if group_col_g and group_col_g in df.columns else [])
                                  ].dropna(subset=[task_col_g, start_col_g, end_col_g]).copy()
                        sub_g[start_col_g] = pd.to_datetime(sub_g[start_col_g], errors='coerce')
                        sub_g[end_col_g]   = pd.to_datetime(sub_g[end_col_g],   errors='coerce')
                        sub_g = sub_g.dropna(subset=[start_col_g, end_col_g])
                        sub_g = sub_g.sort_values(start_col_g)
                        tasks_g  = sub_g[task_col_g].tolist()
                        n_g      = len(tasks_g)
                        fig, ax_g = plt.subplots(figsize=(14, max(4, n_g * 0.4)))
                        colors_g  = plt.cm.tab20.colors
                        if group_col_g and group_col_g in sub_g.columns:
                            grp_cats = sub_g[group_col_g].unique()
                            grp_map  = {g: i for i, g in enumerate(grp_cats)}
                        for i, (_, row_g) in enumerate(sub_g.iterrows()):
                            dur = (row_g[end_col_g] - row_g[start_col_g]).days
                            color_idx = (grp_map[row_g[group_col_g]] if group_col_g and group_col_g in sub_g.columns
                                         else i)
                            ax_g.barh(i, dur, left=row_g[start_col_g],
                                      color=colors_g[color_idx % len(colors_g)],
                                      edgecolor='white', height=0.6, alpha=0.85)
                        ax_g.set_yticks(range(n_g))
                        ax_g.set_yticklabels(tasks_g, fontsize=9)
                        ax_g.invert_yaxis()
                        import matplotlib.dates as mdates
                        ax_g.xaxis.set_major_formatter(mdates.DateFormatter('%Y-%m-%d'))
                        ax_g.xaxis.set_major_locator(mdates.AutoDateLocator())
                        plt.xticks(rotation=30, ha='right')
                        ax_g.set_title('甘特图')
                        ax_g.grid(axis='x', alpha=0.3)
                        if group_col_g and group_col_g in sub_g.columns:
                            handles_g = [plt.Rectangle((0, 0), 1, 1,
                                          color=colors_g[grp_map[g] % len(colors_g)])
                                         for g in grp_cats]
                            ax_g.legend(handles_g, grp_cats, loc='lower right')
                        plt.tight_layout()
                        chart_path = os.path.join(self.charts_path, f'chart_{timestamp}_gantt.png')
                        plt.savefig(chart_path, dpi=100, bbox_inches='tight')
                        plt.close()
                        chart_files.append(f'chart_{timestamp}_gantt.png')
                        logger.info(f"生成甘特图: {chart_path}")
                    except Exception as e:
                        logger.warning(f"生成甘特图失败: {str(e)}")

            # ── 后置重命名：title 已在配置层封闭，此处直接使用 ─────────────────
            prefix = f'chart_{timestamp}_'
            for i, fname in enumerate(chart_files):
                if not (fname.startswith(prefix) and fname.endswith('.png')):
                    continue
                ct = fname[len(prefix):-4]
                title = (column_mappings or {}).get(ct, {}).get("title", "")
                if not title:
                    continue
                safe = "".join(
                    c if (c.isalnum() or ord(c) > 127) else '_'
                    for c in title
                )[:20].strip('_')
                if not safe:
                    continue
                new_fname = f'{prefix}{safe}.png'
                src = os.path.join(self.charts_path, fname)
                dst = os.path.join(self.charts_path, new_fname)
                if os.path.exists(src) and not os.path.exists(dst):
                    os.rename(src, dst)
                    chart_files[i] = new_fname

            logger.info(f"共生成 {len(chart_files)} 个图表")
            return chart_files

        except Exception as e:
            logger.error(f"图表生成失败: {str(e)}")
            return chart_files
    
    # ── create_table_*() 独立渲染方法（与 TABLE_RENDER_SPEC 字段名一一对应）────

    def create_table_basic_stats(self, df: pd.DataFrame,
                                  value_cols: List[str],
                                  title: Optional[str] = None) -> pd.DataFrame:
        return df[value_cols].describe()

    def create_table_crosstab(self, df: pd.DataFrame,
                               row_col: str, col_col: str,
                               value_col: Optional[str] = None,
                               title: Optional[str] = None) -> pd.DataFrame:
        if value_col:
            return pd.crosstab(df[row_col], df[col_col],
                               values=df[value_col], aggfunc='sum')
        return pd.crosstab(df[row_col], df[col_col])

    def create_table_pivot(self, df: pd.DataFrame,
                            index_col: str, value_cols: List[str],
                            columns_col: Optional[str] = None,
                            agg_func: str = "mean",
                            title: Optional[str] = None) -> pd.DataFrame:
        return df.pivot_table(index=index_col, columns=columns_col,
                              values=value_cols, aggfunc=agg_func)

    def create_table_groupby(self, df: pd.DataFrame,
                              group_col: str, value_cols: List[str],
                              agg_funcs: Optional[List[str]] = None,
                              title: Optional[str] = None) -> pd.DataFrame:
        funcs = agg_funcs or ["sum", "mean", "count"]
        return df.groupby(group_col)[value_cols].agg(funcs)

    def create_table_sorted(self, df: pd.DataFrame,
                             sort_col: str,
                             ascending: bool = False,
                             top_n: int = 20,
                             title: Optional[str] = None) -> pd.DataFrame:
        return df.sort_values(by=sort_col, ascending=ascending).head(top_n)

    def create_table_correlation(self, df: pd.DataFrame,
                                  value_cols: List[str],
                                  method: str = "pearson",
                                  title: Optional[str] = None) -> pd.DataFrame:
        return df[value_cols].corr(method=method)

    def create_table_comparison(self, df: pd.DataFrame,
                                 value_cols: List[str],
                                 title: Optional[str] = None) -> pd.DataFrame:
        return df[value_cols].agg(["mean", "median", "std", "min", "max"])

    def create_table_trend(self, df: pd.DataFrame,
                            value_cols: List[str],
                            time_col: Optional[str] = None,
                            top_n: int = 20,
                            title: Optional[str] = None) -> pd.DataFrame:
        result = df.sort_values(by=time_col) if time_col else df
        cols = ([time_col] if time_col else []) + value_cols
        return result[cols].head(top_n)

    def generate_tables(self, df: pd.DataFrame,
                         table_types: Optional[List[str]] = None,
                         column_mappings: Optional[Dict[str, Any]] = None
                         ) -> tuple:
        """
        根据数据生成表格并保存为 Excel 文件。

        列角色映射由 _generate_table_config() 提前生成，此处直接解包 kwargs
        调用对应 create_table_*() 方法，无需 if/elif 分支。

        Args:
            df: pandas DataFrame
            table_types: 需要生成的表格类型列表
            column_mappings: 各表格类型的列映射字典（来自 _generate_table_config）

        Returns:
            (table_files, table_dfs) 元组：
                table_files - 生成的表格文件名列表
                table_dfs   - {table_type: DataFrame} 字典，供后续分析使用
        """
        tables: List[str] = []
        table_dfs: Dict[str, Any] = {}
        if not table_types:
            logger.info("没有需要生成的表格")
            return tables, table_dfs

        timestamp = self.artifact_namer.timestamp_token()
        for tt in table_types:
            create_fn = getattr(self, f"create_table_{tt}", None)
            if create_fn is None:
                logger.warning(f"未知表格类型: {tt}")
                continue
            m = (column_mappings or {}).get(tt, {})
            if m.get("status") != "ok":
                logger.info(f"跳过表格 {tt}: {m.get('reason', '无有效配置')}")
                continue
            kwargs = {k: v for k, v in m.items()
                      if k not in ("status", "reason") and v is not None}
            try:
                result_df = create_fn(df, **kwargs)
                table_path = os.path.join(self.charts_path, f'table_{timestamp}_{tt}.xlsx')
                result_df.to_excel(table_path, index=True)
                tables.append(f'table_{timestamp}_{tt}.xlsx')
                table_dfs[tt] = result_df          # 保留内存中的 DataFrame
                logger.info(f"生成{tt}表: {table_path}")
            except Exception as e:
                logger.warning(f"生成{tt}表失败: {str(e)}")

        # ── 后置重命名：title 已在配置层封闭，此处直接使用 ─────────────────────
        prefix = f'table_{timestamp}_'
        for i, fname in enumerate(tables):
            if not (fname.startswith(prefix) and fname.endswith('.xlsx')):
                continue
            tt = fname[len(prefix):-5]
            title = (column_mappings or {}).get(tt, {}).get("title", "")
            if not title:
                continue
            safe = "".join(
                c if (c.isalnum() or ord(c) > 127) else '_'
                for c in title
            )[:20].strip('_')
            if not safe:
                continue
            new_fname = f'{prefix}{safe}.xlsx'
            src = os.path.join(self.charts_path, fname)
            dst = os.path.join(self.charts_path, new_fname)
            if os.path.exists(src) and not os.path.exists(dst):
                os.rename(src, dst)
                tables[i] = new_fname

        logger.info(f"共生成 {len(tables)} 个表格")
        return tables, table_dfs
    
    def _generate_chart_analysis(self, query: str, df: pd.DataFrame,
                                  chart_files: List[str], tables: List[str],
                                  data_summary: Dict,
                                  cleaning_report: Optional[Dict] = None,
                                  column_mappings: Optional[Dict[str, Any]] = None,
                                  render_errors: Optional[List[str]] = None,
                                  table_dfs: Optional[Dict[str, Any]] = None,
                                  business_context: Optional[str] = None,
                                  interactive_charts: Optional[Dict[str, Any]] = None,
                                  table_col_mappings: Optional[Dict[str, Any]] = None,
                                  sandbox_charts: Optional[List[Dict[str, str]]] = None) -> Optional[str]:
        """
        根据生成的图表和表格，让 LLM 进行最终分析。

        LLM 能看到：
        - 每张图表的实际列映射（x 轴 / y 轴 / 颜色分组 是哪列）
        - 渲染时报错的图表及原因
        - 每张表格的前 5 行真实数据
        - 数据清洗操作摘要

        因此 LLM 可以核查图表是否回答了用户问题，
        并基于真实数字而非泛泛描述给出洞察。
        """
        try:
            # ── 1. 图表列映射文字描述 ──────────────────────────────────────────
            FIELD_LABEL = {
                "x_col": "X轴", "y_col": "Y轴", "y_cols": "Y轴(多列)",
                "color_col": "颜色分组", "size_col": "气泡大小",
                "category_col": "分类轴", "value_col": "数值列",
                "group_col": "分组列", "left_col": "左侧列", "right_col": "右侧列",
                "numeric_cols": "数值列(多列)", "path_cols": "层级路径",
                "label_col": "标签列", "agg_func": "聚合方式",
                "col": "分布列",
            }
            CHART_CN = {
                "bar": "条形图", "line": "折线图", "scatter": "散点图",
                "pie": "饼图", "histogram": "直方图", "boxplot": "箱线图",
                "heatmap": "热力图", "area": "面积图", "stacked_area": "堆叠面积图",
                "violin": "小提琴图", "grouped_bar": "分组条形图",
                "correlation_heatmap": "相关性热力图", "bubble": "气泡图",
                "funnel": "漏斗图", "waterfall": "瀑布图", "sankey": "桑基图",
                "treemap": "矩形树图", "sunburst": "旭日图", "radar": "雷达图",
                "kpi_card": "KPI卡片", "gauge": "仪表盘", "bullet": "子弹图",
                "gantt": "甘特图", "pareto": "帕累托图", "waffle": "华夫饼图",
                "population_pyramid": "人口金字塔", "mirror_bar": "镜像条形图",
                "step": "阶梯图", "candlestick": "蜡烛图", "polar_bar": "极坐标柱图",
                "control_chart": "控制图", "qqplot": "Q-Q图", "hexbin": "六边形图",
                "kde": "核密度图", "choropleth": "地图热力图",
                "percent_stacked_bar": "百分比堆叠柱图",
            }

            mapping_lines = []
            if column_mappings:
                for ct, m in column_mappings.items():
                    if not isinstance(m, dict):
                        continue
                    cn = CHART_CN.get(ct, ct)
                    if m.get("status") == "skip":
                        mapping_lines.append(
                            f"  [跳过] {cn}（{ct}）— 配置阶段失败: {m.get('reason', '未知原因')}"
                        )
                    else:
                        field_parts = []
                        for k, v in m.items():
                            if k in ("status", "reason") or v is None:
                                continue
                            label = FIELD_LABEL.get(k, k)
                            val_str = "、".join(v) if isinstance(v, list) else str(v)
                            field_parts.append(f"{label}={val_str}")
                        mapping_lines.append(
                            f"  [已生成] {cn}（{ct}）— " + (", ".join(field_parts) or "无字段信息")
                        )

            if render_errors:
                for err in render_errors:
                    mapping_lines.append(f"  [渲染失败] {err}")

            chart_mapping_section = (
                "\n【图表列映射（请核查是否回答了用户问题）】\n" + "\n".join(mapping_lines)
                if mapping_lines else ""
            )

            # ── 2. 表格真实数据预览（前 5 行）──────────────────────────────────
            table_preview_lines = []
            if table_dfs:
                TABLE_CN = {
                    "basic_stats": "基础统计表", "crosstab": "交叉表",
                    "pivot": "透视表", "groupby": "分组汇总表",
                    "sorted": "排序表", "correlation": "相关性表",
                    "comparison": "对比表", "trend": "趋势表",
                }
                for tt, tdf in table_dfs.items():
                    if tdf is None or (hasattr(tdf, "empty") and tdf.empty):
                        continue
                    cn = TABLE_CN.get(tt, tt)
                    try:
                        preview = tdf.head(5).to_string()
                    except Exception:
                        preview = "(预览失败)"
                    table_preview_lines.append(f"\n  {cn}（{tt}，前5行）:\n{preview}")

            table_preview_section = (
                "\n【表格真实数据预览】" + "".join(table_preview_lines)
                if table_preview_lines else ""
            )

            # ── 3. 数据清洗操作摘要 ──────────────────────────────────────────
            cleaning_summary_lines = []
            if cleaning_report:
                cr = cleaning_report.get("clean", {})
                if cr.get("duplicates_dropped", 0) > 0:
                    cleaning_summary_lines.append(f"- 删除重复行: {cr['duplicates_dropped']} 行")
                if cr.get("type_conversions"):
                    cleaning_summary_lines.append(f"- 类型修正: {'; '.join(cr['type_conversions'])}")
                if cr.get("missing_filled"):
                    cleaning_summary_lines.append(f"- 缺失值填充: {'; '.join(cr['missing_filled'])}")
                if cr.get("columns_dropped"):
                    cleaning_summary_lines.append(f"- 高缺失列已删除: {'; '.join(cr['columns_dropped'])}")
                if cleaning_report.get("outliers"):
                    cleaning_summary_lines.append(
                        f"- 异常值处理（IQR cap）: {'; '.join(cleaning_report['outliers'])}"
                    )
            cleaning_section = (
                "\n【数据清洗操作】\n" + "\n".join(cleaning_summary_lines)
                if cleaning_summary_lines else ""
            )
            business_context_section = self._build_business_context_block(
                business_context,
                heading="业务规则与口径上下文",
            )

            # ── 4. 组装 Prompt ────────────────────────────────────────────────
            analysis_prompt = f"""你是一个专业的数据分析师。系统已根据用户问题生成了图表和表格，请基于真实数据给出有价值的洞察报告。

（内部参考：请先核查图表列映射是否正确回答了用户问题，若某图映射有误请在洞察中说明，不要单独列"自检"章节。）

【用户问题】
{query}

{business_context_section}
【数据基本信息】
- 行数: {data_summary['rows']}，列数: {data_summary['columns']}
- 列名: {', '.join(data_summary['column_names'])}
{cleaning_section}{chart_mapping_section}{table_preview_section}

【基本统计】
{data_summary['basic_stats']}

请按如下结构输出纯文字分析报告（不要插入任何占位标记，图表由系统自动关联）：

### 数据洞察
基于表格真实数值给出 3-5 条有数字支撑的发现，每条洞察描述具体现象和数值（如"华东区销售额 320 万，占全国 38%"）

### 归因分析
针对【数据洞察】中最显著的 1-2 个现象（如最大值/最小值/异常波动），用【表格真实数据预览】里的相关字段做对比解释"为什么"。
铁律：每条归因必须引用表格中真实存在的数字做对比（如"华东 320 万 vs 华南 160 万，差距由 X 列的 A 值 vs B 值贡献"）；若数据里看不到驱动因素，写"现有数据无法解释此差异，建议补充 X 维度数据"。
**严禁**编造未在表格中出现的因果（如"可能因促销活动"/"或因季节性因素"等无数据支撑的猜测）。

### 数据质量说明
若做过清洗/异常值处理，简要说明对结论的影响（无异常则省略此节）

### 建议
1-3 条针对用户问题的业务建议（应基于上面的洞察 + 归因，不要泛泛而谈）

注意：数据已知，不要使用"较高""有所增加"等模糊表述；不要输出"图表自检"章节；不要在文中插入任何 [[chart_ref:...]] 或 [[table_ref:...]] 标记。
"""

            ins_model, ins_timeout, ins_extra = self._insight_call_params()
            ins_kwargs: Dict[str, Any] = {
                "model": ins_model,
                "messages": [
                    {
                        "role": "system",
                        "content": (
                            "你是专业数据分析师。图表列映射和表格真实数据已提供，"
                            "请先自检列映射正确性，再基于真实数字给出洞察。"
                        ),
                    },
                    {"role": "user", "content": analysis_prompt},
                ],
                "temperature": 0.7,
                "timeout": ins_timeout,
                "max_tokens": 2000,
            }
            if ins_extra:
                ins_kwargs["extra_body"] = ins_extra
            response = self.client.chat.completions.create(**ins_kwargs)

            return response.choices[0].message.content

        except Exception as e:
            logger.error(f"图表分析失败: {str(e)}")
            return None

    # ── 查询结果只读契约（PRD 4.29 阶段 C · Sub-C3） ───────────────────────────

    @staticmethod
    def _readonly_fingerprint(df: "pd.DataFrame") -> Dict[str, Any]:
        """计算 df 的轻量指纹，用于检测渲染流水线是否对值做了 in-place 修改。

        包含：行列数 + 列名 + 数值列 sum + 字符串列拼接哈希 + 头尾各 5 行采样指纹。
        刻意做轻量：避免对完整 df 跑 hash 拖慢响应；够探测大多数 in-place 改值。
        """
        try:
            shape = (int(df.shape[0]), int(df.shape[1]))
            col_names = tuple(str(c) for c in df.columns)
            numeric_sum: Dict[str, Optional[float]] = {}
            string_hash: Dict[str, int] = {}
            for col in df.columns:
                series = df[col]
                try:
                    if pd.api.types.is_numeric_dtype(series):
                        s = series.dropna()
                        numeric_sum[str(col)] = float(s.sum()) if len(s) > 0 else None
                    elif pd.api.types.is_string_dtype(series) or series.dtype == object:
                        # 字符串列拼接哈希（用前 1000 行避免大表过慢）
                        head = series.head(1000).astype(str).tolist()
                        string_hash[str(col)] = hash("".join(head))
                except Exception:  # noqa: BLE001
                    continue
            head_tail: List[str] = []
            try:
                head_tail.append(df.head(5).to_csv(index=False))
                head_tail.append(df.tail(5).to_csv(index=False))
            except Exception:  # noqa: BLE001
                pass
            return {
                "shape": shape,
                "columns": col_names,
                "numeric_sum": numeric_sum,
                "string_hash": string_hash,
                "head_tail_hash": hash("".join(head_tail)),
            }
        except Exception as exc:  # noqa: BLE001
            return {"error": str(exc)}

    # ── 事实卡（Fact Card）生成（PRD 4.29 阶段 B · Sub-B1/B4） ──────────────────

    def _generate_fact_card(
        self,
        *,
        query: str,
        df: "pd.DataFrame",
        cleaning_report: Optional[Dict[str, Any]] = None,
        column_mappings: Optional[Dict[str, Any]] = None,
        table_dfs: Optional[Dict[str, Any]] = None,
        sql: str = "",
    ) -> Optional[Dict[str, Any]]:
        """LLM 把"自然语言总结"约束成"填证据卡"。返回 dict，失败返回 None。

        严格切片（Sub-B4）：prompt 只含 query / df 预览 / cleaning_report 摘要 /
        列映射摘要 / SQL；不放历史消息、不放上一题任何 session-level 状态。
        """
        try:
            from src.services import fact_card as _fc
        except Exception as exc:  # noqa: BLE001
            logger.warning("[fact_card] 模块加载失败，跳过: %s", exc)
            return None

        if df is None or len(df) == 0:
            return None

        # 1) 预览：前若干行 + 列名（CSV 形式更利于 LLM 看清行号/列名）
        preview_rows = min(20, len(df))
        try:
            df_preview_text = df.head(preview_rows).to_csv(index=True)
        except Exception as exc:  # noqa: BLE001
            logger.warning("[fact_card] df.to_csv 失败: %s", exc)
            df_preview_text = str(df.head(preview_rows))

        columns = [str(c) for c in df.columns]

        # 2) cleaning_report 摘要（避免把整个 dict 塞进去）
        cleaning_summary = ""
        if isinstance(cleaning_report, dict):
            try:
                clean_op = cleaning_report.get("clean") or {}
                outliers = cleaning_report.get("outliers") or {}
                cleaning_summary = (
                    f"重复行删除={clean_op.get('duplicates_dropped', 0)}, "
                    f"缺失填充列={list((clean_op.get('missing_filled') or {}).keys())}, "
                    f"类型转换={clean_op.get('type_conversions', {})}, "
                    f"异常值检测列={list(outliers.keys()) if isinstance(outliers, dict) else []}"
                )
            except Exception:  # noqa: BLE001
                cleaning_summary = ""

        # 3) 列映射摘要（仅取 status=ok 的简短描述）
        column_mappings_summary = ""
        if isinstance(column_mappings, dict):
            ok_items: List[str] = []
            for ct, m in column_mappings.items():
                if not isinstance(m, dict) or m.get("status") != "ok":
                    continue
                kw_pairs = [f"{k}={v}" for k, v in m.items() if k != "status"]
                ok_items.append(f"{ct}({', '.join(kw_pairs)})")
            column_mappings_summary = "; ".join(ok_items[:8])

        prompt = _fc.build_fact_card_prompt(
            query=query,
            df_preview_text=df_preview_text,
            columns=columns,
            cleaning_summary=cleaning_summary,
            sql=sql,
            column_mappings_summary=column_mappings_summary,
        )

        try:
            response = self.client.chat.completions.create(
                model=get_model(ModelRole.SYNTHESIS),
                messages=[
                    {"role": "system", "content": "你是严格按 schema 输出 JSON 的事实卡填表员。"},
                    {"role": "user", "content": prompt},
                ],
                temperature=0,
                max_tokens=1200,
                timeout=get_timeout(ModelRole.SYNTHESIS),
            )
            raw = (response.choices[0].message.content or "").strip()
        except Exception as exc:  # noqa: BLE001
            logger.warning("[fact_card] LLM 调用失败: %s", exc)
            return None

        card = _fc.safe_parse(raw)
        if card is None:
            logger.info("[fact_card] LLM 输出 parse 失败，跳过事实卡校验")
            return None

        try:
            return card.model_dump(mode="json")
        except Exception as exc:  # noqa: BLE001
            logger.warning("[fact_card] model_dump 失败: %s", exc)
            return None

    # ── 报告式 response_blocks 组装 ──────────────────────────────────────────

    def _split_prose_paragraphs(self, text: str) -> List[str]:
        """将 LLM 生成的纯文字分析拆成原子段落，用于图表匹配。"""
        import re as _re
        if not text:
            return []
        paragraphs: List[str] = []
        raw_chunks = [c.strip() for c in _re.split(r'\n\s*\n', text) if c.strip()]
        for chunk in raw_chunks:
            # 纯标题行（如 ### 数据洞察）单独保留
            if _re.match(r'^#{1,3}\s+\S', chunk) and '\n' not in chunk:
                paragraphs.append(chunk)
                continue
            # 有序列表（1. / 2.）拆成独立段落，便于逐条匹配图表
            items = _re.split(r'\n(?=\d+[.、]\s)', chunk)
            if len(items) > 1:
                paragraphs.extend(item.strip() for item in items if item.strip())
            else:
                paragraphs.append(chunk)
        return paragraphs

    def _best_paragraph_index(self, paragraphs: List[str], keywords: List[str]) -> int:
        """返回与关键词最匹配的段落下标；无匹配则返回最后一段。"""
        best_idx = len(paragraphs) - 1
        best_score = 0  # 初始值为 0，无匹配时保持 best_idx = last
        for i, para in enumerate(paragraphs):
            score = sum(1 for kw in keywords if kw in para)
            if score > best_score:
                best_score = score
                best_idx = i
        return best_idx

    def _assemble_response_blocks(
        self,
        prose: str,
        chart_types: List[str],
        table_types: List[str],
    ) -> List[Dict[str, Any]]:
        """
        后端确定性组装 response_blocks：LLM 只负责纯文字，图表/表格
        由后端按段落语义自动插入，不依赖 LLM 在文本中放置标记。

        chart_types / table_types 必须是实际成功生成的类型列表。
        """
        paragraphs = self._split_prose_paragraphs(prose)
        if not paragraphs:
            return []

        # 每个图表/表格 → 最匹配的段落下标
        chart_assign: Dict[str, int] = {
            ct: self._best_paragraph_index(
                paragraphs,
                _CHART_MATCH_KEYWORDS.get(ct, [ct]),
            )
            for ct in chart_types
        }
        table_assign: Dict[str, int] = {
            tt: self._best_paragraph_index(
                paragraphs,
                _TABLE_MATCH_KEYWORDS.get(tt, [tt]),
            )
            for tt in table_types
        }

        # 按段落顺序组装 blocks，每段后插入匹配到该段的图/表
        blocks: List[Dict[str, Any]] = []
        for i, para in enumerate(paragraphs):
            blocks.append({"type": "paragraph", "content": para})
            for ct in chart_types:
                if chart_assign[ct] == i:
                    blocks.append({"type": "chart_ref", "ref": ct})
            for tt in table_types:
                if table_assign[tt] == i:
                    blocks.append({"type": "table_ref", "ref": tt})

        return blocks

    def _generate_chart_suggestions(self, query: str, df: pd.DataFrame,
                                     chart_files: List[str], tables: List[str]) -> Dict[str, Any]:
        """
        生成图表优化建议
        
        Args:
            query: 用户原始查询
            df: 数据 DataFrame
            chart_files: 生成的图表文件列表
            tables: 生成的表格文件列表
        
        Returns:
            图表优化建议
        """
        suggestions = {
            "has_charts": len(chart_files) > 0,
            "has_tables": len(tables) > 0,
            "tips": []
        }
        
        numeric_cols = df.select_dtypes(include=['number']).columns.tolist()
        categorical_cols = df.select_dtypes(include=['object', 'category']).columns.tolist()
        
        if not chart_files and not tables:
            suggestions["tips"].append({
                "type": "no_output",
                "message": "本次分析未生成图表或表格",
                "hint": "可以尝试更明确的指令，如：\n"
                       "- '生成柱状图展示各区域销售额'\n"
                       "- '画一个散点图分析收入与支出的关系'\n"
                       "- '生成饼图展示各产品占比'"
            })
        
        if len(numeric_cols) >= 2 and not any("scatter" in cf for cf in chart_files):
            suggestions["tips"].append({
                "type": "scatter_suggestion",
                "message": f"数据包含多个数值列 ({', '.join(numeric_cols[:3])})，可以尝试生成散点图分析变量关系",
                "hint": "尝试：'生成散点图分析 X 和 Y 的关系'"
            })
        
        if categorical_cols and numeric_cols and not any("bar" in cf for cf in chart_files):
            suggestions["tips"].append({
                "type": "bar_suggestion", 
                "message": f"数据包含分类列 ({', '.join(categorical_cols[:2])})，可以尝试生成条形图对比各类别",
                "hint": "尝试：'生成条形图对比各类别的数值'"
            })
        
        if len(numeric_cols) >= 3 and not any("heatmap" in cf for cf in chart_files):
            suggestions["tips"].append({
                "type": "heatmap_suggestion",
                "message": "数据包含多个数值列，可以生成相关性热力图查看变量间关系",
                "hint": "尝试：'生成热力图分析各变量的相关性'"
            })
        
        return suggestions

    def _determine_types_joint(
        self,
        query: str,
        df: pd.DataFrame,
        domain: Optional[str] = None,
        logic: Optional[str] = None,
        business_context: Optional[str] = None,
    ) -> Dict[str, Any]:
        """
        合并 _determine_chart_types + _determine_table_types 为一次 LLM call。
        返回 {"chart_types": [...], "binned_columns": [...], "table_types": [...]}
        """
        numeric_cols     = df.select_dtypes(include=["number"]).columns.tolist()
        categorical_cols = df.select_dtypes(include=["object", "category"]).columns.tolist()

        from src.router import DOMAIN_CONTEXT, LOGIC_CONTEXT
        domain_hint = f"\n【业务领域背景】\n{DOMAIN_CONTEXT[domain]}" if domain and domain in DOMAIN_CONTEXT else ""
        logic_hint  = f"\n【分析逻辑导向】\n{LOGIC_CONTEXT[logic]}"  if logic  and logic  in LOGIC_CONTEXT  else ""
        business_hint = self._build_business_context_block(business_context, heading="业务规则与口径上下文")

        chart_menu = {
            "histogram": "直方图", "boxplot": "箱线图", "heatmap": "热力图",
            "line": "折线图", "bar": "条形图", "scatter": "散点图",
            "pie": "饼图", "stacked_bar": "堆叠条形图", "grouped_bar": "分组条形图",
            "violin": "小提琴图", "kde": "核密度图", "area": "面积图",
            "stacked_area": "堆叠面积图", "radar": "雷达图", "pairplot": "配对图",
            "population_pyramid": "人口金字塔图", "percent_stacked_bar": "百分比堆叠柱状图",
            "kpi_card": "KPI指标卡", "bullet": "子弹图", "gauge": "仪表盘",
            "waterfall": "瀑布图", "treemap": "矩形树图", "waffle": "华夫饼图",
            "sunburst": "旭日图", "sankey": "桑基图", "funnel": "漏斗图",
            "hexbin": "蜂巢图", "choropleth": "地理地图", "bubble": "气泡图",
            "correlation_heatmap": "相关性热力矩阵", "polar_bar": "极坐标柱状图",
            "mirror_bar": "镜像条形图", "candlestick": "蜡烛图", "step": "阶梯图",
            "pareto": "帕累托图", "control_chart": "控制图", "qqplot": "Q-Q图",
            "gantt": "甘特图",
        }
        table_menu = {
            "basic_stats": "基础统计表", "crosstab": "交叉表", "pivot": "透视表",
            "groupby": "分组汇总表", "sorted": "排序表", "correlation": "相关性表",
            "comparison": "对比表", "trend": "趋势表",
        }

        prompt = f"""你是数据可视化与分析专家。根据用户问题和数据特征，一次性判断需要哪些图表和表格。{domain_hint}{logic_hint}{business_hint}

【用户问题】
{query}

【数据特征】
- 数值列: {', '.join(numeric_cols) if numeric_cols else '无'}
- 分类列: {', '.join(categorical_cols) if categorical_cols else '无'}
- 数据行数: {len(df)}

【可选图表类型】
{json.dumps(chart_menu, ensure_ascii=False)}

【可选表格类型】
{json.dumps(table_menu, ensure_ascii=False)}

选图表规则：
1. 用户明确指定的图表类型必须选；2. 综合/全面分析选4-6个，一般分析选2-4个，指定类型时只选指定的；3. candlestick仅含OHLC四列时选；gantt仅含任务名+日期时选

选表格规则：
1. 默认生成1-2个辅助表格；2. 最多3个；3. 用户说"不需要表格"时返回空列表

请以JSON格式返回（只返回JSON）：
{{
  "chart_types": ["bar", "pie"],
  "binned_columns": [],
  "table_types": ["groupby", "basic_stats"],
  "reason": "..."
}}"""

        try:
            raw_text = ""
            for _retry in range(3):
                resp = self.client.chat.completions.create(
                    model=get_model(ModelRole.STRUCT_JSON),
                    messages=[
                        {"role": "system", "content": "你是数据可视化与分析专家，输出严格JSON。"},
                        {"role": "user",   "content": prompt},
                    ],
                    temperature=0.3,
                    timeout=get_llm_timeout(self._model_preset),
                    max_tokens=600,
                    response_format={"type": "json_object"},
                )
                raw_text = resp.choices[0].message.content or ""
                if raw_text.strip():
                    break
                logger.warning("[plan_analysis] JSON mode 返回空 content，重试 %d/2", _retry + 1)
            result = json.loads(extract_json_text(raw_text))
            chart_types  = result.get("chart_types", [])
            table_types  = result.get("table_types", [])
            binned_cols  = result.get("binned_columns", [])
            logger.info(f"[plan_analysis] 联合类型判断: charts={chart_types}, tables={table_types}")
            return {"chart_types": chart_types, "binned_columns": binned_cols, "table_types": table_types}
        except Exception as e:
            logger.warning(f"[plan_analysis] 联合类型判断失败，降级默认: {e}")
            default_charts = ["histogram"] if numeric_cols else []
            if len(numeric_cols) >= 2:
                default_charts.append("scatter")
            if categorical_cols:
                default_charts.append("bar")
            return {"chart_types": default_charts, "binned_columns": [], "table_types": ["basic_stats"]}

    def plan_analysis(self, file_path: str, query: str,
                      domain: Optional[str] = None,
                      logic: Optional[str] = None,
                      business_context: Optional[str] = None,
                      forced_chart_types: Optional[List[str]] = None,
                      forced_table_types: Optional[List[str]] = None,
                      progress_callback: Optional[Callable[[Dict[str, Any]], None]] = None) -> Dict[str, Any]:
        """
        分析规划阶段（Plan A 第一步）

        加载数据、预处理，然后确定图表/表格类型和列映射配置。
        不渲染任何图表或表格，只输出「分析计划」。

        三档路由：
        - forced_chart_types + forced_table_types 均提供 → Tier 2：跳过类型判断，只做列映射
        - 仅部分提供 → 未提供的那半边做联合判断（单次 LLM call）
        - 都不提供 → Tier 3：联合类型判断（1次）+ 列映射（1次）= 共 2次 LLM call

        返回的 chart_plan / table_plan 可直接传给 execute_analysis()。
        若部分图表列映射失败，skip_charts 中会列出原因，
        Agent 可据此决定是否修改计划再执行。

        Args:
            file_path: 数据文件路径
            query: 用户查询/分析需求
            domain: 业务领域（可选）
            logic: 分析逻辑模式（可选）

        Returns:
            {
              "success": bool,
              "data_shape": str,
              "columns": List[str],
              "ok_charts": List[str],        # 列映射验证通过的图表
              "skip_charts": Dict[str, str], # 跳过的图表及原因
              "ok_tables": List[str],
              "chart_plan": {                # 传给 execute_analysis 的图表计划
                  "chart_types": [...],
                  "binned_columns": [...],
                  "column_mappings": {...},
                  "config_file": str|None,
              },
              "table_plan": {                # 传给 execute_analysis 的表格计划
                  "table_types": [...],
                  "column_mappings": {...},
                  "config_file": str|None,
              },
            }
        """
        try:
            has_business_context = bool(str(business_context).strip()) if business_context is not None else False
            logger.info(
                f"[plan_analysis] 开始规划，query={query}, domain={domain}, "
                f"logic={logic}, has_business_context={has_business_context}"
            )

            self._emit_progress_note(progress_callback, "加载原始文件并应用已确认的预处理规则。", phase="plan_analysis")
            # 1. 加载 + 预处理（带缓存，供 execute_analysis 复用）
            artifact = self._resolve_analysis_artifact(file_path, query)
            df = artifact["df"]
            preprocess_report = artifact["preprocess_report"]
            cleaning_report = artifact["cleaning_report"]
            preprocess_fingerprint = artifact["preprocess_fingerprint"]
            logger.info(f"[plan_analysis] 预处理诊断: {preprocess_report['summary']}")

            if len(df) == 0:
                return {
                    "success": False,
                    "error": (
                        "预处理后数据为空（宽表转换可能失败）。"
                        "请在侧边栏「表格结构配置」中确认展开列选择正确，或点击「保持原格式」后重试。"
                    ),
                    "data_shape": "0行",
                    "cleaning_report": cleaning_report,
                }

            # ── 2. 确定图表/表格类型（路由分档）────────────────────────────────
            need_chart_detect = forced_chart_types is None
            need_table_detect = forced_table_types is None

            if need_chart_detect or need_table_detect:
                # Tier 3（都没指定）或部分指定：一次联合 LLM call 决定缺失的那半边
                self._emit_progress_note(progress_callback, "联合判断适合的图表与表格类型。", phase="plan_analysis")
                joint = self._determine_types_joint(
                    query, df,
                    domain=domain, logic=logic, business_context=business_context,
                )
                chart_types    = forced_chart_types if not need_chart_detect else joint.get("chart_types", [])
                table_types    = forced_table_types if not need_table_detect else joint.get("table_types", [])
                binned_columns = joint.get("binned_columns", [])
                tier = "Tier3" if (need_chart_detect and need_table_detect) else "Tier2-partial"
            else:
                # Tier 2：用户完全指定，直接跳过类型判断
                chart_types    = list(forced_chart_types)
                table_types    = list(forced_table_types)
                binned_columns = []
                tier = "Tier2"

            logger.info(f"[plan_analysis] {tier}: charts={chart_types}, tables={table_types}")

            # 关键词兜底：饼图/占比（仅在非强制模式下补充）
            if need_chart_detect:
                pie_keywords = ['饼图', '饼状图', '占比', '结构', '比例', '分布情况', 'pie']
                if any(kw in query.lower() or kw in query for kw in pie_keywords):
                    if "pie" not in chart_types and "binned_pie" not in chart_types:
                        chart_types.append("pie")

            self._emit_progress_note(progress_callback, "生成图表字段映射。", phase="plan_analysis")
            # 3. 生成图表列映射配置（LLM call，含重试）
            chart_config_result = self._generate_chart_config(
                query,
                df,
                chart_types,
                binned_columns,
                domain=domain,
                logic=logic,
                business_context=business_context,
            )
            column_mappings = chart_config_result.get("column_mappings", {})

            self._emit_progress_note(progress_callback, "生成表格字段映射。", phase="plan_analysis")
            # 4. 生成表格列映射配置（LLM call）
            table_config_result = self._generate_table_config(query, df, table_types)
            table_column_mappings = table_config_result.get("column_mappings", {})

            # 汇总规划摘要（Agent 可据此决定是否继续 / 修改计划）
            ok_charts = [
                ct for ct, m in column_mappings.items()
                if isinstance(m, dict) and m.get("status") == "ok"
            ]
            skip_charts = {
                ct: m.get("reason", "列映射验证失败")
                for ct, m in column_mappings.items()
                if isinstance(m, dict) and m.get("status") == "skip"
            }
            ok_tables = [
                tt for tt, m in table_column_mappings.items()
                if isinstance(m, dict) and m.get("status") == "ok"
            ]

            logger.info(
                f"[plan_analysis] 规划完成: ok_charts={ok_charts}, "
                f"skip={list(skip_charts.keys())}, ok_tables={ok_tables}"
            )

            return {
                "success": True,
                "data_shape": f"{len(df)} 行 × {len(df.columns)} 列",
                "columns": list(df.columns),
                "ok_charts": ok_charts,
                "skip_charts": skip_charts,
                "ok_tables": ok_tables,
                "chart_plan": {
                    "chart_types": chart_types,
                    "binned_columns": binned_columns,
                    "column_mappings": column_mappings,
                    "config_file": chart_config_result.get("config_file"),
                    "preprocess_fingerprint": preprocess_fingerprint,
                },
                "table_plan": {
                    "table_types": table_types,
                    "column_mappings": table_column_mappings,
                    "config_file": table_config_result.get("config_file"),
                    "preprocess_fingerprint": preprocess_fingerprint,
                },
                "preprocess_fingerprint": preprocess_fingerprint,
            }

        except Exception as e:
            logger.error(f"[plan_analysis] 失败: {e}", exc_info=True)
            return {"success": False, "error": str(e)}

    def execute_analysis(self, file_path: str, query: str,
                         chart_plan: Dict[str, Any],
                         table_plan: Dict[str, Any],
                         domain: Optional[str] = None,
                         logic: Optional[str] = None,
                         business_context: Optional[str] = None,
                         progress_callback: Optional[Callable[[Dict[str, Any]], None]] = None) -> Dict[str, Any]:
        """
        分析执行阶段（Plan A 第二步）

        接收 plan_analysis() 的规划结果，渲染图表/表格，生成洞察文本。
        此阶段不做 LLM 规划决策——图表类型和列映射已由 plan_analysis 确定。
        唯一的 LLM 调用是最后一步的洞察撰写（_generate_chart_analysis）。

        Args:
            file_path: 数据文件路径
            query: 用户查询/分析需求
            chart_plan: 来自 plan_analysis 的 chart_plan 字段
            table_plan: 来自 plan_analysis 的 table_plan 字段
            domain: 业务领域（可选，用于洞察生成上下文）
            logic: 分析逻辑模式（可选）

        Returns:
            与 analyze() 相同结构的结果字典
        """
        try:
            chart_types = chart_plan.get("chart_types", [])
            if not chart_types:
                return {
                    "status": "error",
                    "query": query,
                    "error": "分析计划未生成任何图表，请重新调用 plan_analysis 规划后再执行。",
                    "response": None,
                    "chart_files": [],
                    "tables": [],
                    "interactive_charts": {},
                    "chart_plan": chart_plan,
                    "table_plan": table_plan,
                }

            has_business_context = bool(str(business_context).strip()) if business_context is not None else False
            logger.info(
                f"[execute_analysis] 开始执行，query={query}, "
                f"has_business_context={has_business_context}"
            )

            self._emit_progress_note(progress_callback, "复用预处理结果并校验分析计划。", phase="execute_analysis")
            artifact = self._resolve_analysis_artifact(file_path, query)
            df = artifact["df"]
            preprocess_report = artifact["preprocess_report"]
            cleaning_report = artifact["cleaning_report"]
            preprocess_fingerprint = artifact["preprocess_fingerprint"]

            if len(df) == 0:
                return {
                    "status": "error",
                    "error": "预处理后数据为空，请检查宽表转换配置",
                    "response": "查询结果为空，暂无可视化数据。\n\n建议：检查筛选条件或数据源是否包含符合条件的记录。",
                    "data_shape": "0行",
                    "chart_files": [],
                    "interactive_charts": {},
                    "chart_status": "no_data",
                    "cleaning_report": cleaning_report,
                }

            # PRD 4.29 阶段 C · Sub-C3：查询结果只读契约。
            # 计算 df 渲染前指纹，渲染流水线（chart/table/summary）跑完后再校验。
            # 任何 in-place 改值都会被记录到 result["readonly_violation"]，便于排查。
            _readonly_fp_before = self._readonly_fingerprint(df)

            # 从规划结果中取参数
            chart_types        = chart_plan.get("chart_types", [])
            binned_columns     = chart_plan.get("binned_columns", [])
            column_mappings    = chart_plan.get("column_mappings", {})
            config_file        = chart_plan.get("config_file")
            table_types        = table_plan.get("table_types", [])
            table_col_mappings = table_plan.get("column_mappings", {})
            table_config_file  = table_plan.get("config_file")

            # 兼容 LLM/Agent 自拼装时把每张图的列配置放到顶层（而非 column_mappings 下）
            # 例如：chart_plan = {"chart_types": ["bar"], "bar": {"x_col":..., "y_col":...}}
            # 自动迁移到 column_mappings.bar，让下游验证/渲染统一走标准路径。
            #
            # 触发条件：(a) column_mappings[ct] 不存在；或 (b) 已存在但状态为 skip
            # （后者意味着 plan_analysis 自身失败，LLM 自拼的配置可作为补救）
            def _is_skip(m): return isinstance(m, dict) and str(m.get("status", "")).lower() == "skip"
            for ct in chart_types:
                top_cfg = chart_plan.get(ct)
                if not isinstance(top_cfg, dict) or _is_skip(top_cfg):
                    continue
                existing = column_mappings.get(ct)
                if existing is None or _is_skip(existing):
                    column_mappings = dict(column_mappings)
                    column_mappings[ct] = top_cfg
            for tt in table_types:
                top_cfg = table_plan.get(tt)
                if not isinstance(top_cfg, dict) or _is_skip(top_cfg):
                    continue
                existing = table_col_mappings.get(tt)
                if existing is None or _is_skip(existing):
                    table_col_mappings = dict(table_col_mappings)
                    table_col_mappings[tt] = top_cfg
            expected_fingerprint = (
                chart_plan.get("preprocess_fingerprint")
                or table_plan.get("preprocess_fingerprint")
            )
            if expected_fingerprint and expected_fingerprint != preprocess_fingerprint:
                logger.warning(
                    "[execute_analysis] preprocess_fingerprint changed between plan and execute: %s -> %s",
                    expected_fingerprint,
                    preprocess_fingerprint,
                )

            failed_charts = [
                ct for ct, m in column_mappings.items()
                if isinstance(m, dict) and m.get("status") == "skip"
            ]

            self._emit_progress_note(progress_callback, "渲染交互式图表与静态图表。", phase="execute_analysis")
            # 图表推荐（rule-based，无 LLM）
            chart_recommendations = []
            try:
                recommendations = self.chart_recommender.recommend_charts(df, query, logic_pattern=logic)
                chart_recommendations = [
                    {
                        "chart_type": r.chart_type,
                        "score": r.score,
                        "reason": r.reason,
                        "suggested_columns": r.suggested_columns,
                    }
                    for r in recommendations
                ]
            except Exception as e:
                logger.warning(f"[execute_analysis] 图表推荐失败: {e}")

            # 交互式图表渲染（Plotly，无 LLM）— 逐张生成并上报进度
            interactive_charts: Dict[str, Any] = {}
            render_errors: List[str] = []
            try:
                if chart_types:
                    _total = len(chart_types)
                    for _idx, _ct in enumerate(chart_types, 1):
                        self._emit_progress_note(
                            progress_callback,
                            f"正在生成图表 {_idx}/{_total}：{_ct}",
                            phase="chart_rendering",
                        )
                        _single = self.interactive_chart_generator.generate_all_charts(
                            df, [_ct], export=False, column_mappings=column_mappings
                        )
                        render_errors.extend(_single.get("errors", []))
                        for _chart_type, _fig in _single.get("figures", {}).items():
                            try:
                                interactive_charts[_chart_type] = self.interactive_chart_generator.figure_to_json(_fig)
                            except Exception as _e:
                                _err = f"{_chart_type} 序列化失败: {_e}"
                                render_errors.append(_err)
                                logger.warning(f"[execute_analysis] {_err}")
                    if render_errors:
                        logger.warning(f"[execute_analysis] 渲染错误: {render_errors}")
            except Exception as e:
                logger.error(f"[execute_analysis] 交互式图表生成失败: {e}", exc_info=True)

            # 静态图表渲染（matplotlib，无 LLM）
            chart_files = self.generate_charts(
                df, chart_types, binned_columns, column_mappings=column_mappings
            )

            self._emit_progress_note(progress_callback, "生成分析表格并整理数据摘要。", phase="execute_analysis")
            # 表格生成（pandas，无 LLM）
            tables, table_dfs = self.generate_tables(
                df, table_types, column_mappings=table_col_mappings
            )

            # 数据摘要
            data_summary = self.create_smart_dataframe(df)

            self._emit_progress_note(progress_callback, "撰写最终洞察结论。", phase="execute_analysis")
            # LLM 洞察撰写（唯一的 LLM 调用）
            result_text = self._generate_chart_analysis(
                query, df, chart_files, tables, data_summary,
                cleaning_report=cleaning_report,
                column_mappings=column_mappings,
                render_errors=render_errors,
                table_dfs=table_dfs,
                business_context=business_context,
            )

            # 洞察生成失败时回退
            if not result_text:
                business_hint = self._build_business_context_block(
                    business_context,
                    heading="业务规则与口径上下文",
                )
                ins2_model, ins2_timeout, ins2_extra = self._insight_call_params()
                ins2_kwargs: Dict[str, Any] = {
                    "model": ins2_model,
                    "messages": [
                        {"role": "system", "content": "你是一个专业的数据分析师，能够深入分析数据并提供有价值的见解。"},
                        {"role": "user", "content": (
                            f"{business_hint}"
                            f"数据概况：{data_summary['rows']}行×{data_summary['columns']}列，"
                            f"列名：{', '.join(data_summary['column_names'])}\n"
                            f"用户问题：{query}\n请提供详细的分析结果，包括关键发现和建议。"
                        )},
                    ],
                    "temperature": 0.7,
                    "timeout": ins2_timeout,
                    "max_tokens": 2000,
                }
                if ins2_extra:
                    ins2_kwargs["extra_body"] = ins2_extra
                response = self.client.chat.completions.create(**ins2_kwargs)
                result_text = response.choices[0].message.content

            chart_suggestions = self._generate_chart_suggestions(query, df, chart_files, tables)
            # 先清理 result_text（兼容旧 prompt 万一残留标记），再组装 blocks
            cleaned_result_text = strip_response_ref_markers(result_text or "")
            response_blocks = self._assemble_response_blocks(
                cleaned_result_text,
                chart_types=list(interactive_charts.keys()),   # 只用实际成功的图表
                table_types=list(table_dfs.keys()),
            )

            logger.info(
                f"[execute_analysis] 完成: charts={len(interactive_charts)}, "
                f"tables={len(tables)}, failed={failed_charts}"
            )

            # 事实卡（PRD 4.29 阶段 B · Sub-B1/B4）：在最后一步生成结构化 claim 卡，
            # GroundingVerifier 在 main_workflow 后置钩子中对账。生成失败不影响主流程。
            fact_card_dict: Optional[Dict[str, Any]] = None
            try:
                fact_card_dict = self._generate_fact_card(
                    query=query,
                    df=df,
                    cleaning_report=cleaning_report,
                    column_mappings=column_mappings,
                    table_dfs=table_dfs,
                )
            except Exception as exc:  # noqa: BLE001
                logger.warning("[execute_analysis] 事实卡生成异常（已忽略）: %s", exc)

            # PRD 4.29 阶段 C · Sub-C3：只读契约校验。指纹不变 → 通过；
            # 不一致 → 仅记录元信息（不抛异常，避免破坏现有功能），由 sanity 阶段 D 仪表盘消费
            readonly_violation: Optional[Dict[str, Any]] = None
            try:
                _readonly_fp_after = self._readonly_fingerprint(df)
                if _readonly_fp_before != _readonly_fp_after:
                    readonly_violation = {
                        "before": _readonly_fp_before,
                        "after": _readonly_fp_after,
                        "message": "result_df 在渲染流水线中被修改，违反查询结果只读契约",
                    }
                    logger.error(
                        "[execute_analysis] readonly contract violated: %s -> %s",
                        _readonly_fp_before, _readonly_fp_after,
                    )
            except Exception as exc:  # noqa: BLE001
                logger.debug("[execute_analysis] readonly fingerprint 校验异常: %s", exc)

            # 按 LogicPattern 优先级排序：总览→分布→对比→关联→趋势→流转→地图→质量→流程
            sorted_interactive = dict(
                sorted(
                    interactive_charts.items(),
                    key=lambda kv: _CHART_LOGIC_PRIORITY.get(kv[0], 99),
                )
            )
            chart_order = list(sorted_interactive.keys())

            return {
                "status": "success",
                "query": query,
                "response": cleaned_result_text,
                "data_shape": f"{len(df)} 行 × {len(df.columns)} 列",
                "columns": list(df.columns),
                "charts_saved": self.save_charts,
                "chart_files": chart_files,
                "charts_path": self.charts_path,
                "chart_config_file": config_file,
                "table_config_file": table_config_file,
                "tables": tables,
                "table_types": table_types,
                "chart_suggestions": chart_suggestions,
                "chart_recommendations": chart_recommendations,
                "interactive_charts": sorted_interactive,
                "chart_order": chart_order,
                "chart_plan": chart_plan,
                "table_plan": table_plan,
                "failed_charts": failed_charts,
                "preprocess_report": preprocess_report,
                "cleaning_report": cleaning_report,
                "domain": domain,
                "logic": logic,
                "business_context": business_context,
                "preprocess_fingerprint": preprocess_fingerprint,
                "response_blocks": response_blocks,
                "fact_card": fact_card_dict,
                "readonly_violation": readonly_violation,
            }

        except Exception as e:
            logger.error(f"[execute_analysis] 失败: {e}", exc_info=True)
            err_msg = str(e)
            return {
                "status": "error",
                "query": query,
                "error": err_msg,
                # 给前端一段可读的文字说明，避免用户看到纯空白
                "response": (
                    "数据分析遇到问题，本次无法生成可视化图表。\n\n"
                    f"**原因：** {err_msg[:300]}\n\n"
                    "建议：尝试简化查询，或确认数据文件包含所需字段。"
                ),
                "chart_files": [],
                "interactive_charts": {},
                "chart_status": "error",
                "chart_error_reason": err_msg,
            }

    def analyze(self, file_path: str, query: str,
                domain: Optional[str] = None,
                logic: Optional[str] = None,
                business_context: Optional[str] = None,
                progress_callback: Optional[Callable[[Dict[str, Any]], None]] = None) -> Dict[str, Any]:
        """
        执行数据分析（向后兼容接口）

        内部调用 plan_analysis() + execute_analysis()，
        保持返回结构与历史版本完全一致。

        Args:
            file_path: 数据文件路径
            query: 用户查询/分析需求
            domain: 业务领域（来自路由器 IntentResult.domain，可为 None）
            logic: 分析逻辑模式（来自路由器 IntentResult.logic，可为 None）

        Returns:
            包含分析结果的字典
        """
        try:
            has_business_context = bool(str(business_context).strip()) if business_context is not None else False
            logger.info(
                f"开始分析，查询: {query}, domain={domain}, logic={logic}, "
                f"has_business_context={has_business_context}"
            )

            plan_kwargs = {
                "domain": domain,
                "logic": logic,
                "business_context": business_context,
            }
            if progress_callback is not None:
                plan_kwargs["progress_callback"] = progress_callback
            plan = self.plan_analysis(
                file_path,
                query,
                **plan_kwargs,
            )

            if not plan.get("success"):
                return {
                    "status": "error",
                    "error": plan.get("error", "分析规划失败"),
                    "data_shape": plan.get("data_shape", ""),
                    "cleaning_report": plan.get("cleaning_report", {}),
                    "query": query,
                    "response": None,
                    "chart_files": [],
                }

            execute_kwargs = {
                "file_path": file_path,
                "query": query,
                "chart_plan": plan["chart_plan"],
                "table_plan": plan["table_plan"],
                "domain": domain,
                "logic": logic,
                "business_context": business_context,
            }
            if progress_callback is not None:
                execute_kwargs["progress_callback"] = progress_callback

            return self.execute_analysis(**execute_kwargs)

        except Exception as e:
            logger.error(f"分析失败: {str(e)}")
            return {
                "status": "error",
                "query": query,
                "error": str(e),
                "response": None,
                "chart_files": []
            }
    
    def quick_analyze(self, df: pd.DataFrame, query: str) -> Dict[str, Any]:
        """
        快速分析（直接使用 DataFrame，无需加载文件）
        
        Args:
            df: pandas DataFrame
            query: 用户查询
        
        Returns:
            分析结果
        """
        try:
            logger.info(f"快速分析，查询: {query}")
            
            # 创建数据摘要
            data_summary = self.create_smart_dataframe(df)
            
            # 构建分析提示
            analysis_prompt = f"""
你是一个专业的数据分析师。请根据以下数据信息，回答用户的分析问题。

【数据信息】
- 行数: {data_summary['rows']}
- 列数: {data_summary['columns']}
- 列名: {', '.join(data_summary['column_names'])}

【数据预览】
{data_summary['preview']}

【用户问题】
{query}

请提供清晰的分析结果。"""
            
            # 调用 DeepSeek API
            response = self.client.chat.completions.create(
                model=get_model(ModelRole.SYNTHESIS),
                messages=[
                    {
                        "role": "system",
                        "content": "你是一个专业的数据分析师。"
                    },
                    {
                        "role": "user",
                        "content": analysis_prompt
                    }
                ],
                temperature=0.7,
                timeout=get_timeout(ModelRole.SYNTHESIS),
                max_tokens=1000
            )
            
            result_text = response.choices[0].message.content
            
            logger.info("快速分析完成")
            
            return {
                "status": "success",
                "query": query,
                "response": result_text,
                "data_shape": f"{len(df)} 行 × {len(df.columns)} 列"
            }
        
        except Exception as e:
            logger.error(f"快速分析失败: {str(e)}")
            return {
                "status": "error",
                "query": query,
                "error": str(e),
                "response": None
            }
    
    def get_data_summary(self, file_path: str) -> Dict[str, Any]:
        """
        获取数据摘要信息
        
        Args:
            file_path: 数据文件路径
        
        Returns:
            数据摘要字典
        """
        try:
            df = self.load_data(file_path)
            
            summary = {
                "file": file_path,
                "rows": len(df),
                "columns": len(df.columns),
                "column_names": list(df.columns),
                "dtypes": dict(df.dtypes.astype(str)),
                "missing_values": dict(df.isnull().sum()),
                "head": df.head(3).to_dict(orient='records')
            }
            
            logger.info(f"数据摘要: {len(df)} 行, {len(df.columns)} 列")
            return summary
        
        except Exception as e:
            logger.error(f"获取数据摘要失败: {str(e)}")
            return {"status": "error", "error": str(e)}


# 简化使用接口
def analyze_data(file_path: str, 
                query: str,
                save_charts: bool = True,
                charts_path: str = "./data/exports/charts") -> Dict[str, Any]:
    """
    快速分析数据的便利函数
    
    Args:
        file_path: Excel/CSV 文件路径
        query: 分析查询
        save_charts: 是否保存图表
        charts_path: 图表保存路径
    
    Returns:
        分析结果字典
    """
    engine = DataAnalysisEngine(
        save_charts=save_charts,
        charts_path=charts_path
    )
    return engine.analyze(file_path, query)


if __name__ == "__main__":
    # 演示和测试
    print("=" * 60)
    print("OpsMind 数据分析引擎 - 演示")
    print("=" * 60)
    
    # 初始化引擎
    engine = DataAnalysisEngine(
        save_charts=True,
        charts_path="./data/exports/charts"
    )
    
    # 创建示例数据
    print("\n1. 创建示例数据...")
    sample_data = {
        '日期': ['2024-01-01', '2024-01-02', '2024-01-03', '2024-01-04', '2024-01-05'],
        '销售额': [1000, 1200, 950, 1300, 1100],
        '访问量': [500, 620, 480, 650, 550],
        '转化率': [0.15, 0.18, 0.12, 0.20, 0.16],
        '渠道': ['直接', '搜索', '广告', '直接', '社交']
    }
    df = pd.DataFrame(sample_data)
    
    print("示例数据:")
    print(df)
    
    # 测试快速分析
    print("\n2. 测试快速分析...")
    print("-" * 60)
    
    queries = [
        "计算平均销售额和最高销售额",
        "按渠道统计总销售额",
        "计算转化率的标准差",
    ]
    
    for query in queries:
        print(f"\n查询: {query}")
        result = engine.quick_analyze(df, query)
        if result['status'] == 'success':
            print(f"结果: {result['response']}")
        else:
            print(f"错误: {result['error']}")
    
    print("\n" + "=" * 60)
    print("演示完成！")
    print("=" * 60)
    print("\n使用方法:")
    print("  engine = DataAnalysisEngine()")
    print("  result = engine.analyze('data.xlsx', '请分析销售数据')")
    print("\n  或者使用便利函数:")
    print("  result = analyze_data('data.xlsx', '请分析销售数据')")
