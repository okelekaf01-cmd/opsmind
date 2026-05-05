"""
Health & 可观测性路由（PRD 4.29 阶段 D · Sub-D1 + Sub-D3）

GET /api/health/grounding         Grounding Rate 仪表盘聚合数据
GET /api/health/sanity-coverage   Sanity Coverage 仪表盘聚合数据
"""
from __future__ import annotations

from typing import Optional

from fastapi import APIRouter, Depends, Query

from src.api.dependencies import get_current_user
from src.services import grounding_metrics

router = APIRouter()


@router.get("/health/grounding")
def get_grounding_health(
    window_days: int = Query(7, ge=1, le=90),
    dataspace_id: Optional[str] = None,
    source: str = Query("live", pattern="^(live|canary)$"),
    _user=Depends(get_current_user),
):
    """聚合 Grounding Rate 指标。

    阈值告警在响应字段 alert_level：
      - "ok"       Grounding Rate ≥ 95%
      - "warn"     85% ≤ GR < 95%
      - "critical" GR < 85%（自动收集失败 case 入 review queue 由 Sub-D1 后续接通）
    """
    summary = grounding_metrics.get_grounding_summary(
        window_days=window_days,
        dataspace_id=dataspace_id,
        source=source,
    )
    return summary.to_dict()


@router.get("/health/sanity-coverage")
def get_sanity_coverage(
    window_days: int = Query(7, ge=1, le=90),
    _user=Depends(get_current_user),
):
    """聚合 Sanity rule 触发情况。

    suspected_dead=True 的 rule 表示窗口期内真实流量 + 金丝雀都 0 触发，
    可能已死代码化，需人工核查 rule 是否仍有效。
    """
    rows = grounding_metrics.get_sanity_coverage(window_days=window_days)
    return {
        "window_days": window_days,
        "rules": [r.to_dict() for r in rows],
    }
