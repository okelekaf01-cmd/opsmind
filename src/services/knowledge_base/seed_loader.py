"""查询经验种子库加载器 —— 周期 2 末交付，周期 3 ExperienceStore 落地后调用。

职责：
  - 把 data/seed_experiences.json 解析为 ExperienceCase 列表
  - 不主动写入任何 store —— 周期 3 ExperienceStore 实现 upsert 后由调用方批量入库
  - 提供格式校验（必填字段缺失即抛错），避免脏 seed 进入流水线

约束：
  - 不假设具体数据集；seed 内容本身用占位符（<fact_table> 等），运行期不该被原样
    拼到 SQL 里——LLM 只把这些 case 当 few-shot 范例参考
  - 用 stdlib json 解析，不引入额外依赖
"""
from __future__ import annotations

import json
import logging
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

from .experience_store import ExperienceCase

logger = logging.getLogger(__name__)


_DEFAULT_SEED_PATH = Path("data/seed_experiences.json")
_REQUIRED_FIELDS = ("case_id", "scenario", "natural_query", "sql")


def load_seed_experiences(
    seed_path: Optional[Path | str] = None,
) -> List[ExperienceCase]:
    """读取 json 并返回 ExperienceCase 列表。

    Args:
      seed_path: json 文件路径；默认 data/seed_experiences.json

    Raises:
      FileNotFoundError: 文件不存在
      ValueError: json 格式不合法 / 必填字段缺失
    """
    p = Path(seed_path) if seed_path else _DEFAULT_SEED_PATH
    if not p.exists():
        raise FileNotFoundError(f"seed 文件不存在: {p}")

    with p.open("r", encoding="utf-8") as f:
        raw = json.load(f)

    if not isinstance(raw, dict) or "cases" not in raw:
        raise ValueError(f"seed json 顶层必须是含 cases 字段的对象: {p}")
    cases_raw = raw.get("cases") or []
    if not isinstance(cases_raw, list):
        raise ValueError(f"seed json cases 必须是列表: {p}")

    now_iso = datetime.now(timezone.utc).isoformat(timespec="seconds")
    out: List[ExperienceCase] = []
    for idx, item in enumerate(cases_raw):
        if not isinstance(item, dict):
            raise ValueError(f"seed json cases[{idx}] 必须是对象")
        for field in _REQUIRED_FIELDS:
            if not item.get(field):
                raise ValueError(f"seed json cases[{idx}] 缺少必填字段: {field}")
        out.append(_to_case(item, default_created_at=now_iso))
    logger.info("[seed_loader] loaded %d experience cases from %s", len(out), p)
    return out


def _to_case(item: Dict[str, Any], *, default_created_at: str) -> ExperienceCase:
    join_path = item.get("join_path") or []
    if not isinstance(join_path, list):
        raise ValueError(f"case {item.get('case_id')} 的 join_path 必须是列表")

    pitfalls = item.get("pitfalls_observed") or []
    if not isinstance(pitfalls, list):
        raise ValueError(f"case {item.get('case_id')} 的 pitfalls_observed 必须是列表")

    tables_used = item.get("tables_used") or []
    if not isinstance(tables_used, list):
        raise ValueError(f"case {item.get('case_id')} 的 tables_used 必须是列表")

    return ExperienceCase(
        case_id=str(item["case_id"]),
        scenario=str(item["scenario"]),
        natural_query=str(item["natural_query"]),
        sql=str(item["sql"]),
        tables_used=[str(t) for t in tables_used],
        join_path=[dict(j) for j in join_path if isinstance(j, dict)],
        status=str(item.get("status") or "verified"),
        pitfalls_observed=[str(p) for p in pitfalls],
        created_at=str(item.get("created_at") or default_created_at),
        notes=str(item.get("notes") or ""),
    )
