"""
Chroma 本地知识库引擎
替代 MaxKBEngine，基于 Chroma 向量数据库 + Embedding + DeepSeek Chat 实现本地 RAG

接口与 MaxKBEngine.ask_knowledge_base() 完全兼容，上层调用方无需修改。

embedding_mode:
    "local" - 使用本地 sentence-transformers（免 API，普通用户默认）
    "api"   - 使用外部 Embedding API（OpenAI 兼容，预留给会员功能）
"""

import os
import json
import sqlite3
import logging
from typing import Dict, List, Optional, Any

from openai import OpenAI
from dotenv import load_dotenv
from src.utils.llm_timeouts import LLM_TIMEOUT_SECONDS

load_dotenv()

logger = logging.getLogger(__name__)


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
    """判断持久化的 collection config 是否缺少 typed 配置。"""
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

    旧数据常见为 `{}`，在 chromadb 0.6.x 读取时会触发 KeyError('_type')。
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
            logger.warning(
                "检测到并修复了 %s 个旧版 Chroma collection 配置",
                repaired,
            )
        return repaired
    finally:
        conn.close()


class ChromaKBEngine:
    """
    本地 RAG 引擎（Chroma + Embedding + DeepSeek Chat）

    流程：
        query → Embedding（local 或 api） → Chroma 相似度检索 → 拼 RAG Prompt → DeepSeek Chat → answer

    配置项（.env）：
        CHROMA_PERSIST_PATH      本地持久化目录，默认 ./data/chroma_db
        LOCAL_EMBEDDING_MODEL    本地模型名，默认 all-MiniLM-L6-v2
        DEEPSEEK_EMBEDDING_MODEL API embedding 模型名，默认 text-embedding-v3
        DEEPSEEK_API_KEY         DeepSeek API Key（Chat 始终使用）
        DEEPSEEK_API_BASE        DeepSeek API Base URL
        EMBEDDING_API_KEY        外部 Embedding API Key（api 模式专用）
        EMBEDDING_API_BASE       外部 Embedding API Base URL（api 模式专用）
    """

    def __init__(self,
                 persist_path: Optional[str] = None,
                 collection_name: str = "opsmind_kb",
                 embedding_mode: str = "local",
                 embedding_model: Optional[str] = None,
                 chat_model: str = "deepseek-chat"):
        """
        Args:
            embedding_mode: "local"（sentence-transformers）或 "api"（外部 Embedding API）
        """
        import chromadb

        self.persist_path = persist_path or os.getenv("CHROMA_PERSIST_PATH", "./data/chroma_db")
        self.embedding_mode = embedding_mode
        self.chat_model = chat_model

        # 两种模式使用不同集合名，避免向量维度冲突
        self.collection_name = f"{collection_name}_{embedding_mode}"

        # ── Chat 客户端（始终使用 DeepSeek）────────────────────────────────────
        self.llm_client = OpenAI(
            api_key=os.getenv("DEEPSEEK_API_KEY"),
            base_url=os.getenv("DEEPSEEK_API_BASE")
        )

        # ── Embedding 初始化 ────────────────────────────────────────────────────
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
            # api 模式优先使用专用 embedding key，回退到 DeepSeek key
            embed_key = os.getenv("EMBEDDING_API_KEY") or os.getenv("DEEPSEEK_API_KEY")
            embed_base = os.getenv("EMBEDDING_API_BASE") or os.getenv("DEEPSEEK_API_BASE")
            self._embed_client = OpenAI(api_key=embed_key, base_url=embed_base)

        # ── Chroma 集合 ─────────────────────────────────────────────────────────
        os.makedirs(self.persist_path, exist_ok=True)
        repair_legacy_chroma_configs(self.persist_path)
        self.chroma_client = chromadb.PersistentClient(path=self.persist_path)
        self.collection = self.chroma_client.get_or_create_collection(
            name=self.collection_name,
            metadata={"hnsw:space": "cosine"}
        )

        logger.info(
            f"ChromaKBEngine 初始化完成，路径: {self.persist_path}，"
            f"集合: {self.collection_name}，模式: {embedding_mode}，"
            f"已有文档块: {self.collection.count()}"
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
        except Exception as e:
            logger.warning(f"Chroma 查询改写失败，回退原始 query: {e}")
            return query

    # ─────────────────────────────────────────────────────────────────────────
    # 核心接口（与 MaxKBEngine 兼容）
    # ─────────────────────────────────────────────────────────────────────────

    def ask_knowledge_base(self,
                           query: str,
                           knowledge_base_id: Optional[str] = None,
                           top_k: int = 5) -> Dict[str, Any]:
        """
        向知识库提问，返回格式与 MaxKBEngine.ask_knowledge_base() 完全一致
        """
        try:
            logger.info(f"Chroma 知识库查询: {query}")

            if self.collection.count() == 0:
                return {
                    "status": "success",
                    "query": query,
                    "answer": "知识库中暂无文档，请先通过侧边栏上传文档后再查询。",
                    "sources": []
                }

            def _search(search_query: str):
                query_embedding = self._embed(search_query)
                results = self.collection.query(
                    query_embeddings=[query_embedding],
                    n_results=min(top_k, self.collection.count()),
                    include=["documents", "metadatas", "distances"]
                )
                docs = results.get("documents", [[]])[0]
                metas = results.get("metadatas", [[]])[0]
                distances = results.get("distances", [[]])[0]
                relevant = [
                    (d, m) for d, m, dist in zip(docs, metas, distances) if dist <= 0.7
                ]
                return docs, metas, relevant

            docs, metas, relevant = _search(query)

            if not docs:
                return {
                    "status": "success",
                    "query": query,
                    "answer": "知识库中未找到相关内容。",
                    "sources": []
                }

            fallback = (docs[0], metas[0])
            if not relevant:
                rewritten_query = self._rewrite_query(query)
                if rewritten_query != query:
                    logger.info(f"Chroma 首轮检索无相关块，使用改写 query 重试: {rewritten_query}")
                    docs, metas, relevant = _search(rewritten_query)
                    if docs:
                        fallback = (docs[0], metas[0])
            if not relevant:
                relevant = [fallback]

            context = "\n\n---\n\n".join(d for d, _ in relevant)
            sources = list({m.get("source", "") for _, m in relevant if m.get("source")})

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

            logger.info(f"Chroma RAG 完成，检索 {len(relevant)} 块，来源: {sources}")
            return {
                "status": "success",
                "query": query,
                "answer": answer,
                "sources": sources,
                "retrieved_chunks": len(relevant)
            }

        except Exception as e:
            logger.error(f"Chroma 知识库查询失败: {e}", exc_info=True)
            return {
                "status": "error",
                "query": query,
                "answer": None,
                "error": str(e)
            }

    # ─────────────────────────────────────────────────────────────────────────
    # 文档管理
    # ─────────────────────────────────────────────────────────────────────────

    def add_documents(self,
                      texts: List[str],
                      metadatas: Optional[List[Dict]] = None,
                      ids: Optional[List[str]] = None) -> int:
        """向知识库添加文档块（供 KBIngestor 调用）"""
        if not texts:
            return 0

        metadatas = metadatas or [{}] * len(texts)
        base_idx = self.collection.count()
        ids = ids or [f"doc_{base_idx + i}" for i in range(len(texts))]

        embeddings = [self._embed(t) for t in texts]
        self.collection.add(
            embeddings=embeddings,
            documents=texts,
            metadatas=metadatas,
            ids=ids
        )
        logger.info(f"添加 {len(texts)} 个文档块，集合总量: {self.collection.count()}")
        return len(texts)

    def clear_collection(self) -> None:
        """清空当前集合中的所有文档"""
        self.chroma_client.delete_collection(self.collection_name)
        self.collection = self.chroma_client.get_or_create_collection(
            name=self.collection_name,
            metadata={"hnsw:space": "cosine"}
        )
        logger.info(f"已清空集合: {self.collection_name}")

    def delete_documents_by_source(self, source: str) -> int:
        """按 source 元数据删除知识库文档块，返回删除数量。"""
        if not source:
            return 0

        results = self.collection.get(
            where={"source": source},
            include=["metadatas"],
        )
        ids = results.get("ids", []) or []
        if not ids:
            return 0

        self.collection.delete(ids=ids)
        logger.info("已删除 source=%s 的 %s 个文档块", source, len(ids))
        return len(ids)

    # ─────────────────────────────────────────────────────────────────────────
    # 运维接口
    # ─────────────────────────────────────────────────────────────────────────

    def health_check(self) -> bool:
        """检查 Chroma 是否可访问"""
        try:
            _ = self.collection.count()
            return True
        except Exception:
            return False

    def get_stats(self) -> Dict:
        """返回知识库基本统计"""
        return {
            "collection": self.collection_name,
            "persist_path": self.persist_path,
            "document_chunks": self.collection.count(),
            "embedding_mode": self.embedding_mode,
            "embedding_model": self.embedding_model,
            "chat_model": self.chat_model
        }

    # ─────────────────────────────────────────────────────────────────────────
    # 内部方法
    # ─────────────────────────────────────────────────────────────────────────

    def _embed(self, text: str) -> List[float]:
        """生成文本向量，根据 embedding_mode 分发"""
        if self.embedding_mode == "local":
            return self._local_ef([text])[0]
        else:
            response = self._embed_client.embeddings.create(
                model=self.embedding_model,
                input=text
            )
            return response.data[0].embedding
