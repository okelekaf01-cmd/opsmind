import json
from types import SimpleNamespace

import src.router as router


class _FakeCompletions:
    def __init__(self, content: str):
        self._content = content

    def create(self, **kwargs):
        return SimpleNamespace(
            choices=[
                SimpleNamespace(
                    message=SimpleNamespace(content=self._content)
                )
            ]
        )


class _FakeClient:
    def __init__(self, content: str):
        self.chat = SimpleNamespace(completions=_FakeCompletions(content))


def test_route_query_marks_pure_rag_with_kb_only(monkeypatch):
    payload = json.dumps({"primary": "RAG", "domain": None, "logic": None}, ensure_ascii=False)
    monkeypatch.setattr(router, "_get_client", lambda: _FakeClient(payload))

    result = router.route_query("公司的请假流程是什么？")

    assert result["primary"] == "RAG"
    assert result["needs_kb"] is True
    assert result["needs_data"] is False
    assert result["mix_mode"] is None
    assert result["route_reason"] == "model_primary_rag"


def test_route_query_marks_pure_data_with_data_only(monkeypatch):
    payload = json.dumps(
        {"primary": "DATA", "domain": "FINANCE", "logic": "TREND"},
        ensure_ascii=False,
    )
    monkeypatch.setattr(router, "_get_client", lambda: _FakeClient(payload))

    result = router.route_query("分析本月销售趋势")

    assert result["primary"] == "DATA"
    assert result["domain"] == "FINANCE"
    assert result["logic"] == "TREND"
    assert result["needs_kb"] is False
    assert result["needs_data"] is True
    assert result["mix_mode"] is None
    assert result["route_reason"] == "model_primary_data"


def test_route_query_marks_obvious_policy_guided_analysis_as_mixed(monkeypatch):
    payload = json.dumps(
        {"primary": "DATA", "domain": "FINANCE", "logic": "QUALITY"},
        ensure_ascii=False,
    )
    monkeypatch.setattr(router, "_get_client", lambda: _FakeClient(payload))

    result = router.route_query("按照报销制度检查这张报销表有没有超标项")

    assert result["primary"] == "DATA"
    assert result["needs_kb"] is True
    assert result["needs_data"] is True
    assert result["mix_mode"] == "kb_then_data"
    assert result["route_reason"] == "query_requests_policy_guided_analysis"
    assert result["confidence"] >= 0.9


def test_route_query_marks_data_then_policy_checks_as_mixed(monkeypatch):
    payload = json.dumps(
        {"primary": "DATA", "domain": "HR", "logic": "QUALITY"},
        ensure_ascii=False,
    )
    monkeypatch.setattr(router, "_get_client", lambda: _FakeClient(payload))

    result = router.route_query("先分析这份考勤表里的异常，再判断是否符合请假制度")

    assert result["needs_kb"] is True
    assert result["needs_data"] is True
    assert result["mix_mode"] == "data_then_kb"
    assert result["route_reason"] == "query_requests_data_first_then_policy_check"
