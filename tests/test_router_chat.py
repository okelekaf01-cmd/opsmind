import src.router as router


def test_simple_greeting_is_recognized_as_chat_without_model_call(monkeypatch):
    def fail():
        raise AssertionError("simple chat should not require model classification")

    monkeypatch.setattr(router, "_get_client", fail)
    result = router.classify_query("你好")

    assert result.primary == "CHAT"
    assert result.domain is None
    assert result.logic is None
    assert result.needs_kb is False
    assert result.needs_data is False
    assert result.mix_mode is None
    assert result.route_reason == "simple_chat_fast_path"
    assert result.confidence >= 0.95


def test_data_keyword_is_not_mistaken_for_simple_chat():
    assert router.looks_like_simple_chat_query("你好") is True
    assert router.looks_like_simple_chat_query("分析本月销售数据") is False
    assert router.looks_like_simple_chat_query("公司的请假流程是什么") is False
