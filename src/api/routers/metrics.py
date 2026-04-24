"""
Metric Registry CRUD 路由。

端点清单：
  POST   /api/metrics              ← 新建指标/枚举/规则
  GET    /api/metrics              ← 列表 + 关键词搜索
  GET    /api/metrics/{metric_id}  ← 单条详情
  PATCH  /api/metrics/{metric_id}  ← 编辑
  DELETE /api/metrics/{metric_id}  ← 删除
"""
from __future__ import annotations

import json
import logging
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel

from src.api.dependencies import get_current_user

logger = logging.getLogger(__name__)
router = APIRouter()


# ── 请求/响应模型 ──────────────────────────────────────────────────────────────

class MetricCreateRequest(BaseModel):
    doc_type: str                      # "metric" | "enum" | "rule"
    name: str                          # 唯一标识键（指标名 / 字段名 / 规则名）
    display: Optional[str] = None      # metric 用
    formula: Optional[str] = None      # metric 用
    tags: Optional[List[str]] = None   # metric 用
    values: Optional[Dict[str, str]] = None   # enum 用
    condition: Optional[str] = None    # rule 用
    description: Optional[str] = None # rule 用


class MetricResponse(BaseModel):
    id: str
    doc_type: str
    name: str
    document: str
    metadata: Dict[str, Any]
    usage_count_30d: int = 0


# ── 内部工具 ──────────────────────────────────────────────────────────────────

def _build_doc_and_meta(req: MetricCreateRequest) -> tuple[str, str, Dict[str, Any]]:
    """根据请求类型生成 Chroma 文档文本、ID 和元数据。"""
    dt = req.doc_type
    if dt == "metric":
        name = req.name
        display = req.display or ""
        formula = req.formula or ""
        tags = req.tags or []
        text = f"指标：{name}（{display}）\n口径：{formula}"
        if tags:
            text += f"\n标签：{'、'.join(tags)}"
        doc_id = f"metric_{name}"
        meta = {
            "doc_type": "metric",
            "metric_name": name,
            "display_name": display,
            "formula": formula,
            "collection_type": "user",
        }
    elif dt == "enum":
        field = req.name
        values = req.values or {}
        mapping_text = "、".join(f"{k}={v}" for k, v in values.items())
        text = f"字段枚举：{field}\n枚举映射：{mapping_text}"
        doc_id = f"enum_{field}"
        meta = {
            "doc_type": "enum",
            "field_name": field,
            "enum_map": json.dumps(values, ensure_ascii=False),
            "collection_type": "user",
        }
    elif dt == "rule":
        rule_name = req.name
        condition = req.condition or ""
        desc = req.description or ""
        text = f"业务规则：{rule_name}\nSQL 条件：{condition}"
        if desc:
            text += f"\n说明：{desc}"
        doc_id = f"rule_{rule_name}"
        meta = {
            "doc_type": "rule",
            "rule_name": rule_name,
            "condition": condition,
            "collection_type": "user",
        }
    else:
        raise HTTPException(status_code=422, detail=f"不支持的 doc_type: {dt}")
    return text, doc_id, meta


def _usage_count(metric_name: str) -> int:
    """查询最近 30 天引用该指标的 evidence_created 事件数。"""
    try:
        from src.services.evidence_pack import EvidencePack
        events = EvidencePack.list_events(event_type="evidence_created", limit=1000)
        count = 0
        for ev in events:
            meta_raw = ev.get("metadata") or ""
            if isinstance(meta_raw, dict):
                meta_str = json.dumps(meta_raw)
            else:
                meta_str = str(meta_raw)
            if metric_name in meta_str:
                count += 1
        return count
    except Exception:
        return 0


def _format(record: Dict[str, Any], with_usage: bool = False) -> MetricResponse:
    meta = record.get("metadata") or {}
    doc_type = meta.get("doc_type", "")
    name = meta.get("metric_name") or meta.get("field_name") or meta.get("rule_name") or record["id"]
    usage = _usage_count(name) if with_usage else 0
    return MetricResponse(
        id=record["id"],
        doc_type=doc_type,
        name=name,
        document=record.get("document", ""),
        metadata=meta,
        usage_count_30d=usage,
    )


# ── 路由 ──────────────────────────────────────────────────────────────────────

@router.post("/metrics", response_model=MetricResponse, status_code=201)
def create_metric(
    body: MetricCreateRequest,
    current_user=Depends(get_current_user),
):
    from src.services.metric_registry import _get_engine
    text, doc_id, meta = _build_doc_and_meta(body)
    try:
        engine = _get_engine()
        embedding = engine._embed(text)
        engine.collection.upsert(
            documents=[text],
            ids=[doc_id],
            metadatas=[meta],
            embeddings=[embedding],
        )
    except Exception as exc:
        logger.error("[metrics] create failed: %s", exc)
        raise HTTPException(status_code=500, detail=f"写入失败: {exc}")
    return _format({"id": doc_id, "document": text, "metadata": meta})


@router.get("/metrics", response_model=List[MetricResponse])
def list_metrics(
    q: Optional[str] = None,
    doc_type: Optional[str] = None,
    current_user=Depends(get_current_user),
):
    from src.services.metric_registry import list_all, search
    if q:
        records = search(q, doc_type=doc_type, top_k=50)
    else:
        records = list_all(doc_type=doc_type)
    return [_format(r) for r in records]


@router.get("/metrics/{metric_id}", response_model=MetricResponse)
def get_metric(
    metric_id: str,
    current_user=Depends(get_current_user),
):
    from src.services.metric_registry import get_by_id
    record = get_by_id(metric_id)
    if record is None:
        raise HTTPException(status_code=404, detail="指标不存在")
    return _format(record, with_usage=True)


@router.patch("/metrics/{metric_id}", response_model=MetricResponse)
def update_metric(
    metric_id: str,
    body: MetricCreateRequest,
    current_user=Depends(get_current_user),
):
    from src.services.metric_registry import get_by_id, _get_engine
    if get_by_id(metric_id) is None:
        raise HTTPException(status_code=404, detail="指标不存在")
    text, doc_id, meta = _build_doc_and_meta(body)
    if doc_id != metric_id:
        # name 变更 → 删除旧 ID，插入新 ID
        from src.services.metric_registry import delete_by_id
        delete_by_id(metric_id)
    try:
        engine = _get_engine()
        embedding = engine._embed(text)
        engine.collection.upsert(
            documents=[text],
            ids=[doc_id],
            metadatas=[meta],
            embeddings=[embedding],
        )
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"更新失败: {exc}")
    return _format({"id": doc_id, "document": text, "metadata": meta})


@router.delete("/metrics/{metric_id}", status_code=204)
def delete_metric(
    metric_id: str,
    current_user=Depends(get_current_user),
):
    from src.services.metric_registry import delete_by_id, get_by_id
    if get_by_id(metric_id) is None:
        raise HTTPException(status_code=404, detail="指标不存在")
    delete_by_id(metric_id)
