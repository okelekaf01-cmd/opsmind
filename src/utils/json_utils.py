from __future__ import annotations

import base64
import json
import math
from collections.abc import Mapping
from dataclasses import asdict, is_dataclass
from datetime import date, datetime, time
from decimal import Decimal
from enum import Enum
from pathlib import Path
from typing import Any
from uuid import UUID

try:
    import numpy as np
except ImportError:  # pragma: no cover - optional dependency in some tests
    np = None

try:
    import pandas as pd
except ImportError:  # pragma: no cover - optional dependency in some tests
    pd = None


_RECURSIVE_REF = "<recursive-ref>"


def make_json_safe(value: Any) -> Any:
    """Recursively normalize runtime objects into JSON-safe values."""
    return _make_json_safe(value, seen=set())


def json_safe_dumps(
    value: Any,
    *,
    ensure_ascii: bool = False,
    sort_keys: bool = False,
    indent: int | None = None,
) -> str:
    """Serialize arbitrary runtime values into strict JSON safely."""
    return json.dumps(
        make_json_safe(value),
        ensure_ascii=ensure_ascii,
        sort_keys=sort_keys,
        indent=indent,
        allow_nan=False,
    )


def _make_json_safe(value: Any, *, seen: set[int]) -> Any:
    if value is None or isinstance(value, (str, bool, int)):
        return value

    if isinstance(value, float):
        return value if math.isfinite(value) else None

    if isinstance(value, Decimal):
        return str(value) if value.is_finite() else None

    if isinstance(value, (datetime, date, time)):
        return value.isoformat()

    if isinstance(value, UUID):
        return str(value)

    if isinstance(value, Path):
        return str(value)

    if isinstance(value, Enum):
        return _make_json_safe(value.value, seen=seen)

    if isinstance(value, bytes):
        try:
            return value.decode("utf-8")
        except UnicodeDecodeError:
            return "base64:" + base64.b64encode(value).decode("ascii")

    if np is not None:
        if isinstance(value, np.ndarray):
            return _normalize_sequence(value.tolist(), seen=seen)
        if isinstance(value, np.generic):
            return _make_json_safe(value.item(), seen=seen)

    if pd is not None:
        if value is pd.NA or value is pd.NaT:
            return None
        if isinstance(value, pd.Timestamp):
            if pd.isna(value):
                return None
            return value.isoformat()
        if isinstance(value, pd.Timedelta):
            return value.isoformat() if hasattr(value, "isoformat") else str(value)
        if isinstance(value, pd.Series):
            return _normalize_sequence(value.tolist(), seen=seen)
        if isinstance(value, pd.Index):
            return _normalize_sequence(value.tolist(), seen=seen)
        if isinstance(value, pd.DataFrame):
            return _normalize_sequence(value.to_dict(orient="records"), seen=seen)

    if is_dataclass(value) and not isinstance(value, type):
        return _make_json_safe(asdict(value), seen=seen)

    if hasattr(value, "model_dump") and callable(value.model_dump):
        return _make_json_safe(value.model_dump(), seen=seen)

    if hasattr(value, "dict") and callable(value.dict):
        return _make_json_safe(value.dict(), seen=seen)

    if isinstance(value, Mapping):
        obj_id = id(value)
        if obj_id in seen:
            return _RECURSIVE_REF
        seen.add(obj_id)
        try:
            return {
                str(key): _make_json_safe(item, seen=seen)
                for key, item in value.items()
            }
        finally:
            seen.remove(obj_id)

    if isinstance(value, (list, tuple)):
        return _normalize_sequence(value, seen=seen)

    if isinstance(value, (set, frozenset)):
        ordered = sorted(value, key=repr)
        return _normalize_sequence(ordered, seen=seen)

    return str(value)


def _normalize_sequence(values: Any, *, seen: set[int]) -> list[Any]:
    obj_id = id(values)
    if obj_id in seen:
        return [_RECURSIVE_REF]
    seen.add(obj_id)
    try:
        return [_make_json_safe(item, seen=seen) for item in values]
    finally:
        seen.remove(obj_id)
