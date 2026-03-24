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
