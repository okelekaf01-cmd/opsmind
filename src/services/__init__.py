"""
Services 模块初始化
导出主要的服务类
"""

from .pandas_ai_service import DataAnalysisEngine, analyze_data
from .knowledge_engine import MaxKBEngine, ask_knowledge_base, search_documents
from .context_manager import ContextManager, SessionContext, get_context_manager
from .interactive_charts import InteractiveChartGenerator, ChartTheme, create_chart_generator
from .chart_recommender import ChartRecommender, create_recommender, ChartRecommendation, TableRecommendation

__all__ = [
    'DataAnalysisEngine',
    'analyze_data',
    'MaxKBEngine',
    'ask_knowledge_base',
    'search_documents',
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
