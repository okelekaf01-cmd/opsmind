"""
依赖注入：OpsMindCore 单例
"""
from src.main_workflow import OpsMindCore, get_core


def get_opsmind_core() -> OpsMindCore:
    """返回全局 OpsMindCore 单例，避免每次请求重建。"""
    return get_core()
