"""
inspect_data 后端：对 workspace 中的文件做轻量 profiling。

三档颗粒度（互斥，按优先级选其一）：
  - inspect_data()                          # 档1: 列文件 ls
  - inspect_data(file="data.csv")           # 档2: 单文件 schema + role_hint
  - inspect_data(file=..., columns=[c], sample=5)  # 档3a: 看实际取值（数值/文本）
  - inspect_data(file=..., columns=[c], deep=True) # 档3b: 数值深挖统计

role_hint 由启发式规则生成，并附带 confidence（high/medium/low）和 alternatives。
LLM 看到 low 置信度时应进一步 deep/sample 确认。
"""

from __future__ import annotations

import logging
import math
from pathlib import Path
from typing import Any, Dict, List, Optional

import numpy as np
import pandas as pd

from src.services import workspace_manager

logger = logging.getLogger(__name__)


# ─────────────────────────────────────────────────────────────────────────────
# 文件读取
# ─────────────────────────────────────────────────────────────────────────────

def _load_table(path: Path) -> pd.DataFrame:
    """读取 workspace 中的数据文件，返回 DataFrame。"""
    suffix = path.suffix.lower()
    if suffix == ".csv":
        return pd.read_csv(path)
    if suffix in {".parquet", ".pq"}:
        return pd.read_parquet(path)
    if suffix in {".xlsx", ".xls"}:
        return pd.read_excel(path)
    if suffix == ".tsv":
        return pd.read_csv(path, sep="\t")
    raise ValueError(f"不支持的文件格式: {suffix}")


def _safe_value(v: Any) -> Any:
    """把 pandas / numpy 标量转成 JSON 可序列化值。"""
    if v is None:
        return None
    if isinstance(v, float) and (math.isnan(v) or math.isinf(v)):
        return None
    try:
        if pd.isna(v):
            return None
    except (TypeError, ValueError):
        pass
    if isinstance(v, (np.integer,)):
        return int(v)
    if isinstance(v, (np.floating,)):
        return float(v)
    if isinstance(v, (np.bool_,)):
        return bool(v)
    if isinstance(v, (int, float, str, bool)):
        return v
    return str(v)


# ─────────────────────────────────────────────────────────────────────────────
# role_hint 启发式判定
# ─────────────────────────────────────────────────────────────────────────────

def _suggest_role(series: pd.Series, n_rows: int) -> Dict[str, Any]:
    """根据 dtype + n_unique + 取值范围给出 role_hint。"""
    n_unique = int(series.nunique(dropna=True))
    out: Dict[str, Any] = {
        "suggested_role": "unknown",
        "confidence": "low",
        "alternatives": [],
    }

    if pd.api.types.is_datetime64_any_dtype(series):
        out.update(suggested_role="time_axis", confidence="high")
        return out

    is_numeric = pd.api.types.is_numeric_dtype(series) and not pd.api.types.is_bool_dtype(series)
    is_object = pd.api.types.is_object_dtype(series) or pd.api.types.is_categorical_dtype(series)

    if is_object:
        if n_unique == 2:
            out.update(suggested_role="boolean_like", confidence="high",
                       alternatives=["categorical_low_card"])
        elif n_rows >= 5 and n_unique == n_rows:
            out.update(suggested_role="id_like", confidence="high")
        elif 3 <= n_unique <= 30:
            out.update(suggested_role="categorical_low_card", confidence="high")
        elif n_unique > 30:
            out.update(suggested_role="categorical_high_card", confidence="high")
        else:
            out.update(suggested_role="categorical_low_card", confidence="medium")
        return out

    if is_numeric:
        clean = series.dropna()
        is_int_like = pd.api.types.is_integer_dtype(series) or (
            pd.api.types.is_float_dtype(series) and bool((clean % 1 == 0).all() if len(clean) else False)
        )
        try:
            vmin = float(clean.min()) if len(clean) else 0.0
            vmax = float(clean.max()) if len(clean) else 0.0
        except (TypeError, ValueError):
            vmin, vmax = 0.0, 0.0

        if is_int_like and n_rows >= 5 and n_unique == n_rows:
            out.update(suggested_role="id_like", confidence="high")
            return out

        if is_int_like and n_unique <= 30:
            out.update(
                suggested_role="categorical_low_card",
                confidence="low",
                alternatives=["numeric_metric", "time_axis"],
                reason=f"int dtype, n_unique={n_unique}, range {vmin:g}-{vmax:g}",
            )
            return out

        try:
            if vmin > 0 and vmax / max(vmin, 1e-9) >= 1000:
                out.update(suggested_role="numeric_metric", confidence="high")
                return out
        except Exception:
            pass

        out.update(suggested_role="numeric_metric", confidence="medium")
        return out

    if pd.api.types.is_bool_dtype(series):
        out.update(suggested_role="boolean_like", confidence="high")
    return out


