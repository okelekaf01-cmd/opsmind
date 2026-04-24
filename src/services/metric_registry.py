"""
Metric Registry — 数仓语义层。

三层结构（均写入 Chroma，doc_type 元数据区分）：
  metric  — 指标语义层：指标名 → 中文释义 + 口径公式
  enum    — 枚举值字典：字段名 → 值 → 含义映射
  rule    — 业务规则层：复合过滤条件语义化

核心函数：
  enrich_schema_context(skeleton)  — 接收 A 的 SchemaInspector.build_context() 输出，
                                     从 Chroma 补充语义字段后返回增强版 skeleton。
"""

from __future__ import annotations

import json
import logging
from typing import Any, Dict, List, Optional

logger = logging.getLogger(__name__)

# ─────────────────────────────────────────────────────────────────────────────
# Chroma 集合名（与主知识库隔离）
# ─────────────────────────────────────────────────────────────────────────────
METRIC_COLLECTION = "metric_registry"

# Chroma cosine distance 阈值：超过此值视为无相关文档
_DISTANCE_THRESHOLD = 0.55


def _get_engine():
    """延迟导入，避免循环依赖。"""
    from src.services.chroma_engine import ChromaKBEngine
    return ChromaKBEngine(collection_name=METRIC_COLLECTION)


# ─────────────────────────────────────────────────────────────────────────────
# 灌入工具
# ─────────────────────────────────────────────────────────────────────────────

class MetricIngestor:
    """将三层语义文档写入 Metric Registry Chroma 集合。"""

    def __init__(self):
        self._engine = _get_engine()

    def ingest_metrics(self, metrics: List[Dict[str, Any]]) -> int:
        """
        批量写入指标语义层。

        参数格式：
          [{"name": "mj_profit", "display": "卖家利润",
            "formula": "GMV - 退款 - 佣金", "tags": ["利润", "卖家"]}]
        """
        docs, ids, metas = [], [], []
        for m in metrics:
            name = m["name"]
            display = m.get("display", "")
            formula = m.get("formula", "")
            tags = m.get("tags", [])
            text = f"指标：{name}（{display}）\n口径：{formula}"
            if tags:
                text += f"\n标签：{'、'.join(tags)}"
            doc_id = f"metric_{name}"
            docs.append(text)
            ids.append(doc_id)
            metas.append({
                "doc_type": "metric",
                "metric_name": name,
                "display_name": display,
                "formula": formula,
                "collection_type": "system",
            })
        return self._upsert(docs, ids, metas)

    def ingest_enums(self, enums: List[Dict[str, Any]]) -> int:
        """
        批量写入枚举值字典。

        参数格式：
          [{"field": "order_status", "values": {"1": "待付款", "4": "已完成"}}]
        """
        docs, ids, metas = [], [], []
        for e in enums:
            field = e["field"]
            values = e.get("values", {})
            mapping_text = "、".join(f"{k}={v}" for k, v in values.items())
            text = f"字段枚举：{field}\n枚举映射：{mapping_text}"
            doc_id = f"enum_{field}"
            docs.append(text)
            ids.append(doc_id)
            metas.append({
                "doc_type": "enum",
                "field_name": field,
                "enum_map": json.dumps(values, ensure_ascii=False),
                "collection_type": "system",
            })
        return self._upsert(docs, ids, metas)

    def ingest_rules(self, rules: List[Dict[str, Any]]) -> int:
        """
        批量写入业务规则层。

        参数格式：
          [{"name": "华东区有效利润", "condition": "status=4 AND is_deleted=0",
            "description": "仅统计已完成且未删除订单"}]
        """
        docs, ids, metas = [], [], []
        for r in rules:
            name = r["name"]
            condition = r.get("condition", "")
            description = r.get("description", "")
            text = f"业务规则：{name}\nSQL 条件：{condition}"
            if description:
                text += f"\n说明：{description}"
            doc_id = f"rule_{name}"
            docs.append(text)
            ids.append(doc_id)
            metas.append({
                "doc_type": "rule",
                "rule_name": name,
                "condition": condition,
                "collection_type": "system",
            })
        return self._upsert(docs, ids, metas)

    def _upsert(self, docs: List[str], ids: List[str], metas: List[Dict]) -> int:
        if not docs:
            return 0
        try:
            embeddings = [self._engine._embed(d) for d in docs]
            self._engine.collection.upsert(
                documents=docs,
                ids=ids,
                metadatas=metas,
                embeddings=embeddings,
            )
            logger.info("[MetricIngestor] upserted %d docs", len(docs))
            return len(docs)
        except Exception as exc:
            logger.error("[MetricIngestor] upsert failed: %s", exc)
            raise


