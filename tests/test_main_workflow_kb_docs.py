from pathlib import Path

import src.main_workflow as main_workflow


class _FakeKBEngine:
    def __init__(self):
        self.deleted_sources = []
        self.stats_calls = 0

    def delete_documents_by_source(self, source: str) -> int:
        self.deleted_sources.append(source)
        return 3

    def get_stats(self):
        self.stats_calls += 1
        return {"document_chunks": 17, "collection": "opsmind_kb_api"}


class _FakeIngestor:
    def __init__(self, engine):
        self.engine = engine
        self.calls = []

    def ingest_file(self, file_path: str, source_name: str = None) -> int:
        self.calls.append({"file_path": file_path, "source_name": source_name})
        return 5


def test_ingest_knowledge_document_replaces_existing_source(monkeypatch, tmp_path):
    core = main_workflow.OpsMindCore(db_path=str(tmp_path / "opsmind.db"))
    kb_file = tmp_path / "员工请假制度.md"
    kb_file.write_text("# 请假制度", encoding="utf-8")

    fake_engine = _FakeKBEngine()
    fake_ingestor = _FakeIngestor(fake_engine)

    monkeypatch.setattr(core, "_ensure_kb_engine", lambda: fake_engine)
    monkeypatch.setattr(main_workflow, "KB_DOCS_DIR", tmp_path)

    import src.services as services
    monkeypatch.setattr(services, "KBIngestor", lambda engine: fake_ingestor)

    result = core.ingest_knowledge_document(str(kb_file), source_name="员工请假制度.md")

    assert result["success"] is True
    assert result["chunks_added"] == 5
    assert result["replaced_chunks_removed"] == 3
    assert result["total_chunks"] == 17
    assert fake_engine.deleted_sources == ["员工请假制度.md"]
    assert fake_ingestor.calls[0]["source_name"] == "员工请假制度.md"


def test_list_knowledge_documents_returns_latest_files_first(monkeypatch, tmp_path):
    core = main_workflow.OpsMindCore(db_path=str(tmp_path / "opsmind.db"))
    kb_dir = tmp_path / "kb_docs"
    kb_dir.mkdir()
    monkeypatch.setattr(main_workflow, "KB_DOCS_DIR", kb_dir)

    older = kb_dir / "older.md"
    newer = kb_dir / "newer.md"
    older.write_text("old", encoding="utf-8")
    newer.write_text("new", encoding="utf-8")

    older.touch()
    newer.touch()

    listing = core.list_knowledge_documents()

    assert [doc["filename"] for doc in listing["documents"]] == ["newer.md", "older.md"]
    assert listing["total_documents"] == 2
    assert listing["has_more"] is False


def test_list_knowledge_documents_supports_search_and_pagination(monkeypatch, tmp_path):
    core = main_workflow.OpsMindCore(db_path=str(tmp_path / "opsmind.db"))
    kb_dir = tmp_path / "kb_docs"
    kb_dir.mkdir()
    monkeypatch.setattr(main_workflow, "KB_DOCS_DIR", kb_dir)

    for name in ["请假制度.md", "报销制度.md", "加班制度.md"]:
        (kb_dir / name).write_text(name, encoding="utf-8")

    listing = core.list_knowledge_documents(search="制度", offset=1, limit=1)

    assert listing["total_documents"] == 3
    assert listing["offset"] == 1
    assert listing["limit"] == 1
    assert len(listing["documents"]) == 1
    assert listing["has_more"] is True


def test_delete_knowledge_document_removes_file_and_vectors(monkeypatch, tmp_path):
    core = main_workflow.OpsMindCore(db_path=str(tmp_path / "opsmind.db"))
    monkeypatch.setattr(main_workflow, "KB_DOCS_DIR", tmp_path)

    fake_engine = _FakeKBEngine()
    monkeypatch.setattr(core, "_ensure_kb_engine", lambda: fake_engine)

    target = tmp_path / "员工请假制度.md"
    target.write_text("doc", encoding="utf-8")

    result = core.delete_knowledge_document("员工请假制度.md")

    assert result["success"] is True
    assert result["removed_chunks"] == 3
    assert not target.exists()
    assert fake_engine.deleted_sources == ["员工请假制度.md"]
