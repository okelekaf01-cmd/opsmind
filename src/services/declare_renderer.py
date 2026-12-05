"""
host-side chart/table renderer，对应 declare_chart / declare_table 两个新工具。

LLM 把已聚合的 parquet/csv 文件写到 workspace 后，调用 declare_chart 让 host 端
（不进沙箱）直接渲染。链路：
  workspace parquet → 通用参数校验 → 列名校验 + Levenshtein 提示
  → InteractiveChartGenerator.create_<type> / 内置 table 函数
  → 写 HTML 到 charts_path → 返回 chart_item / table_item

错误路径（毫秒级）：参数错 / 列名错 / 必填漏 → 返回友好错误，让 LLM 自纠。
"""

from __future__ import annotations

import difflib
import html as _html
import logging
import os
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import pandas as pd

from src.services import workspace_manager
from src.utils.chat_assets import (
    build_asset_download_url,
    build_chart_asset_url,
    resolve_charts_dir,
)

logger = logging.getLogger(__name__)


# ─────────────────────────────────────────────────────────────────────────────
# 非列名字段集合（与 data_engine.py 现有约定保持一致）
# ─────────────────────────────────────────────────────────────────────────────

CHART_NON_COL_FIELDS = {
    "agg_func", "method", "left_label", "right_label",
    "sigma", "gridsize", "label", "title",
}
TABLE_NON_COL_FIELDS = {
    "agg_func", "agg_funcs", "method", "ascending", "top_n", "title",
}

# 列名/列名列表字段的惯例 key 后缀
_COL_KEY_SUFFIX = ("_col", "_cols")
# 列名列表的固定 key（少数图表的列数组不以 _cols 结尾）
_COL_LIST_KEYS = {"numeric_cols", "path_cols", "y_cols"}


# ─────────────────────────────────────────────────────────────────────────────
# 校验：必填 / one_of / 列存在性 + Levenshtein 提示
# ─────────────────────────────────────────────────────────────────────────────

def _is_blank(v: Any) -> bool:
    if v is None:
        return True
    if isinstance(v, str) and not v.strip():
        return True
    if isinstance(v, (list, dict, tuple, set)) and len(v) == 0:
        return True
    return False


def _suggest_column(name: str, candidates: List[str]) -> Optional[str]:
    if not candidates:
        return None
    hit = difflib.get_close_matches(str(name), candidates, n=1, cutoff=0.6)
    return hit[0] if hit else None


def _is_col_key(key: str) -> bool:
    return key in _COL_LIST_KEYS or key.endswith(_COL_KEY_SUFFIX)


def _validate_required(spec: Dict[str, Any], kwargs: Dict[str, Any]) -> List[str]:
    """检查 required 字段是否齐全；缺失时给出 desc 帮助 LLM 补全。"""
    errors: List[str] = []
    for fname, desc in (spec.get("required") or {}).items():
        if _is_blank(kwargs.get(fname)):
            errors.append(f"缺少必填参数 '{fname}': {desc}")
    return errors


def _validate_one_of(spec: Dict[str, Any], kwargs: Dict[str, Any]) -> List[str]:
    """处理 one_of 组：每组至少填一组完整字段。"""
    errors: List[str] = []
    for group in spec.get("one_of") or []:
        group_keys = [k for k in group.keys() if k != "note"]
        if not group_keys:
            continue
        if any(not _is_blank(kwargs.get(k)) for k in group_keys):
            continue
        note = group.get("note", "")
        errors.append(
            f"需要二选一参数组 {group_keys}（至少填一组）{note}".strip()
        )
    return errors


def _validate_columns(
    kwargs: Dict[str, Any],
    df_cols: List[str],
    data_file: str,
    skip_fields: set,
) -> List[str]:
    """对 kwargs 里所有列名值做存在性检查 + Levenshtein 建议。"""
    errors: List[str] = []
    cols_preview = df_cols[:20]
    suffix = "…" if len(df_cols) > 20 else ""
    for key, val in kwargs.items():
        if key in skip_fields:
            continue
        if not _is_col_key(key):
            continue
        names: List[str] = []
        if isinstance(val, str):
            names = [val]
        elif isinstance(val, list):
            names = [str(item) for item in val if isinstance(item, str)]
        for name in names:
            if name in df_cols:
                continue
            hint = _suggest_column(name, df_cols)
            msg = (
                f"列 '{name}' 在 {data_file} 中不存在。"
                f"可用列: {cols_preview}{suffix}"
            )
            if hint:
                msg += f"。你是不是想用 '{hint}'？"
            errors.append(msg)
    return errors


