from pathlib import Path

from src.services.kb_ingestor import KBIngestor


class DuplicateAwareEngine:
    def __init__(self):
        self.seen_ids = set()
        self.calls = []

    def add_documents(self, chunks, metadatas, ids):
        duplicated = self.seen_ids.intersection(ids)
        if duplicated:
            raise ValueError(f"duplicate ids: {sorted(duplicated)}")
        self.seen_ids.update(ids)
        self.calls.append({
            "chunks": chunks,
            "metadatas": metadatas,
            "ids": ids,
        })
        return len(chunks)


def test_ingest_directory_allows_duplicate_basenames_in_different_directories(tmp_path):
    docs_a = tmp_path / "docs_a"
    docs_b = tmp_path / "docs_b"
    docs_a.mkdir()
    docs_b.mkdir()

    first = docs_a / "财务报销流程.md"
    second = docs_b / "财务报销流程.md"
    first.write_text("alpha", encoding="utf-8")
    second.write_text("beta", encoding="utf-8")

    engine = DuplicateAwareEngine()
    ingestor = KBIngestor(engine, chunk_size=100, overlap=10)

    total = ingestor.ingest_directory(str(tmp_path), extensions=[".md"])

    assert total == 2
    assert len(engine.calls) == 2

    first_call, second_call = engine.calls
    assert first_call["metadatas"][0]["source"] == "财务报销流程.md"
    assert second_call["metadatas"][0]["source"] == "财务报销流程.md"
    assert first_call["ids"][0] != second_call["ids"][0]


def test_build_chunk_ids_is_stable_per_file_path(tmp_path):
    doc = tmp_path / "制度.md"
    doc.write_text("hello world", encoding="utf-8")

    ingestor = KBIngestor(DuplicateAwareEngine(), chunk_size=100, overlap=10)

    ids_once = ingestor._build_chunk_ids(str(doc), 2)
    ids_twice = ingestor._build_chunk_ids(str(doc), 2)

    assert ids_once == ids_twice
    assert ids_once[0] != ids_once[1]
    assert all(chunk_id.startswith("doc_") for chunk_id in ids_once)


def test_chunk_text_preserves_paragraph_boundaries_when_paragraphs_fit():
    ingestor = KBIngestor(DuplicateAwareEngine(), chunk_size=20, overlap=5)
    text = "第一段内容。\n\n第二段内容。"

    chunks = ingestor._chunk_text(text)

    assert chunks == ["第一段内容。\n\n第二段内容。"]


def test_chunk_text_uses_fallback_for_long_paragraph_without_exceeding_limit():
    ingestor = KBIngestor(DuplicateAwareEngine(), chunk_size=12, overlap=3)
    paragraph = "这是一个超长段落，没有空行分隔，但需要被拆成多个片段来避免语义直接丢失。"

    chunks = ingestor._chunk_text(paragraph)

    assert len(chunks) > 1
    assert all(chunk.strip() for chunk in chunks)
    assert all(len(chunk) <= ingestor.chunk_size for chunk in chunks)


def test_chunk_text_keeps_order_and_skips_empty_chunks_when_merging_short_paragraphs():
    ingestor = KBIngestor(DuplicateAwareEngine(), chunk_size=16, overlap=4)
    text = "甲。\n\n\n\n乙。\n\n丙。"

    chunks = ingestor._chunk_text(text)

    assert chunks == ["甲。\n\n乙。\n\n丙。"]
    assert all(chunk.strip() for chunk in chunks)
