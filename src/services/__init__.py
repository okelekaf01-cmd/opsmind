"""
Services 模块初始化
导出主要的服务类
"""

from .data_engine import DataAnalysisEngine, analyze_data
from .chroma_engine import ChromaKBEngine
from .chat_engine import ChatAssistantEngine
from .kb_ingestor import KBIngestor
from .context_manager import ContextManager, SessionContext, get_context_manager
from .interactive_charts import InteractiveChartGenerator, ChartTheme, create_chart_generator
from .chart_recommender import ChartRecommender, create_recommender, ChartRecommendation, TableRecommendation

__all__ = [
    'DataAnalysisEngine',
    'analyze_data',
    'ChromaKBEngine',
    'ChatAssistantEngine',
    'KBIngestor',
    'ContextManager',
    'SessionContext',
    'get_context_manager',
    'InteractiveChartGenerator',
    'ChartTheme',
    'create_chart_generator',
    'ChartRecommender',
    'create_recommender',
    'ChartRecommendation',
    'TableRecommendation',
]