def validate_chart_params(
    chart_type: str,
    df_cols: List[str],
    kwargs: Dict[str, Any],
    data_file: str,
) -> List[str]:
    from src.services.interactive_charts import InteractiveChartGenerator
    spec = InteractiveChartGenerator.CHART_RENDER_SPEC.get(chart_type)
    if spec is None:
        return [
            f"未知图表类型 '{chart_type}'。"
            "请调用 lookup_chart_params 查看合法类型。"
        ]
    errors = _validate_required(spec, kwargs)
    errors += _validate_one_of(spec, kwargs)
    if errors:
        return errors
    errors += _validate_columns(kwargs, df_cols, data_file, CHART_NON_COL_FIELDS)
    return errors


def validate_table_params(
    table_type: str,
    df_cols: List[str],
    kwargs: Dict[str, Any],
    data_file: str,
) -> List[str]:
    from src.services.data_engine import DataAnalysisEngine
    spec = DataAnalysisEngine.TABLE_RENDER_SPEC.get(table_type)
    if spec is None:
        allowed = list(DataAnalysisEngine.TABLE_RENDER_SPEC.keys())
        return [f"未知表格类型 '{table_type}'。可用类型: {allowed}"]
    errors = _validate_required(spec, kwargs)
    if errors:
        return errors
    errors += _validate_columns(kwargs, df_cols, data_file, TABLE_NON_COL_FIELDS)
    return errors


# ─────────────────────────────────────────────────────────────────────────────
# DataFrame 加载（从 workspace）
# ─────────────────────────────────────────────────────────────────────────────

def _load_workspace_df(session_id: str, data_file: str) -> pd.DataFrame:
    """加载 workspace 中的数据文件。失败 raise FileNotFoundError / ValueError。"""
    abs_path = workspace_manager.resolve(session_id, data_file)
    if not abs_path.is_file():
        available = [f["name"] for f in workspace_manager.list_files(session_id)]
        raise FileNotFoundError(
            f"文件 '{data_file}' 不在 workspace 中。可用文件: {available}"
        )
    suffix = abs_path.suffix.lower()
    if suffix == ".csv":
        return pd.read_csv(abs_path)
    if suffix in {".parquet", ".pq"}:
        return pd.read_parquet(abs_path)
    if suffix in {".xlsx", ".xls"}:
        return pd.read_excel(abs_path)
    if suffix == ".tsv":
        return pd.read_csv(abs_path, sep="\t")
    raise ValueError(f"不支持的数据文件格式: {suffix}")


# ─────────────────────────────────────────────────────────────────────────────
# 渲染：chart
# ─────────────────────────────────────────────────────────────────────────────

def render_chart(
    *,
    session_id: str,
    data_file: str,
    chart_type: str,
    title: str,
    params: Dict[str, Any],
    ref_idx: int,
    charts_path: str,
) -> Dict[str, Any]:
    """
    渲染一个 chart。返回 chart_item dict；失败时返回 {"error": "..."}。
    成功时附带 ref/url/filename 等字段，供前端 response_blocks 渲染。
    """
    from src.services.interactive_charts import InteractiveChartGenerator

    try:
        df = _load_workspace_df(session_id, data_file)
    except (FileNotFoundError, ValueError) as exc:
        return {"error": str(exc)}

    return render_chart_dataframe(df, chart_type=chart_type, title=title, params=params,
                                  ref_idx=ref_idx, charts_path=charts_path)


def chart_figure(df: pd.DataFrame, *, chart_type: str, title: str, params: Dict[str, Any]):
    """Shared renderer core; caller owns authorization, data and artifact lifecycle."""
    from src.services.interactive_charts import InteractiveChartGenerator
    errors = validate_chart_params(chart_type,[str(c) for c in df.columns],params or {},"查询结果")
    if errors:
        raise ValueError("; ".join(errors))
    # Figure creation does not export files; avoid creating the legacy global
    # chart directory when the caller owns project-scoped artifact storage.
    generator = InteractiveChartGenerator(export_path=".")
    create_fn = getattr(generator,f"create_{chart_type}",None)
    if create_fn is None:
        raise ValueError(f"不支持的图表类型: {chart_type}")
    return create_fn(df,title=title,**(params or {}))


