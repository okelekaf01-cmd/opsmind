"""
OpsMind 产品操作手册内置知识库。

启动时自动将 src/knowledge/product_docs/ 下的 markdown 文件入库到
独立的 Chroma 集合 opsmind_system_docs，供 Agent search_product_docs
工具调用，回答用户"如何操作"类问题。
"""

from __future__ import annotations

import hashlib
import logging
import os
import re
from pathlib import Path
from typing import List, Dict, Any, Optional

logger = logging.getLogger(__name__)

_DOCS_DIR = Path(__file__).parent.parent / "knowledge" / "product_docs"
_COLLECTION_NAME = "opsmind_system_docs"
_CHUNK_MAX_CHARS = 600


def _split_by_heading(text: str, source: str) -> List[Dict[str, str]]:
    """按 ## 二级标题切块，不足一块时整体作为一块。"""
    chunks = []
    sections = re.split(r"\n(?=## )", text)
    for section in sections:
        section = section.strip()
        if not section:
            continue
        if len(section) <= _CHUNK_MAX_CHARS:
            chunks.append({"text": section, "source": source})
        else:
            # 超长节再按段落切
            paragraphs = re.split(r"\n{2,}", section)
            buf = ""
            for para in paragraphs:
                para = para.strip()
                if not para:
                    continue
                if buf and len(buf) + len(para) > _CHUNK_MAX_CHARS:
                    chunks.append({"text": buf.strip(), "source": source})
                    buf = para
                else:
                    buf = (buf + "\n\n" + para).strip() if buf else para
            if buf:
                chunks.append({"text": buf, "source": source})
    return chunks


class SystemDocsKB:
    """产品文档内置知识库，使用独立 Chroma 集合。"""

    def __init__(self, persist_path: Optional[str] = None):
        self._persist_path = persist_path or os.getenv(
            "CHROMA_PERSIST_PATH", "./data/chroma_db"
        )
        self._client = None
        self._collection = None
        self._embed_client = None
        self._embedding_model = os.getenv(
            "DEEPSEEK_EMBEDDING_MODEL", "text-embedding-v3"
        )
        self._initialized = False

    def _get_embed_client(self):
        if self._embed_client is None:
            from openai import OpenAI
            key = os.getenv("EMBEDDING_API_KEY") or os.getenv("DEEPSEEK_API_KEY")
            base = os.getenv("EMBEDDING_API_BASE") or os.getenv("DEEPSEEK_API_BASE")
            self._embed_client = OpenAI(api_key=key, base_url=base)
        return self._embed_client

    def _embed(self, text: str) -> List[float]:
        resp = self._get_embed_client().embeddings.create(
            model=self._embedding_model,
            input=text,
        )
        return resp.data[0].embedding

    def _get_collection(self):
        if self._collection is not None:
            return self._collection
        import chromadb
        from src.services.chroma_engine import repair_legacy_chroma_configs
        os.makedirs(self._persist_path, exist_ok=True)
        repair_legacy_chroma_configs(self._persist_path)
        self._client = chromadb.PersistentClient(path=self._persist_path)
        self._collection = self._client.get_or_create_collection(
            name=_COLLECTION_NAME,
            metadata={"hnsw:space": "cosine"},
        )
        return self._collection

    def _doc_fingerprint(self) -> str:
        """所有文档文件内容的 MD5，用于判断是否需要重新入库。"""
        h = hashlib.md5()
        for p in sorted(_DOCS_DIR.glob("*.md")):
            h.update(p.read_bytes())
        return h.hexdigest()

    def ensure_indexed(self) -> None:
        """启动时调用：若文档有更新则重新入库，否则跳过。"""
        if self._initialized:
            return
        col = self._get_collection()
        current_fp = self._doc_fingerprint()

        # 用一条特殊 meta 记录存上次入库的指纹
        stored_fp = None
        try:
            meta_result = col.get(ids=["__fingerprint__"])
            if meta_result and meta_result["documents"]:
                stored_fp = meta_result["documents"][0]
        except Exception:
            pass

        if stored_fp == current_fp:
            logger.info("SystemDocsKB: 文档未变更，跳过重新入库（%d 块）", col.count() - 1)
            self._initialized = True
            return

        logger.info("SystemDocsKB: 检测到文档变更，重新入库...")
        # 清空旧数据
        try:
            existing = col.get()
            if existing["ids"]:
                col.delete(ids=existing["ids"])
        except Exception as exc:
            logger.warning("SystemDocsKB: 清空旧数据失败: %s", exc)

        # 读取并分块
        all_chunks: List[Dict[str, str]] = []
        for md_file in sorted(_DOCS_DIR.glob("*.md")):
            text = md_file.read_text(encoding="utf-8")
            chunks = _split_by_heading(text, md_file.stem)
            all_chunks.extend(chunks)
            logger.info("SystemDocsKB: %s → %d 块", md_file.name, len(chunks))

        if not all_chunks:
            logger.warning("SystemDocsKB: 无文档可入库")
            self._initialized = True
            return

        # 批量 embed 入库
        ids, docs, embeddings, metadatas = [], [], [], []
        for i, chunk in enumerate(all_chunks):
            cid = f"sysdoc_{i}"
            ids.append(cid)
            docs.append(chunk["text"])
            embeddings.append(self._embed(chunk["text"]))
            metadatas.append({"source": chunk["source"]})

        col.add(ids=ids, documents=docs, embeddings=embeddings, metadatas=metadatas)

        # 存指纹
        fp_emb = self._embed(current_fp[:32])
        try:
            col.upsert(
                ids=["__fingerprint__"],
                documents=[current_fp],
                embeddings=[fp_emb],
                metadatas=[{"source": "_meta"}],
            )
        except Exception:
            pass

        logger.info("SystemDocsKB: 入库完成，共 %d 块", len(all_chunks))
        self._initialized = True

    def search(self, query: str, top_k: int = 3) -> str:
        """检索产品文档，返回拼接的相关段落（字符串）。"""
        self.ensure_indexed()
        col = self._get_collection()

        count = col.count()
        if count <= 1:
            return "产品操作文档暂未入库，请联系管理员。"

        query_emb = self._embed(query)
        n = min(top_k, count - 1)  # 排除 fingerprint
        results = col.query(
            query_embeddings=[query_emb],
            n_results=n,
            include=["documents", "metadatas", "distances"],
            where={"source": {"$ne": "_meta"}},
        )

        docs = results.get("documents", [[]])[0]
        distances = results.get("distances", [[]])[0]

        # 距离 > 0.6 的块相关度太低，丢弃
        relevant = [
            doc for doc, dist in zip(docs, distances) if dist <= 0.6
        ]

        if not relevant:
            return "未找到与该操作相关的文档说明，请直接告知用户你没有该功能的详细操作说明。"

        return "\n\n---\n\n".join(relevant)


# 进程级单例
_instance: Optional[SystemDocsKB] = None


def get_system_docs_kb(persist_path: Optional[str] = None) -> SystemDocsKB:
    global _instance
    if _instance is None:
        _instance = SystemDocsKB(persist_path=persist_path)
    return _instance