# ─────────────────────────────────────────────────────────────────────────────
# 语义检索
# ─────────────────────────────────────────────────────────────────────────────

def _query_metric_registry(
    query: str,
    doc_type: Optional[str] = None,
    top_k: int = 3,
) -> List[Dict[str, Any]]:
    """从 Metric Registry 检索，返回 [{document, metadata, distance}]。"""
    try:
        engine = _get_engine()
        if engine.collection.count() == 0:
            return []
        embedding = engine._embed(query)
        where: Optional[Dict] = {"doc_type": {"$eq": doc_type}} if doc_type else None
        kwargs: Dict[str, Any] = {
            "query_embeddings": [embedding],
            "n_results": min(top_k, engine.collection.count()),
            "include": ["documents", "metadatas", "distances"],
        }
        if where:
            kwargs["where"] = where
        results = engine.collection.query(**kwargs)
        docs = results.get("documents", [[]])[0]
        metas = results.get("metadatas", [[]])[0]
        dists = results.get("distances", [[]])[0]
        return [
            {"document": d, "metadata": m, "distance": dist}
            for d, m, dist in zip(docs, metas, dists)
            if dist <= _DISTANCE_THRESHOLD
        ]
    except Exception as exc:
        logger.warning("[MetricRegistry] query failed: %s", exc)
        return []


def lookup_metric(name: str) -> Optional[Dict[str, Any]]:
    """精确或模糊查找指标定义，返回 {display_name, formula} 或 None。"""
    hits = _query_metric_registry(f"指标 {name}", doc_type="metric", top_k=1)
    if not hits:
        return None
    meta = hits[0]["metadata"]
    return {
        "display_name": meta.get("display_name", ""),
        "formula": meta.get("formula", ""),
    }


def lookup_enum(field_name: str) -> Optional[Dict[str, str]]:
    """查找字段的枚举映射表，返回 {"1": "待付款", ...} 或 None。"""
    hits = _query_metric_registry(f"字段枚举 {field_name}", doc_type="enum", top_k=1)
    if not hits:
        return None
    raw = hits[0]["metadata"].get("enum_map", "")
    try:
        return json.loads(raw) if raw else None
    except (json.JSONDecodeError, TypeError):
        return None


# ─────────────────────────────────────────────────────────────────────────────
# enrich_schema_context — B 提供给 Agent 层的核心接口
# ─────────────────────────────────────────────────────────────────────────────

def list_all(doc_type: Optional[str] = None) -> List[Dict[str, Any]]:
    """列出所有 Metric Registry 记录，可按 doc_type 过滤。"""
    try:
        engine = _get_engine()
        where: Optional[Dict] = {"doc_type": {"$eq": doc_type}} if doc_type else None
        kwargs: Dict[str, Any] = {"include": ["documents", "metadatas"]}
        if where:
            kwargs["where"] = where
        result = engine.collection.get(**kwargs)
        ids = result.get("ids", [])
        docs = result.get("documents") or [""] * len(ids)
        metas = result.get("metadatas") or [{}] * len(ids)
        return [
            {"id": i, "document": d, "metadata": m}
            for i, d, m in zip(ids, docs, metas)
        ]
    except Exception as exc:
        logger.warning("[MetricRegistry] list_all failed: %s", exc)
        return []