def render_chart_dataframe(df: pd.DataFrame, *, chart_type: str, title: str,
                           params: Dict[str, Any], ref_idx: int, charts_path: str):
    """Compatibility file adapter around the shared figure renderer."""
    from src.services.interactive_charts import InteractiveChartGenerator
    df_cols = [str(c) for c in df.columns]
    errors = validate_chart_params(chart_type, df_cols, params or {}, "查询结果")
    if errors:
        return {"error": "; ".join(errors)}

    charts_dir = resolve_charts_dir(charts_path)
    charts_dir.mkdir(parents=True, exist_ok=True)
    generator = InteractiveChartGenerator(export_path=str(charts_dir))

    create_fn = getattr(generator, f"create_{chart_type}", None)
    if create_fn is None:
        return {"error": f"InteractiveChartGenerator 未实现 chart_type '{chart_type}'"}

    try:
        fig = chart_figure(df, chart_type=chart_type, title=title, params=params)
    except Exception as exc:
        # 富化错误：附带合法参数清单
        spec = InteractiveChartGenerator.CHART_RENDER_SPEC.get(chart_type, {})
        legal_kwargs = sorted(set(
            list((spec.get("required") or {}).keys())
            + list((spec.get("optional") or {}).keys())
        ))
        return {
            "error": f"{type(exc).__name__}: {exc} | 合法参数: {legal_kwargs}"
        }

    stem = f"sandbox_{ref_idx}_{chart_type}"
    try:
        filepath = generator.export_chart(fig, stem, format="html")
    except Exception as exc:
        return {"error": f"图表导出失败: {exc}"}

    filename = os.path.basename(filepath)
    return {
        "ref": os.path.splitext(filename)[0],
        "chart_type": chart_type,
        "filename": filename,
        "url": build_chart_asset_url(filename),
        "download_url": build_asset_download_url(filename),
        "download_filename": filename,
        "type": "html",
        "title": title,
    }


# ─────────────────────────────────────────────────────────────────────────────
# 渲染：table
# 内联 8 种 table 创建逻辑，避免对 data_engine 实例的耦合
# ─────────────────────────────────────────────────────────────────────────────

def _build_table_df(table_type: str, df: pd.DataFrame, params: Dict[str, Any]) -> pd.DataFrame:
    """根据 table_type 构造结果 DataFrame。逻辑与 data_engine.create_table_* 一致。"""
    kw = params or {}
    if table_type == "basic_stats":
        return df[kw["value_cols"]].describe()
    if table_type == "crosstab":
        if kw.get("value_col"):
            return pd.crosstab(
                df[kw["row_col"]], df[kw["col_col"]],
                values=df[kw["value_col"]], aggfunc="sum",
            )
        return pd.crosstab(df[kw["row_col"]], df[kw["col_col"]])
    if table_type == "pivot":
        return df.pivot_table(
            index=kw["index_col"],
            columns=kw.get("columns_col"),
            values=kw["value_cols"],
            aggfunc=kw.get("agg_func", "mean"),
        )
    if table_type == "groupby":
        funcs = kw.get("agg_funcs") or ["sum", "mean", "count"]
        return df.groupby(kw["group_col"])[kw["value_cols"]].agg(funcs)
    if table_type == "sorted":
        return df.sort_values(
            by=kw["sort_col"],
            ascending=bool(kw.get("ascending", False)),
        ).head(int(kw.get("top_n", 20)))
    if table_type == "correlation":
        return df[kw["value_cols"]].corr(method=kw.get("method", "pearson"))
    if table_type == "comparison":
        return df[kw["value_cols"]].agg(["mean", "median", "std", "min", "max"])
    if table_type == "trend":
        result = df.sort_values(by=kw["time_col"]) if kw.get("time_col") else df
        cols = ([kw["time_col"]] if kw.get("time_col") else []) + list(kw["value_cols"])
        return result[cols].head(int(kw.get("top_n", 20)))
    raise ValueError(f"未实现 table_type '{table_type}'")


