"""
Chroma 本地知识库引擎
基于 Chroma 向量数据库 + Embedding + DeepSeek Chat 实现本地 RAG。
"""

from __future__ import annotations

import json
import logging
import os
import sqlite3
from typing import Any, Dict, List, Optional

from dotenv import load_dotenv
from openai import OpenAI

from src.utils.llm_timeouts import LLM_TIMEOUT_SECONDS

load_dotenv()

logger = logging.getLogger(__name__)

DEFAULT_COLLECTION_PRIORITY = ["system", "enterprise"]
COLLECTION_PRIORITY_PENALTY = 0.06


def build_collection_config_json(space: str = "cosine") -> str:
    """构造兼容 chromadb 0.6.x 的 typed collection config JSON。"""
    from chromadb.api.configuration import (
        CollectionConfigurationInternal,
        ConfigurationParameter,
        HNSWConfigurationInternal,
    )

    hnsw_config = HNSWConfigurationInternal.from_legacy_params({
        "hnsw:space": space or "cosine"
    })
    collection_config = CollectionConfigurationInternal(
        parameters=[
            ConfigurationParameter(
                name="hnsw_configuration",
                value=hnsw_config,
            )
        ]
    )
    return collection_config.to_json_str()


def _needs_collection_config_repair(config_json_str: Optional[str]) -> bool:
    if not config_json_str or not config_json_str.strip():
        return True
    try:
        data = json.loads(config_json_str)
    except json.JSONDecodeError:
        return True
    return not isinstance(data, dict) or data.get("_type") != "CollectionConfigurationInternal"


def repair_legacy_chroma_configs(persist_path: str) -> int:
    """
    修复旧版 Chroma 持久化里缺失 `_type` 的 collection config。
    """
    sqlite_path = os.path.join(persist_path, "chroma.sqlite3")
    if not os.path.exists(sqlite_path):
        return 0

    conn = sqlite3.connect(sqlite_path)
    repaired = 0
    try:
        cur = conn.cursor()
        tables = {
            row[0] for row in cur.execute(
                "SELECT name FROM sqlite_master WHERE type='table'"
            ).fetchall()
        }
        if "collections" not in tables:
            return 0

        collection_columns = {
            row[1] for row in cur.execute("PRAGMA table_info(collections)").fetchall()
        }
        if not {"id", "config_json_str"}.issubset(collection_columns):
            return 0

        has_metadata_table = "collection_metadata" in tables
        rows = cur.execute("SELECT id, config_json_str FROM collections").fetchall()

        for collection_id, config_json_str in rows:
            if not _needs_collection_config_repair(config_json_str):
                continue

            space = "cosine"
            if has_metadata_table:
                metadata_row = cur.execute(
                    """
                    SELECT str_value
                    FROM collection_metadata
                    WHERE collection_id = ? AND key = 'hnsw:space'
                    """,
                    (collection_id,),
                ).fetchone()
                if metadata_row and metadata_row[0]:
                    space = metadata_row[0]

            cur.execute(
                "UPDATE collections SET config_json_str = ? WHERE id = ?",
                (build_collection_config_json(space), collection_id),
            )
            repaired += 1

        if repaired:
            conn.commit()
            logger.warning("检测到并修复了 %s 个旧版 Chroma collection 配置", repaired)
        return repaired
    finally:
        conn.close()


