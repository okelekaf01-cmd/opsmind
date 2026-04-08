"""
Services 模块导出。

使用懒加载避免仅使用知识库/聊天能力时，提前导入数据分析链路的重依赖
（例如 matplotlib、seaborn、numpy 字体缓存初始化等）。
"""

from importlib import import_module
from typing import Any, Dict, Tuple

_EXPORTS: Dict[str, Tuple[str, str]] = {
    "DataAnalysisEngine": (".data_engine", "DataAnalysisEngine"),
    "analyze_data": (".data_engine", "analyze_data"),
    "ChromaKBEngine": (".chroma_engine", "ChromaKBEngine"),
    "ChatAssistantEngine": (".chat_engine", "ChatAssistantEngine"),
    "KBIngestor": (".kb_ingestor", "KBIngestor"),
    "ContextManager": (".context_manager", "ContextManager"),
    "SessionContext": (".context_manager", "SessionContext"),
    "get_context_manager": (".context_manager", "get_context_manager"),
    "InteractiveChartGenerator": (".interactive_charts", "InteractiveChartGenerator"),
    "ChartTheme": (".interactive_charts", "ChartTheme"),
    "create_chart_generator": (".interactive_charts", "create_chart_generator"),
    "ChartRecommender": (".chart_recommender", "ChartRecommender"),
    "create_recommender": (".chart_recommender", "create_recommender"),
    "ChartRecommendation": (".chart_recommender", "ChartRecommendation"),
    "TableRecommendation": (".chart_recommender", "TableRecommendation"),
    "SandboxRunner": (".sandbox_runner", "SandboxRunner"),
    "SandboxSettings": (".sandbox_types", "SandboxSettings"),
    "SandboxExecutionRequest": (".sandbox_types", "SandboxExecutionRequest"),
    "SandboxExecutionResult": (".sandbox_types", "SandboxExecutionResult"),
    "MockSandboxProvider": (".sandbox_provider_mock", "MockSandboxProvider"),
    "LocalDockerSandboxProvider": (".sandbox_provider_local_docker", "LocalDockerSandboxProvider"),
    "VolcengineSandboxProvider": (".sandbox_provider_volcengine", "VolcengineSandboxProvider"),
}

__all__ = list(_EXPORTS)


def __getattr__(name: str) -> Any:
    if name not in _EXPORTS:
        raise AttributeError(f"module {__name__!r} has no attribute {name!r}")

    module_name, attr_name = _EXPORTS[name]
    module = import_module(module_name, __name__)
    value = getattr(module, attr_name)
    globals()[name] = value
    return value


def __dir__() -> list[str]:
    return sorted(list(globals().keys()) + __all__)