# ─────────────────────────────────────────────────────────────────────────────
# 档1: list_workspace
# ─────────────────────────────────────────────────────────────────────────────

def _list_workspace_files(session_id: str) -> Dict[str, Any]:
    files_meta = workspace_manager.list_files(session_id)
    ws = workspace_manager.workspace_dir(session_id)
    enriched: List[Dict[str, Any]] = []
    for f in files_meta:
        name = f["name"]
        rows: Optional[int] = None
        n_cols: Optional[int] = None
        try:
            df = _load_table(ws / name)
            rows = int(len(df))
            n_cols = int(len(df.columns))
        except Exception:
            pass
        enriched.append({
            "name": name,
            "size_mb": f["size_mb"],
            "rows": rows,
            "n_cols": n_cols,
        })
    return {"files": enriched}


# ─────────────────────────────────────────────────────────────────────────────
# 档2: schema profile
# ─────────────────────────────────────────────────────────────────────────────

def _profile_schema(df: pd.DataFrame) -> Dict[str, Any]:
    n_rows = int(len(df))
    columns_info: List[Dict[str, Any]] = []
    for col in df.columns:
        s = df[col]
        col_entry: Dict[str, Any] = {
            "name": str(col),
            "dtype": str(s.dtype),
            "n_unique": int(s.nunique(dropna=True)),
            "missing_pct": round(float(s.isna().mean() * 100), 2),
        }
        # 数值列：附带 min/max/mean（不暴露分布，留给 deep）
        if pd.api.types.is_numeric_dtype(s) and not pd.api.types.is_bool_dtype(s):
            clean = s.dropna()
            if len(clean):
                try:
                    col_entry["stats"] = {
                        "min": _safe_value(clean.min()),
                        "max": _safe_value(clean.max()),
                        "mean": round(float(clean.mean()), 4),
                    }
                except Exception:
                    pass
        elif pd.api.types.is_object_dtype(s) or pd.api.types.is_categorical_dtype(s):
            try:
                vc = s.value_counts().head(5)
                col_entry["top_values"] = [
                    [_safe_value(k), int(v)] for k, v in vc.items()
                ]
            except Exception:
                pass

        col_entry.update(_suggest_role(s, n_rows))
        columns_info.append(col_entry)

    return {"rows": n_rows, "n_cols": int(len(df.columns)), "columns": columns_info}


# ─────────────────────────────────────────────────────────────────────────────
# 档3a: sample
# ─────────────────────────────────────────────────────────────────────────────

def _profile_sample(df: pd.DataFrame, columns: List[str], n: int) -> Dict[str, Any]:
    n = max(1, min(int(n or 5), 20))
    result: Dict[str, Any] = {}
    for col in columns:
        if col not in df.columns:
            result[col] = {"error": f"列 '{col}' 不存在"}
            continue
        try:
            values = df[col].head(n).tolist()
            result[col] = {"values": [_safe_value(v) for v in values]}
        except Exception as exc:
            result[col] = {"error": str(exc)}
    return result


# ─────────────────────────────────────────────────────────────────────────────
# 档3b: deep（数值列分布 + outlier + histogram）
# ─────────────────────────────────────────────────────────────────────────────

