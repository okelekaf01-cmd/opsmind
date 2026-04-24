"""
Session-level DataFrame 内存缓存。

存储最近 N 个 session 的查询结果 DataFrame，供 Drilldown API 切片使用。
重启后清空（可接受，Drilldown 是非关键路径）。
"""
from __future__ import annotations

import threading
from collections import OrderedDict
from typing import Optional

import pandas as pd

_MAX_SESSIONS = 20
_lock = threading.Lock()
_cache: OrderedDict[str, pd.DataFrame] = OrderedDict()


def store(session_id: str, df: pd.DataFrame) -> None:
    """存入 session 的最新 DataFrame，超出上限时淘汰最旧的。"""
    with _lock:
        _cache.pop(session_id, None)
        _cache[session_id] = df
        while len(_cache) > _MAX_SESSIONS:
            _cache.popitem(last=False)


def load(session_id: str) -> Optional[pd.DataFrame]:
    """读取 session 的 DataFrame，不存在时返回 None。"""
    with _lock:
        return _cache.get(session_id)


def evict(session_id: str) -> None:
    """主动清除 session 缓存（会话结束时调用）。"""
    with _lock:
        _cache.pop(session_id, None)