class ChromaKBEngine:
    """
    本地 RAG 引擎（Chroma + Embedding + DeepSeek Chat）
    """

    def __init__(
        self,
        persist_path: Optional[str] = None,
        collection_name: str = "opsmind_kb",
        embedding_mode: str = "local",
        embedding_model: Optional[str] = None,
        chat_model: Optional[str] = None,
    ):
        import chromadb

        self.persist_path = persist_path or os.getenv("CHROMA_PERSIST_PATH", "./data/chroma_db")
        self.embedding_mode = embedding_mode
        if chat_model is None:
            from src.utils.model_config import ModelRole, get_role_config, ModelPreset
            chat_model = get_role_config(ModelRole.SYNTHESIS, ModelPreset.FAST).model
        self.chat_model = chat_model
        self.collection_name = f"{collection_name}_{embedding_mode}"

        self.llm_client = OpenAI(
            api_key=os.getenv("DEEPSEEK_API_KEY"),
            base_url=os.getenv("DEEPSEEK_API_BASE"),
        )

        if embedding_mode == "local":
            from chromadb.utils.embedding_functions import DefaultEmbeddingFunction

            self.embedding_model = "chroma-onnx-all-MiniLM-L6-v2"
            self._local_ef = DefaultEmbeddingFunction()
            self._st_model = None
            self._embed_client = None
            logger.info("本地 ONNX Embedding 初始化完成（ChromaDB DefaultEmbeddingFunction）")
        else:
            self.embedding_model = embedding_model or os.getenv(
                "DEEPSEEK_EMBEDDING_MODEL", "text-embedding-v3"
            )
            self._st_model = None
            embed_key = os.getenv("EMBEDDING_API_KEY") or os.getenv("DEEPSEEK_API_KEY")
            embed_base = os.getenv("EMBEDDING_API_BASE") or os.getenv("DEEPSEEK_API_BASE")
            self._embed_client = OpenAI(api_key=embed_key, base_url=embed_base)

        os.makedirs(self.persist_path, exist_ok=True)
        repair_legacy_chroma_configs(self.persist_path)
        self.chroma_client = chromadb.PersistentClient(path=self.persist_path)
        self.collection = self.chroma_client.get_or_create_collection(
            name=self.collection_name,
            metadata={"hnsw:space": "cosine"},
        )

        logger.info(
            "ChromaKBEngine 初始化完成，路径: %s，集合: %s，模式: %s，已有文档块: %s",
            self.persist_path,
            self.collection_name,
            embedding_mode,
            self.collection.count(),
        )

    def _rewrite_query(self, query: str) -> str:
        """将口语化问题改写为更适合制度/规则检索的短查询。"""
        try:
            response = self.llm_client.chat.completions.create(
                model=self.chat_model,
                messages=[
                    {
                        "role": "system",
                        "content": (
                            "你是企业知识库检索改写助手。"
                            "请把用户口语化问题改写成适合制度、规则、流程文档检索的短查询，"
                            "补充可能相关的业务主题、阈值、处罚、审批、条件等关键词。"
                            "只输出改写后的查询，不要解释。"
                        ),
                    },
                    {"role": "user", "content": query},
                ],
                temperature=0.1,
                max_tokens=60,
                timeout=LLM_TIMEOUT_SECONDS,
            )
            rewritten = (response.choices[0].message.content or "").strip().strip("\"")
            return rewritten or query
        except Exception as exc:
            logger.warning("Chroma 查询改写失败，回退原始 query: %s", exc)
            return query

    # ─────────────────────────────────────────────────────────────────────────
    # 核心接口
    # ─────────────────────────────────────────────────────────────────────────

    def ask_knowledge_base(
        self,
        query: str,
        knowledge_base_id: Optional[str] = None,
        top_k: int = 5,
        metadata_filters: Optional[Dict[str, Any]] = None,
        collection_priority: Optional[List[str]] = None,
    ) -> Dict[str, Any]:
        """
        向知识库提问，返回统一的知识库响应结构。
        """
        del knowledge_base_id  # 兼容保留参数

        try:
            logger.info("Chroma 知识库查询: %s", query)

            if self.collection.count() == 0:
                return {
                    "status": "success",
                    "query": query,
                    "answer": "知识库中暂无文档，请先通过侧边栏上传文档后再查询。",
                    "sources": [],
                }

            normalized_filters = dict(metadata_filters or {})
            viewer_user_id = str(normalized_filters.pop("uploaded_by", "") or "").strip()
            where_filter = self._build_where_filter(normalized_filters)
            priority_order = collection_priority or DEFAULT_COLLECTION_PRIORITY

            def _search(search_query: str):
                query_embedding = self._embed(search_query)
                n_results = min(max(top_k * 3, top_k), self.collection.count())

                def _query_with_filter(where: Optional[Dict[str, Any]]) -> tuple[List[str], List[Dict[str, Any]], List[float]]:
                    query_kwargs: Dict[str, Any] = {
                        "query_embeddings": [query_embedding],
                        "n_results": n_results,
                        "include": ["documents", "metadatas", "distances"],
                    }
                    if where:
                        query_kwargs["where"] = where
                    results = self.collection.query(**query_kwargs)
                    return (
                        results.get("documents", [[]])[0],
                        results.get("metadatas", [[]])[0],
                        results.get("distances", [[]])[0],
                    )

                docs: List[str] = []
                metas: List[Dict[str, Any]] = []
                distances: List[float] = []
                if viewer_user_id and not normalized_filters.get("collection_type"):
                    enterprise_filter = self._build_where_filter(
                        {
                            **normalized_filters,
                            "collection_type": "enterprise",
                            "uploaded_by": viewer_user_id,
                        }
                    )
                    system_filter = self._build_where_filter(
                        {
                            **normalized_filters,
                            "collection_type": "system",
                        }
                    )
                    for scoped_where in (enterprise_filter, system_filter):
                        scoped_docs, scoped_metas, scoped_distances = _query_with_filter(scoped_where)
                        docs.extend(scoped_docs)
                        metas.extend(scoped_metas)
                        distances.extend(scoped_distances)
                else:
                    docs, metas, distances = _query_with_filter(where_filter)

                ranked_hits = self._rank_search_hits(docs, metas, distances, priority_order)
                relevant = [
                    (hit["document"], hit["metadata"])
                    for hit in ranked_hits
                    if hit["distance"] <= 0.7
                ]
                return docs, metas, relevant, ranked_hits

            docs, metas, relevant, ranked_hits = _search(query)

            if not docs:
                return {
                    "status": "success",
                    "query": query,
                    "answer": "知识库中未找到相关内容。",
                    "sources": [],
                }

            fallback = (ranked_hits[0]["document"], ranked_hits[0]["metadata"]) if ranked_hits else (docs[0], metas[0])

            if not relevant:
                rewritten_query = self._rewrite_query(query)
                if rewritten_query != query:
                    logger.info("Chroma 首轮检索无相关块，使用改写 query 重试: %s", rewritten_query)
                    docs, metas, relevant, ranked_hits = _search(rewritten_query)
                    if ranked_hits:
                        fallback = (ranked_hits[0]["document"], ranked_hits[0]["metadata"])

            if not relevant:
                relevant = [fallback]

            context = "\n\n---\n\n".join(document for document, _ in relevant)
            sources = list(
                {
                    metadata.get("display_name") or metadata.get("source", "")
                    for _, metadata in relevant
                    if metadata.get("display_name") or metadata.get("source")
                }
            )

            prompt = (
                "你是企业知识库助手。请根据以下参考内容回答用户的问题。\n"
                "如果参考内容中没有相关信息，请明确告知用户，不要编造。\n\n"
                f"【参考内容】\n{context}\n\n"
                f"【用户问题】{query}"
            )
            chat_response = self.llm_client.chat.completions.create(
                model=self.chat_model,
                messages=[{"role": "user", "content": prompt}],
                temperature=0.1,
                max_tokens=800,
                timeout=LLM_TIMEOUT_SECONDS,
            )
            answer = chat_response.choices[0].message.content or ""

            logger.info("Chroma RAG 完成，检索 %s 块，来源: %s", len(relevant), sources)
            return {
                "status": "success",
                "query": query,
                "answer": answer,
                "sources": sources,
                "retrieved_chunks": len(relevant),
            }

        except Exception as exc:
            logger.error("Chroma 知识库查询失败: %s", exc, exc_info=True)
            return {
                "status": "error",
                "query": query,
                "answer": None,
                "error": str(exc),
            }

    # ─────────────────────────────────────────────────────────────────────────
    # 文档管理
    # ─────────────────────────────────────────────────────────────────────────

    def add_documents(
        self,
        texts: List[str],
        metadatas: Optional[List[Dict[str, Any]]] = None,
        ids: Optional[List[str]] = None,
    ) -> int:
        """向知识库添加文档块（供 KBIngestor 调用）。"""
        if not texts:
            return 0

        metadatas = [self._sanitize_metadata(metadata or {}) for metadata in (metadatas or [{}] * len(texts))]
        base_idx = self.collection.count()
        ids = ids or [f"doc_{base_idx + index}" for index in range(len(texts))]

        embeddings = [self._embed(text) for text in texts]
        self.collection.add(
            embeddings=embeddings,
            documents=texts,
            metadatas=metadatas,
            ids=ids,
        )
        logger.info("添加 %s 个文档块，集合总量: %s", len(texts), self.collection.count())
        return len(texts)

    def clear_collection(self) -> None:
        self.chroma_client.delete_collection(self.collection_name)
        self.collection = self.chroma_client.get_or_create_collection(
            name=self.collection_name,
            metadata={"hnsw:space": "cosine"},
        )
        logger.info("已清空集合: %s", self.collection_name)

    def delete_documents_by_source(self, source: str) -> int:
        if not source:
            return 0
        return self.delete_document(source=source)

    def delete_document(
        self,
        *,
        document_id: Optional[str] = None,
        source: Optional[str] = None,
    ) -> int:
        if not document_id and not source:
            return 0

        where = {"doc_id": document_id} if document_id else {"source": source}
        results = self.collection.get(where=where, include=["metadatas"])
        ids = results.get("ids", []) or []
        if not ids:
            return 0

        self.collection.delete(ids=ids)
        logger.info("已删除文档 %s，共 %s 个文档块", document_id or source, len(ids))
        return len(ids)

    def list_documents(
        self,
        *,
        search: str = "",
        filters: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        documents = self._aggregate_documents(filters=filters or {})
        normalized_search = search.strip().lower()

        filtered: List[Dict[str, Any]] = []
        for document in documents:
            if normalized_search and not self._matches_search(document, normalized_search):
                continue
            filtered.append(document)

        filtered.sort(
            key=lambda item: (
                str(item.get("updated_at") or ""),
                str(item.get("filename") or ""),
            ),
            reverse=True,
        )

        return {
            "documents": filtered,
            "total_documents": len(filtered),
            "total_chunks": self.collection.count(),
            "filters": filters or {},
        }

    def get_document_record(self, *, identifier: str) -> Optional[Dict[str, Any]]:
        identifier = str(identifier or "").strip()
        if not identifier:
            return None

        if identifier.startswith("kbdoc_"):
            where = {"doc_id": identifier}
        else:
            where = {"source": identifier}

        results = self.collection.get(where=where, include=["metadatas"])
        ids = results.get("ids", []) or []
        metadatas = results.get("metadatas", []) or []
        if not ids:
            return None

        documents = self._aggregate_documents_from_records(ids, metadatas)
        return documents[0] if documents else None

    def update_document_metadata(self, document_id: str, updates: Dict[str, Any]) -> int:
        chunks = self._get_chunks_by_document_id(document_id=document_id, include_documents=False)
        if not chunks:
            return 0

        updated_metadatas: List[Dict[str, Any]] = []
        ids: List[str] = []
        for chunk in chunks:
            chunk_metadata = dict(chunk["metadata"])
            chunk_metadata.update(updates)
            updated_metadatas.append(self._sanitize_metadata(chunk_metadata))
            ids.append(chunk["id"])

        self.collection.update(ids=ids, metadatas=updated_metadatas)
        logger.info("已更新文档 %s 的 %s 个文档块 metadata", document_id, len(ids))
        return len(ids)

    def list_document_chunks(
        self,
        *,
        document_id: str,
        include_content: bool = True,
    ) -> List[Dict[str, Any]]:
        return self._get_chunks_by_document_id(document_id=document_id, include_documents=include_content)

    def list_categories(self, *, filters: Optional[Dict[str, Any]] = None) -> List[Dict[str, Any]]:
        documents = self._aggregate_documents(filters=filters or {})
        counters: Dict[str, Dict[str, Any]] = {}

        for document in documents:
            category = str(document.get("category") or "").strip()
            if not category:
                continue
            bucket = counters.setdefault(
                category,
                {
                    "category": category,
                    "document_count": 0,
                    "chunk_count": 0,
                },
            )
            bucket["document_count"] += 1
            bucket["chunk_count"] += int(document.get("chunk_count") or 0)

        return sorted(counters.values(), key=lambda item: item["category"])

    # ─────────────────────────────────────────────────────────────────────────
    # 运维接口
    # ─────────────────────────────────────────────────────────────────────────

    def health_check(self) -> bool:
        try:
            _ = self.collection.count()
            return True
        except Exception:
            return False

    def get_stats(self) -> Dict[str, Any]:
        return {
            "collection": self.collection_name,
            "persist_path": self.persist_path,
            "document_chunks": self.collection.count(),
            "embedding_mode": self.embedding_mode,
            "embedding_model": self.embedding_model,
            "chat_model": self.chat_model,
        }

    # ─────────────────────────────────────────────────────────────────────────
    # 内部方法：metadata / 聚合
    # ─────────────────────────────────────────────────────────────────────────

    def _sanitize_metadata(self, metadata: Dict[str, Any]) -> Dict[str, Any]:
        cleaned: Dict[str, Any] = {}
        for key, value in (metadata or {}).items():
            if value is None:
                continue
            if isinstance(value, (str, int, float, bool)):
                cleaned[str(key)] = value
            elif isinstance(value, (list, dict)):
                cleaned[str(key)] = json.dumps(value, ensure_ascii=False, sort_keys=True)
            else:
                cleaned[str(key)] = str(value)
        return cleaned

    def _build_where_filter(self, filters: Dict[str, Any]) -> Optional[Dict[str, Any]]:
        conditions: List[Dict[str, Any]] = []
        for field in ("doc_id", "source", "collection_type", "status", "category", "uploaded_by"):
            value = filters.get(field)
            if value not in (None, "", []):
                conditions.append({field: str(value)})
        if not conditions:
            return None
        if len(conditions) == 1:
            return conditions[0]
        return {"$and": conditions}

    def _rank_search_hits(
        self,
        docs: List[str],
        metas: List[Optional[Dict[str, Any]]],
        distances: List[float],
        priority_order: List[str],
    ) -> List[Dict[str, Any]]:
        priority_index = {
            collection_type: index
            for index, collection_type in enumerate(priority_order or DEFAULT_COLLECTION_PRIORITY)
        }
        ranked_hits: List[Dict[str, Any]] = []
        for document, metadata, distance in zip(docs, metas, distances):
            meta = dict(metadata or {})
            collection_type = str(meta.get("collection_type") or "enterprise").strip().lower()
            priority = priority_index.get(collection_type, len(priority_index))
            effective_distance = float(distance) + priority * COLLECTION_PRIORITY_PENALTY
            ranked_hits.append(
                {
                    "document": document,
                    "metadata": meta,
                    "distance": float(distance),
                    "effective_distance": effective_distance,
                    "priority": priority,
                }
            )

        ranked_hits.sort(
            key=lambda item: (
                item["effective_distance"],
                item["distance"],
                int(item["metadata"].get("chunk_index", 0) or 0),
            )
        )
        return ranked_hits[: max(len(docs), 0)]

    def _aggregate_documents(self, *, filters: Dict[str, Any]) -> List[Dict[str, Any]]:
        where_filter = self._build_where_filter(filters)
        query_kwargs: Dict[str, Any] = {"include": ["metadatas"]}
        if where_filter:
            query_kwargs["where"] = where_filter
        results = self.collection.get(**query_kwargs)
        ids = results.get("ids", []) or []
        metadatas = results.get("metadatas", []) or []
        documents = self._aggregate_documents_from_records(ids, metadatas)
        return self._post_filter_documents(documents, filters)

    def _aggregate_documents_from_records(
        self,
        ids: List[str],
        metadatas: List[Optional[Dict[str, Any]]],
    ) -> List[Dict[str, Any]]:
        buckets: Dict[str, Dict[str, Any]] = {}

        for chunk_id, metadata in zip(ids, metadatas):
            meta = dict(metadata or {})
            document_id = str(meta.get("doc_id") or meta.get("source") or chunk_id)
            bucket = buckets.setdefault(
                document_id,
                {
                    "doc_id": document_id,
                    "filename": meta.get("filename") or meta.get("source") or chunk_id,
                    "display_name": meta.get("display_name") or meta.get("source") or chunk_id,
                    "collection_type": meta.get("collection_type") or "enterprise",
                    "uploaded_by": meta.get("uploaded_by") or "",
                    "category": meta.get("category") or "",
                    "status": meta.get("status") or "ready",
                    "tags": [],
                    "uploaded_at": meta.get("uploaded_at") or meta.get("updated_at") or "",
                    "updated_at": meta.get("updated_at") or meta.get("uploaded_at") or "",
                    "chunk_count": 0,
                    "chunk_ids": [],
                    "size_bytes": int(meta.get("file_size_bytes") or 0),
                    "extra_metadata": self._parse_json_field(meta.get("extra_metadata"), fallback={}),
                },
            )
            bucket["chunk_count"] += 1
            bucket["chunk_ids"].append(chunk_id)

            bucket["display_name"] = meta.get("display_name") or bucket["display_name"]
            bucket["filename"] = meta.get("filename") or meta.get("source") or bucket["filename"]
            bucket["collection_type"] = meta.get("collection_type") or bucket["collection_type"]
            bucket["uploaded_by"] = meta.get("uploaded_by") or bucket["uploaded_by"]
            bucket["category"] = meta.get("category") or bucket["category"]
            bucket["status"] = meta.get("status") or bucket["status"]
            bucket["size_bytes"] = max(int(meta.get("file_size_bytes") or 0), int(bucket["size_bytes"] or 0))

            uploaded_at = str(meta.get("uploaded_at") or "")
            updated_at = str(meta.get("updated_at") or "")
            if uploaded_at and (not bucket["uploaded_at"] or uploaded_at < bucket["uploaded_at"]):
                bucket["uploaded_at"] = uploaded_at
            if updated_at and updated_at > str(bucket["updated_at"] or ""):
                bucket["updated_at"] = updated_at

            merged_tags = set(bucket["tags"])
            merged_tags.update(self._parse_tags(meta.get("tags")))
            bucket["tags"] = sorted(merged_tags)

        return list(buckets.values())

    def _post_filter_documents(
        self,
        documents: List[Dict[str, Any]],
        filters: Dict[str, Any],
    ) -> List[Dict[str, Any]]:
        normalized_tags = set(self._parse_tags(filters.get("tags")))
        include_missing = self._coerce_bool(filters.get("include_missing"), default=True)
        filtered: List[Dict[str, Any]] = []

        for document in documents:
            if normalized_tags and not normalized_tags.intersection(set(document.get("tags") or [])):
                continue
            if not include_missing and filters.get("file_exists") is True and not document.get("file_exists"):
                continue
            filtered.append(document)
        return filtered

    def _matches_search(self, document: Dict[str, Any], normalized_search: str) -> bool:
        haystacks = [
            str(document.get("filename") or ""),
            str(document.get("display_name") or ""),
            str(document.get("category") or ""),
            " ".join(document.get("tags") or []),
        ]
        return any(normalized_search in haystack.lower() for haystack in haystacks if haystack)

    def _get_chunks_by_document_id(
        self,
        *,
        document_id: str,
        include_documents: bool,
    ) -> List[Dict[str, Any]]:
        include = ["metadatas"]
        if include_documents:
            include.append("documents")
        results = self.collection.get(where={"doc_id": document_id}, include=include)
        ids = results.get("ids", []) or []
        metadatas = results.get("metadatas", []) or []
        documents = results.get("documents", []) or []

        chunks: List[Dict[str, Any]] = []
        for index, chunk_id in enumerate(ids):
            metadata = dict(metadatas[index] or {})
            chunk: Dict[str, Any] = {
                "id": chunk_id,
                "doc_id": document_id,
                "chunk_index": int(metadata.get("chunk_index") or 0),
                "metadata": metadata,
            }
            if include_documents:
                chunk["content"] = documents[index]
                chunk["preview"] = str(documents[index] or "")[:200]
            chunks.append(chunk)

        chunks.sort(key=lambda item: item["chunk_index"])
        return chunks

    def _parse_tags(self, raw_value: Any) -> List[str]:
        if raw_value is None:
            return []
        if isinstance(raw_value, list):
            return [str(item).strip() for item in raw_value if str(item).strip()]
        if isinstance(raw_value, str):
            value = raw_value.strip()
            if not value:
                return []
            try:
                parsed = json.loads(value)
                if isinstance(parsed, list):
                    return [str(item).strip() for item in parsed if str(item).strip()]
            except json.JSONDecodeError:
                pass
            return [part.strip() for part in value.split(",") if part.strip()]
        return [str(raw_value).strip()] if str(raw_value).strip() else []

    def _parse_json_field(self, raw_value: Any, *, fallback: Any) -> Any:
        if raw_value in (None, ""):
            return fallback
        if isinstance(raw_value, (dict, list)):
            return raw_value
        try:
            return json.loads(str(raw_value))
        except (TypeError, json.JSONDecodeError):
            return fallback

    def _coerce_bool(self, value: Any, *, default: bool) -> bool:
        if value is None:
            return default
        if isinstance(value, bool):
            return value
        text = str(value).strip().lower()
        if text in {"1", "true", "yes", "y"}:
            return True
        if text in {"0", "false", "no", "n"}:
            return False
        return default

    # ─────────────────────────────────────────────────────────────────────────
    # 内部方法：Embedding
    # ─────────────────────────────────────────────────────────────────────────

    def _embed(self, text: str) -> List[float]:
        if self.embedding_mode == "local":
            return self._local_ef([text])[0]
        response = self._embed_client.embeddings.create(
            model=self.embedding_model,
            input=text,
        )
        return response.data[0].embedding