def get_by_id(doc_id: str) -> Optional[Dict[str, Any]]:
    """按 ID 精确获取单条记录。"""
    try:
        engine = _get_engine()
        result = engine.collection.get(ids=[doc_id], include=["documents", "metadatas"])
        ids = result.get("ids", [])
        if not ids:
            return None
        return {
            "id": ids[0],
            "document": (result.get("documents") or [""])[0],
            "metadata": (result.get("metadatas") or [{}])[0],
        }
    except Exception as exc:
        logger.warning("[MetricRegistry] get_by_id failed: %s", exc)
        return None


def delete_by_id(doc_id: str) -> bool:
    """删除单条记录，返回是否成功。"""
    try:
        engine = _get_engine()
        engine.collection.delete(ids=[doc_id])
        logger.info("[MetricRegistry] deleted %s", doc_id)
        return True
    except Exception as exc:
        logger.warning("[MetricRegistry] delete_by_id failed: %s", exc)
        return False


def search(query: str, doc_type: Optional[str] = None, top_k: int = 20) -> List[Dict[str, Any]]:
    """关键词语义搜索，返回 [{id, document, metadata, distance}]。"""
    try:
        engine = _get_engine()
        if engine.collection.count() == 0:
            return []
        embedding = engine._embed(query)
        where: Optional[Dict] = {"doc_type": {"$eq": doc_type}} if doc_type else None
        kwargs: Dict[str, Any] = {
            "query_embeddings": [embedding],
            "n_results": min(top_k, engine.collection.count()),
            "include": ["documents", "metadatas", "distances"],
        }
        if where:
            kwargs["where"] = where
        results = engine.collection.query(**kwargs)
        ids = results.get("ids", [[]])[0]
        docs = results.get("documents", [[]])[0]
        metas = results.get("metadatas", [[]])[0]
        dists = results.get("distances", [[]])[0]
        return [
            {"id": i, "document": d, "metadata": m, "distance": dist}
            for i, d, m, dist in zip(ids, docs, metas, dists)
        ]
    except Exception as exc:
        logger.warning("[MetricRegistry] search failed: %s", exc)
        return []


# ─────────────────────────────────────────────────────────────────────────────
# enrich_schema_context — B 提供给 Agent 层的核心接口
# ─────────────────────────────────────────────────────────────────────────────

def enrich_schema_context(skeleton: Dict[str, Any]) -> Dict[str, Any]:
    """
    接收 A 的 SchemaInspector.build_context() 输出，从 Metric Registry 补充语义字段。

    输入格式（A 的骨架）：
      {
        "dialect": "mysql",
        "database": "mydb",
        "tables": [
          {"table": "dw_trd_ord_di", "columns": [
            {"name": "mj_profit", "type": "DECIMAL", "comment": "..."}
          ]}
        ]
      }

    输出：在每个 column 上补充：
      - business_name: 中文名称
      - business_formula: 口径公式（指标层）
      - enum_map: {"1": "待付款", ...}（枚举层）
    """
    import copy
    enriched = copy.deepcopy(skeleton)

    for table_info in enriched.get("tables", []):
        for col in table_info.get("columns", []):
            col_name: str = col.get("name", "")
            if not col_name:
                continue

            # 1. 尝试从指标层补充 business_name / business_formula
            metric = lookup_metric(col_name)
            if metric:
                col.setdefault("business_name", metric["display_name"])
                if metric["formula"]:
                    col.setdefault("business_formula", metric["formula"])
            elif col.get("comment"):
                # 没有 Metric Registry 记录时，退化到 DB comment
                col.setdefault("business_name", col["comment"])

            # 2. 尝试从枚举层补充 enum_map
            enum_map = lookup_enum(col_name)
            if enum_map:
                col.setdefault("enum_map", enum_map)

    return enriched