def _profile_deep(df: pd.DataFrame, columns: List[str]) -> Dict[str, Any]:
    result: Dict[str, Any] = {}
    for col in columns:
        if col not in df.columns:
            result[col] = {"error": f"列 '{col}' 不存在"}
            continue
        s = df[col]
        entry: Dict[str, Any] = {
            "dtype": str(s.dtype),
            "missing_pct": round(float(s.isna().mean() * 100), 2),
        }
        if pd.api.types.is_numeric_dtype(s) and not pd.api.types.is_bool_dtype(s):
            clean = s.dropna()
            if len(clean):
                try:
                    q = clean.quantile([0.1, 0.25, 0.5, 0.75, 0.9, 0.99]).to_dict()
                    stats = {
                        "min":  _safe_value(clean.min()),
                        "p10":  _safe_value(q.get(0.10)),
                        "p25":  _safe_value(q.get(0.25)),
                        "p50":  _safe_value(q.get(0.50)),
                        "p75":  _safe_value(q.get(0.75)),
                        "p90":  _safe_value(q.get(0.90)),
                        "p99":  _safe_value(q.get(0.99)),
                        "max":  _safe_value(clean.max()),
                        "mean": round(float(clean.mean()), 4),
                        "std":  round(float(clean.std()), 4) if len(clean) > 1 else 0.0,
                    }
                    entry["stats"] = stats

                    p25 = stats["p25"] or 0
                    p75 = stats["p75"] or 0
                    iqr = float(p75) - float(p25)
                    lo = float(p25) - 1.5 * iqr
                    hi = float(p75) + 1.5 * iqr
                    entry["outlier_count"] = int(((clean < lo) | (clean > hi)).sum())

                    try:
                        entry["skewness"] = round(float(clean.skew()), 3)
                    except Exception:
                        pass

                    counts, edges = np.histogram(clean, bins=10)
                    entry["histogram"] = {
                        "edges":  [round(float(e), 4) for e in edges],
                        "counts": [int(c) for c in counts],
                    }
                except Exception as exc:
                    entry["stats_error"] = str(exc)
        else:
            # 非数值列：deep 降级到 top values
            try:
                vc = s.value_counts().head(10)
                entry["top_values"] = [[_safe_value(k), int(v)] for k, v in vc.items()]
            except Exception:
                pass
        result[col] = entry
    return result


# ─────────────────────────────────────────────────────────────────────────────
# 统一入口
# ─────────────────────────────────────────────────────────────────────────────

def inspect(
    session_id: str,
    file: Optional[str] = None,
    columns: Optional[List[str]] = None,
    deep: bool = False,
    sample: Optional[int] = None,
) -> Dict[str, Any]:
    """
    inspect_data 工具的后端实现。

    返回值结构（顶层 'error' 表示失败）：
      - 档1：{"files": [...]}
      - 档2：{"file": ..., "rows": N, "n_cols": M, "columns": [...]}
      - 档3a：{"file": ..., "rows": N, <col>: {"values": [...]}, ...}
      - 档3b：{"file": ..., "rows": N, <col>: {"stats": ..., "histogram": ...}, ...}
    """
    ws = workspace_manager.workspace_dir(session_id)
    if not ws.exists():
        return {"error": "workspace 尚未初始化（请先上传文件）"}

    if not file:
        return _list_workspace_files(session_id)

    try:
        target = workspace_manager.resolve(session_id, file)
    except ValueError as exc:
        return {"error": str(exc)}

    if not target.is_file():
        available = [f["name"] for f in workspace_manager.list_files(session_id)]
        return {
            "error": f"文件 '{file}' 不在 workspace 中",
            "available_files": available,
        }

    try:
        df = _load_table(target)
    except Exception as exc:
        return {"error": f"无法读取 '{file}': {exc}"}

    cols_list = [c for c in (columns or []) if isinstance(c, str) and c.strip()]

    if cols_list and sample:
        return {"file": file, "rows": int(len(df)), **_profile_sample(df, cols_list, sample)}

    if cols_list and deep:
        return {"file": file, "rows": int(len(df)), **_profile_deep(df, cols_list)}

    if cols_list:
        subset = df[[c for c in cols_list if c in df.columns]]
        return {"file": file, **_profile_schema(subset)}

    return {"file": file, **_profile_schema(df)}
