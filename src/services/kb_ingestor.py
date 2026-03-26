"""
知识库文档入库工具（KBIngestor）
支持 .txt / .md / .pdf / .docx 文件，自动分块后写入 ChromaKBEngine。

除基础入库外，还补充了文档级服务层能力：
- 文档元数据管理
- 文档列表 / 过滤 / 分类聚合
- 文档更新 / 删除
- 分块查看
"""

from __future__ import annotations

import hashlib
import json
import logging
import os
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

logger = logging.getLogger(__name__)


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


class KBIngestor:
    """
    文档分块 + 向量入库工具。

    分块策略：段落优先分块，超长段落再回退到句子/字符滑窗。
    支持格式：.txt / .md / .pdf（需 pdfplumber）/ .docx（需 python-docx）
    """

    SUPPORTED_EXTENSIONS = {".txt", ".md", ".pdf", ".docx"}
    ALLOWED_COLLECTION_TYPES = {"system", "enterprise"}
    ALLOWED_STATUSES = {"processing", "ready", "failed"}

    def __init__(
        self,
        chroma_engine,
        chunk_size: int = 500,
        overlap: int = 50,
        docs_dir: Optional[str] = None,
    ):
        self.engine = chroma_engine
        self.chunk_size = chunk_size
        self.overlap = overlap
        self.docs_dir = Path(docs_dir or "./data/kb_docs")

    # ─────────────────────────────────────────────────────────────────────────
    # 公开接口：基础入库
    # ─────────────────────────────────────────────────────────────────────────

    def ingest_file(
        self,
        file_path: str,
        source_name: Optional[str] = None,
        *,
        document_metadata: Optional[Dict[str, Any]] = None,
        doc_id: Optional[str] = None,
    ) -> int:
        """
        导入单个文件到知识库。

        返回值保持兼容：仅返回成功入库的 chunk 数。
        """
        file_path = os.path.abspath(file_path)
        if not os.path.exists(file_path):
            raise FileNotFoundError(f"文件不存在: {file_path}")

        suffix = Path(file_path).suffix.lower()
        if suffix not in self.SUPPORTED_EXTENSIONS:
            raise ValueError(
                f"不支持的格式: {suffix}，支持 {sorted(self.SUPPORTED_EXTENSIONS)}"
            )

        source = source_name or Path(file_path).name
        document_id = doc_id or self._build_document_id(file_path, source)
        text = self._read_file(file_path, suffix)

        if not text or not text.strip():
            logger.warning("文件内容为空，跳过: %s", file_path)
            return 0

        normalized_doc_meta = self._normalize_document_metadata(
            file_path=file_path,
            source_name=source,
            doc_id=document_id,
            metadata=document_metadata or {},
        )
        chunks = self._chunk_text(text)
        ids = self._build_chunk_ids(file_path, len(chunks), doc_id=document_id)

        metadatas = []
        for index in range(len(chunks)):
            chunk_metadata = dict(normalized_doc_meta)
            chunk_metadata.update(
                {
                    "source": source,
                    "filename": source,
                    "file": file_path,
                    "doc_id": document_id,
                    "chunk_index": index,
                }
            )
            metadatas.append(chunk_metadata)

        count = self.engine.add_documents(chunks, metadatas, ids)
        logger.info("[%s] 入库完成：%s 块", source, count)
        return count

    def ingest_directory(
        self,
        dir_path: str,
        extensions: Optional[List[str]] = None,
    ) -> int:
        allowed = set(extensions or self.SUPPORTED_EXTENSIONS)
        total = 0

        for root, _, files in os.walk(dir_path):
            for fname in sorted(files):
                if Path(fname).suffix.lower() in allowed:
                    fpath = os.path.join(root, fname)
                    try:
                        total += self.ingest_file(fpath)
                    except Exception as exc:
                        logger.error("导入失败 [%s]: %s", fname, exc)

        logger.info("目录入库完成：共 %s 块（路径: %s）", total, dir_path)
        return total

    # ─────────────────────────────────────────────────────────────────────────
    # 公开接口：文档级服务层
    # ─────────────────────────────────────────────────────────────────────────

    def ingest_document(
        self,
        file_path: str,
        *,
        source_name: Optional[str] = None,
        display_name: Optional[str] = None,
        category: Optional[str] = None,
        tags: Optional[Any] = None,
        collection_type: str = "enterprise",
        status: str = "ready",
        uploaded_by: Optional[str] = None,
        replace_existing: bool = True,
        extra_metadata: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        file_path = os.path.abspath(file_path)
        source = source_name or Path(file_path).name
        document_id = self._build_document_id(file_path, source)
        normalized_tags = self._normalize_tags(tags)
        uploaded_at = _utc_now_iso()

        existing = self.get_document(document_id) or self.get_document(source)
        removed_chunks = 0
        if replace_existing and existing:
            removed_chunks = self.engine.delete_document(document_id=existing["doc_id"])

        document_metadata = {
            "display_name": display_name or source,
            "category": (category or "").strip(),
            "tags": normalized_tags,
            "collection_type": self._normalize_collection_type(collection_type),
            "status": self._normalize_status(status),
            "uploaded_by": str(uploaded_by or "").strip(),
            "uploaded_at": existing.get("uploaded_at") if existing else uploaded_at,
            "updated_at": uploaded_at,
            "source_type": "upload",
        }
        if extra_metadata:
            document_metadata["extra_metadata"] = extra_metadata

        try:
            chunks_added = self.ingest_file(
                file_path,
                source_name=source,
                document_metadata=document_metadata,
                doc_id=document_id,
            )
        except Exception:
            logger.exception("文档入库失败: %s", source)
            raise

        document = self.get_document(document_id) or {}
        stats = self.engine.get_stats()
        return {
            "success": True,
            "doc_id": document_id,
            "filename": source,
            "display_name": document.get("display_name") or display_name or source,
            "category": document.get("category") or (category or "").strip(),
            "tags": document.get("tags") or normalized_tags,
            "status": document.get("status") or "ready",
            "collection_type": document.get("collection_type") or collection_type,
            "uploaded_by": document.get("uploaded_by") or uploaded_by,
            "chunks_added": chunks_added,
            "replaced_chunks_removed": removed_chunks,
            "total_chunks": stats.get("document_chunks", 0),
            "chunk_count": document.get("chunk_count", chunks_added),
            "collection": stats.get("collection"),
            "document": document or None,
        }

    def list_documents(
        self,
        *,
        search: str = "",
        filters: Optional[Dict[str, Any]] = None,
        offset: int = 0,
        limit: int = 20,
    ) -> Dict[str, Any]:
        filters = dict(filters or {})
        engine_listing = self.engine.list_documents(search=search, filters=filters)
        documents = [self._enrich_document_record(document) for document in engine_listing["documents"]]
        include_missing = bool(filters.get("include_missing", True))
        if not include_missing:
            documents = [document for document in documents if document.get("file_exists")]

        safe_offset = max(0, offset)
        safe_limit = max(1, min(limit, 100))
        sliced = documents[safe_offset:safe_offset + safe_limit]
        return {
            "documents": sliced,
            "total_documents": len(documents),
            "total_chunks": engine_listing.get("total_chunks", 0),
            "offset": safe_offset,
            "limit": safe_limit,
            "has_more": safe_offset + safe_limit < len(documents),
            "filters": engine_listing.get("filters", {}),
        }

    def get_document(self, identifier: str) -> Optional[Dict[str, Any]]:
        raw = self.engine.get_document_record(identifier=identifier)
        if not raw:
            return None
        return self._enrich_document_record(raw)

    def update_document(
        self,
        identifier: str,
        updates: Dict[str, Any],
    ) -> Dict[str, Any]:
        document = self.get_document(identifier)
        if not document:
            raise FileNotFoundError("知识库文档不存在")

        normalized_updates: Dict[str, Any] = {}
        if "display_name" in updates:
            normalized_updates["display_name"] = str(updates.get("display_name") or document["filename"]).strip()
        if "category" in updates:
            normalized_updates["category"] = str(updates.get("category") or "").strip()
        if "tags" in updates:
            normalized_updates["tags"] = self._normalize_tags(updates.get("tags"))
        if "status" in updates:
            normalized_updates["status"] = self._normalize_status(str(updates.get("status") or document.get("status") or "ready"))
        if "collection_type" in updates:
            normalized_updates["collection_type"] = self._normalize_collection_type(
                str(updates.get("collection_type") or document.get("collection_type") or "enterprise")
            )
        if "extra_metadata" in updates and isinstance(updates.get("extra_metadata"), dict):
            normalized_updates["extra_metadata"] = dict(updates["extra_metadata"])

        if not normalized_updates:
            raise ValueError("没有可更新的字段")

        normalized_updates["updated_at"] = _utc_now_iso()
        self.engine.update_document_metadata(document["doc_id"], normalized_updates)
        refreshed = self.get_document(document["doc_id"])
        if not refreshed:
            raise FileNotFoundError("知识库文档更新后不可见")
        return {
            "success": True,
            "document": refreshed,
        }

    def delete_document(self, identifier: str, *, delete_file: bool = True) -> Dict[str, Any]:
        document = self.get_document(identifier)
        if not document:
            return {
                "success": True,
                "doc_id": identifier,
                "filename": Path(identifier).name,
                "removed_chunks": 0,
                "file_deleted": False,
            }

        removed_chunks = self.engine.delete_document(document_id=document["doc_id"])
        file_deleted = False
        if delete_file:
            file_path = self.docs_dir / document["filename"]
            if file_path.exists():
                file_path.unlink()
                file_deleted = True

        return {
            "success": True,
            "doc_id": document["doc_id"],
            "filename": document["filename"],
            "removed_chunks": removed_chunks,
            "file_deleted": file_deleted,
        }

    def list_document_chunks(
        self,
        identifier: str,
        *,
        offset: int = 0,
        limit: int = 100,
        include_content: bool = True,
    ) -> Dict[str, Any]:
        document = self.get_document(identifier)
        if not document:
            raise FileNotFoundError("知识库文档不存在")

        chunks = self.engine.list_document_chunks(
            document_id=document["doc_id"],
            include_content=include_content,
        )
        safe_offset = max(0, offset)
        safe_limit = max(1, min(limit, 500))
        sliced = chunks[safe_offset:safe_offset + safe_limit]
        return {
            "document": document,
            "chunks": sliced,
            "total_chunks": len(chunks),
            "offset": safe_offset,
            "limit": safe_limit,
            "has_more": safe_offset + safe_limit < len(chunks),
        }

    def list_categories(self, *, filters: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        return {
            "categories": self.engine.list_categories(filters=filters or {}),
        }

    # ─────────────────────────────────────────────────────────────────────────
    # 内部方法：分块
    # ─────────────────────────────────────────────────────────────────────────

    def _chunk_text(self, text: str) -> List[str]:
        paragraphs = [
            paragraph.strip()
            for paragraph in re.split(r"\n\s*\n+", text)
            if paragraph and paragraph.strip()
        ]
        if not paragraphs:
            return []

        chunks: List[str] = []
        current_parts: List[str] = []
        current_length = 0

        def flush_current() -> None:
            nonlocal current_parts, current_length
            if current_parts:
                chunk = "\n\n".join(current_parts).strip()
                if chunk:
                    chunks.append(chunk)
            current_parts = []
            current_length = 0

        for paragraph in paragraphs:
            if len(paragraph) > self.chunk_size:
                flush_current()
                chunks.extend(self._chunk_long_paragraph(paragraph))
                continue

            separator = 2 if current_parts else 0
            projected = current_length + separator + len(paragraph)
            if projected <= self.chunk_size:
                current_parts.append(paragraph)
                current_length = projected
                continue

            flush_current()
            current_parts.append(paragraph)
            current_length = len(paragraph)

        flush_current()
        return [chunk for chunk in chunks if chunk]

    def _chunk_long_paragraph(self, paragraph: str) -> List[str]:
        sentence_like_parts = [
            part.strip()
            for part in re.split(r"(?<=[。！？!?；;])", paragraph)
            if part and part.strip()
        ]
        if not sentence_like_parts:
            return self._sliding_window_chunks(paragraph)

        chunks: List[str] = []
        current = ""
        for part in sentence_like_parts:
            if len(part) > self.chunk_size:
                if current:
                    chunks.append(current.strip())
                    current = ""
                chunks.extend(self._sliding_window_chunks(part))
                continue

            candidate = f"{current}{part}" if current else part
            if len(candidate) <= self.chunk_size:
                current = candidate
            else:
                if current:
                    chunks.append(current.strip())
                current = part

        if current:
            chunks.append(current.strip())

        return [chunk for chunk in chunks if chunk]

    def _sliding_window_chunks(self, text: str) -> List[str]:
        chunks: List[str] = []
        step = max(1, self.chunk_size - self.overlap)
        start = 0
        while start < len(text):
            end = min(start + self.chunk_size, len(text))
            chunk = text[start:end].strip()
            if chunk:
                chunks.append(chunk)
            if end == len(text):
                break
            start += step
        return chunks

    # ─────────────────────────────────────────────────────────────────────────
    # 内部方法：文档元数据
    # ─────────────────────────────────────────────────────────────────────────

    def _build_document_id(self, file_path: str, source_name: str) -> str:
        normalized_path = os.path.normcase(os.path.abspath(file_path))
        raw = f"{normalized_path}::{source_name}"
        digest = hashlib.sha1(raw.encode("utf-8")).hexdigest()[:16]
        return f"kbdoc_{digest}"

    def _build_chunk_ids(
        self,
        file_path: str,
        chunk_count: int,
        doc_id: Optional[str] = None,
    ) -> List[str]:
        """
        为文档块生成稳定且不依赖 basename 的唯一 ID。

        兼容旧测试：默认仍保留 `doc_` 前缀。
        """
        if doc_id:
            chunk_prefix = f"doc_{doc_id}"
        else:
            normalized_path = os.path.normcase(os.path.abspath(file_path))
            file_hash = hashlib.sha1(normalized_path.encode("utf-8")).hexdigest()[:12]
            chunk_prefix = f"doc_{file_hash}"
        return [f"{chunk_prefix}_chunk_{index}" for index in range(chunk_count)]

    def _normalize_document_metadata(
        self,
        *,
        file_path: str,
        source_name: str,
        doc_id: str,
        metadata: Dict[str, Any],
    ) -> Dict[str, Any]:
        normalized_tags = self._normalize_tags(metadata.get("tags"))
        updated_at = str(metadata.get("updated_at") or _utc_now_iso())
        uploaded_at = str(metadata.get("uploaded_at") or updated_at)
        extra_metadata = metadata.get("extra_metadata")
        cleaned: Dict[str, Any] = {
            "doc_id": doc_id,
            "source": source_name,
            "filename": source_name,
            "display_name": str(metadata.get("display_name") or source_name).strip(),
            "collection_type": self._normalize_collection_type(metadata.get("collection_type")),
            "uploaded_by": str(metadata.get("uploaded_by") or "").strip(),
            "category": str(metadata.get("category") or "").strip(),
            "tags": json.dumps(normalized_tags, ensure_ascii=False),
            "status": self._normalize_status(metadata.get("status")),
            "uploaded_at": uploaded_at,
            "updated_at": updated_at,
            "file_ext": Path(file_path).suffix.lower(),
            "file_size_bytes": int(os.path.getsize(file_path)),
            "source_type": str(metadata.get("source_type") or "upload"),
            "collection_priority": 0 if self._normalize_collection_type(metadata.get("collection_type")) == "system" else 1,
        }
        if isinstance(extra_metadata, dict) and extra_metadata:
            cleaned["extra_metadata"] = json.dumps(extra_metadata, ensure_ascii=False, sort_keys=True)
        return cleaned

    def _normalize_tags(self, tags: Any) -> List[str]:
        if tags is None:
            return []
        if isinstance(tags, str):
            raw = tags.strip()
            if not raw:
                return []
            try:
                parsed = json.loads(raw)
                if isinstance(parsed, list):
                    tags = parsed
                else:
                    tags = [part.strip() for part in raw.split(",")]
            except json.JSONDecodeError:
                tags = [part.strip() for part in raw.split(",")]
        if isinstance(tags, (list, tuple, set)):
            normalized = []
            seen = set()
            for item in tags:
                text = str(item or "").strip()
                if text and text not in seen:
                    normalized.append(text)
                    seen.add(text)
            return normalized
        return [str(tags).strip()] if str(tags).strip() else []

    def _normalize_collection_type(self, collection_type: Any) -> str:
        value = str(collection_type or "enterprise").strip().lower()
        if value not in self.ALLOWED_COLLECTION_TYPES:
            raise ValueError("collection_type 仅支持 system 或 enterprise")
        return value

    def _normalize_status(self, status: Any) -> str:
        value = str(status or "ready").strip().lower()
        if value not in self.ALLOWED_STATUSES:
            raise ValueError("status 仅支持 processing / ready / failed")
        return value

    def _enrich_document_record(self, document: Dict[str, Any]) -> Dict[str, Any]:
        record = dict(document)
        tags = record.get("tags")
        if not isinstance(tags, list):
            record["tags"] = self._normalize_tags(tags)

        file_path = self.docs_dir / str(record.get("filename") or "")
        record["file_path"] = str(file_path)
        record["file_exists"] = file_path.exists()

        if file_path.exists():
            stat = file_path.stat()
            record["size_bytes"] = int(stat.st_size)
            file_updated_at = datetime.fromtimestamp(stat.st_mtime, tz=timezone.utc).replace(microsecond=0).isoformat()
            existing_updated_at = str(record.get("updated_at") or "")
            record["updated_at"] = max(existing_updated_at, file_updated_at) if existing_updated_at else file_updated_at
        else:
            record["size_bytes"] = int(record.get("size_bytes") or record.get("file_size_bytes") or 0)

        return record

    # ─────────────────────────────────────────────────────────────────────────
    # 内部方法：读取文件
    # ─────────────────────────────────────────────────────────────────────────

    def _read_file(self, path: str, suffix: str) -> str:
        if suffix in (".txt", ".md"):
            return self._read_txt(path)
        if suffix == ".pdf":
            return self._read_pdf(path)
        if suffix == ".docx":
            return self._read_docx(path)
        return ""

    def _read_txt(self, path: str) -> str:
        with open(path, encoding="utf-8", errors="ignore") as file:
            return file.read()

    def _read_pdf(self, path: str) -> str:
        try:
            import pdfplumber

            text = ""
            with pdfplumber.open(path) as pdf:
                for page in pdf.pages:
                    text += (page.extract_text() or "") + "\n"
            return text
        except ImportError as exc:
            raise RuntimeError(
                "读取 PDF 需要安装 pdfplumber：pip install pdfplumber"
            ) from exc

    def _read_docx(self, path: str) -> str:
        try:
            import docx

            doc = docx.Document(path)
            return "\n".join(paragraph.text for paragraph in doc.paragraphs)
        except ImportError as exc:
            raise RuntimeError(
                "读取 DOCX 需要安装 python-docx：pip install python-docx"
            ) from exc
