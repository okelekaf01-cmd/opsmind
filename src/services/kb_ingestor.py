"""
知识库文档入库工具（KBIngestor）
支持 .txt / .md / .pdf / .docx 文件，自动分块后写入 ChromaKBEngine

用法示例：
    from src.services.chroma_engine import ChromaKBEngine
    from src.services.kb_ingestor import KBIngestor

    engine = ChromaKBEngine()
    ingestor = KBIngestor(engine)

    # 导入单个文件
    ingestor.ingest_file("docs/请假制度.txt")

    # 批量导入目录
    ingestor.ingest_directory("docs/")
"""

import os
import re
import hashlib
import logging
from typing import List, Optional
from pathlib import Path

logger = logging.getLogger(__name__)


class KBIngestor:
    """
    文档分块 + 向量入库工具

    分块策略：段落优先分块，超长段落再回退到句子/字符滑窗
    支持格式：.txt / .md / .pdf（需 pdfplumber）/ .docx（需 python-docx）
    """

    SUPPORTED_EXTENSIONS = {".txt", ".md", ".pdf", ".docx"}

    def __init__(self, chroma_engine, chunk_size: int = 500, overlap: int = 50):
        """
        Args:
            chroma_engine: ChromaKBEngine 实例
            chunk_size: 每个文档块的目标最大字符数
            overlap: 超长段落回退为字符滑窗时的重叠字符数
        """
        self.engine = chroma_engine
        self.chunk_size = chunk_size
        self.overlap = overlap

    # ─────────────────────────────────────────────────────────────────────────
    # 公开接口
    # ─────────────────────────────────────────────────────────────────────────

    def ingest_file(self,
                    file_path: str,
                    source_name: Optional[str] = None) -> int:
        """
        导入单个文件到知识库

        Args:
            file_path: 文件路径
            source_name: 来源标签（默认取文件名），会写入 Chroma metadata

        Returns:
            成功入库的文档块数量

        Raises:
            FileNotFoundError: 文件不存在
            ValueError: 不支持的文件格式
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
        text = self._read_file(file_path, suffix)

        if not text or not text.strip():
            logger.warning(f"文件内容为空，跳过: {file_path}")
            return 0

        chunks = self._chunk_text(text)
        metadatas = [
            {"source": source, "file": file_path, "chunk_index": i}
            for i in range(len(chunks))
        ]
        ids = self._build_chunk_ids(file_path, len(chunks))

        count = self.engine.add_documents(chunks, metadatas, ids)
        logger.info(f"[{source}] 入库完成：{count} 块")
        return count

    def ingest_directory(self,
                         dir_path: str,
                         extensions: Optional[List[str]] = None) -> int:
        """
        批量导入目录下所有支持格式的文档

        Args:
            dir_path: 目录路径
            extensions: 指定扩展名列表，默认全部支持格式

        Returns:
            总入库块数
        """
        allowed = set(extensions or self.SUPPORTED_EXTENSIONS)
        total = 0

        for root, _, files in os.walk(dir_path):
            for fname in sorted(files):
                if Path(fname).suffix.lower() in allowed:
                    fpath = os.path.join(root, fname)
                    try:
                        total += self.ingest_file(fpath)
                    except Exception as e:
                        logger.error(f"导入失败 [{fname}]: {e}")

        logger.info(f"目录入库完成：共 {total} 块（路径: {dir_path}）")
        return total

    # ─────────────────────────────────────────────────────────────────────────
    # 内部方法
    # ─────────────────────────────────────────────────────────────────────────

    def _chunk_text(self, text: str) -> List[str]:
        """段落优先分块；超长段落回退到句子聚合和字符滑窗。"""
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
        """优先按句子聚合，仍过长时回退到字符滑窗。"""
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
        """兜底字符滑窗，保留 overlap 上下文。"""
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

    def _build_chunk_ids(self, file_path: str, chunk_count: int) -> List[str]:
        """
        为文档块生成稳定且不依赖 basename 的唯一 ID。

        仅使用文件 basename 会导致不同目录下的同名文件产生重复 chunk ID，
        在向量库中被视为同一文档块而写入失败。这里改为基于规范化绝对路径做哈希，
        既能避免跨目录冲突，又保持同一文件的 ID 稳定。
        """
        normalized_path = os.path.normcase(os.path.abspath(file_path))
        file_hash = hashlib.sha1(normalized_path.encode("utf-8")).hexdigest()[:12]
        return [f"doc_{file_hash}_chunk_{i}" for i in range(chunk_count)]

    def _read_file(self, path: str, suffix: str) -> str:
        if suffix in (".txt", ".md"):
            return self._read_txt(path)
        elif suffix == ".pdf":
            return self._read_pdf(path)
        elif suffix == ".docx":
            return self._read_docx(path)
        return ""

    def _read_txt(self, path: str) -> str:
        with open(path, encoding="utf-8", errors="ignore") as f:
            return f.read()

    def _read_pdf(self, path: str) -> str:
        try:
            import pdfplumber
            text = ""
            with pdfplumber.open(path) as pdf:
                for page in pdf.pages:
                    text += (page.extract_text() or "") + "\n"
            return text
        except ImportError:
            raise RuntimeError(
                "读取 PDF 需要安装 pdfplumber：pip install pdfplumber"
            )

    def _read_docx(self, path: str) -> str:
        try:
            import docx
            doc = docx.Document(path)
            return "\n".join(p.text for p in doc.paragraphs)
        except ImportError:
            raise RuntimeError(
                "读取 DOCX 需要安装 python-docx：pip install python-docx"
            )