def render_table(
    *,
    session_id: str,
    data_file: str,
    table_type: str,
    title: str,
    params: Dict[str, Any],
    ref_idx: int,
    charts_path: str,
) -> Dict[str, Any]:
    try:
        df = _load_workspace_df(session_id, data_file)
    except (FileNotFoundError, ValueError) as exc:
        return {"error": str(exc)}

    df_cols = [str(c) for c in df.columns]
    errors = validate_table_params(table_type, df_cols, params or {}, data_file)
    if errors:
        return {"error": "; ".join(errors)}

    try:
        result_df = _build_table_df(table_type, df, params or {})
    except Exception as exc:
        return {"error": f"{type(exc).__name__}: {exc}"}

    charts_dir = resolve_charts_dir(charts_path)
    charts_dir.mkdir(parents=True, exist_ok=True)
    stem = f"sandbox_{ref_idx}_{table_type}"

    # 写 HTML（嵌入用）
    html_filename = f"{stem}.html"
    try:
        html = _df_to_html_table(result_df, title=title)
        (charts_dir / html_filename).write_text(html, encoding="utf-8")
    except Exception as exc:
        return {"error": f"HTML 写入失败: {exc}"}

    # 写 xlsx（下载用）— 失败不阻断主流程
    xlsx_filename = f"{stem}.xlsx"
    download_filename = html_filename
    try:
        result_df.to_excel(charts_dir / xlsx_filename, index=True)
        download_filename = xlsx_filename
    except Exception as exc:
        logger.warning("[declare_renderer] xlsx 导出失败 (table=%s): %s", table_type, exc)

    return {
        "ref": stem,
        "table_type": table_type,
        "filename": html_filename,
        "url": build_chart_asset_url(html_filename),
        "download_url": build_asset_download_url(download_filename),
        "download_filename": download_filename,
        "title": title,
    }


# ─────────────────────────────────────────────────────────────────────────────
# 表格 HTML 模板（与 agent._df_to_html_table 一致，独立避免循环引用）
# ─────────────────────────────────────────────────────────────────────────────

def _df_to_html_table(df: pd.DataFrame, title: str = "") -> str:
    # df 可能是 Series / 多级索引 DataFrame；统一转 DataFrame
    if not hasattr(df, "columns"):
        df = pd.DataFrame(df)

    # 多级索引 → reset
    try:
        if isinstance(df.index, pd.MultiIndex) or df.index.name is not None:
            df = df.reset_index()
    except Exception:
        pass

    header = [str(c) for c in df.columns.tolist()]

    def _fmt(v: Any) -> str:
        if isinstance(v, float):
            if v != v:  # NaN
                return ""
            return f"{v:,.2f}" if abs(v) >= 0.01 or v == 0 else f"{v:.4f}"
        return _html.escape(str(v))

    rows_html = "".join(
        "<tr>" + "".join(f"<td>{_fmt(cell)}</td>" for cell in row) + "</tr>"
        for row in df.itertuples(index=False)
    )
    title_html = f"<h3>{_html.escape(title)}</h3>" if title else ""
    head_html = "".join(f"<th>{_html.escape(h)}</th>" for h in header)
    return f"""<!DOCTYPE html>
<html><head><meta charset="utf-8"><style>
body{{font-family:-apple-system,Arial,sans-serif;margin:16px;background:#fff}}
h3{{color:#2563EB;margin:0 0 8px;font-size:14px;font-weight:600}}
table{{border-collapse:collapse;width:100%;font-size:13px}}
th{{background:#2563EB;color:#fff;padding:8px 12px;text-align:left;font-weight:500}}
td{{padding:6px 12px;border-bottom:1px solid #e5e7eb;color:#374151}}
tr:nth-child(even){{background:#f9fafb}}
tr:hover{{background:#eff6ff}}
</style></head><body>
{title_html}
<table><thead><tr>{head_html}</tr></thead>
<tbody>{rows_html}</tbody></table>
</body></html>"""


# ─────────────────────────────────────────────────────────────────────────────
# stderr 路径替换（边界：host 拿到 sandbox 返回后，给 LLM 之前调用一次）
# ─────────────────────────────────────────────────────────────────────────────

def scrub_stderr(text: str, session_id: Optional[str] = None) -> str:
    """剥离容器内部路径，给 LLM 看更干净的相对路径 traceback。"""
    if not text:
        return ""
    out = text
    if session_id:
        out = out.replace(f"/sandbox/jobs/{session_id}/workspace/", "")
    out = out.replace("/sandbox/jobs/", "")
    out = out.replace("/workspace/", "")
    return out
