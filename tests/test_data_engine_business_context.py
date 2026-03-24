import pandas as pd

from src.services.data_engine import DataAnalysisEngine


class _FakeResponse:
    def __init__(self, content: str):
        self.choices = [type("Choice", (), {"message": type("Message", (), {"content": content})()})()]


class _RecordingCompletions:
    def __init__(self):
        self.calls = []

    def create(self, **kwargs):
        self.calls.append(kwargs)
        return _FakeResponse("分析完成")


class _RecordingChat:
    def __init__(self):
        self.completions = _RecordingCompletions()


class _RecordingClient:
    def __init__(self):
        self.chat = _RecordingChat()


def test_analyze_forwards_business_context(monkeypatch):
    engine = object.__new__(DataAnalysisEngine)

    forwarded = {}

    def fake_plan_analysis(file_path, query, domain=None, logic=None, business_context=None):
        forwarded["plan_business_context"] = business_context
        return {
            "success": True,
            "chart_plan": {"chart_types": [], "binned_columns": [], "column_mappings": {}, "config_file": None},
            "table_plan": {"table_types": [], "column_mappings": {}, "config_file": None},
        }

    def fake_execute_analysis(
        file_path,
        query,
        chart_plan,
        table_plan,
        domain=None,
        logic=None,
        business_context=None,
    ):
        forwarded["execute_business_context"] = business_context
        return {"status": "success", "response": "ok", "chart_files": []}

    monkeypatch.setattr(engine, "plan_analysis", fake_plan_analysis)
    monkeypatch.setattr(engine, "execute_analysis", fake_execute_analysis)

    result = DataAnalysisEngine.analyze(
        engine,
        "demo.csv",
        "按制度检查数据",
        domain="FINANCE",
        logic="COMPARISON",
        business_context="报销上限 5000 元，超额需审批",
    )

    assert result["status"] == "success"
    assert forwarded["plan_business_context"] == "报销上限 5000 元，超额需审批"
    assert forwarded["execute_business_context"] == "报销上限 5000 元，超额需审批"


def test_generate_chart_analysis_includes_business_context_in_prompt():
    engine = object.__new__(DataAnalysisEngine)
    engine.client = _RecordingClient()

    df = pd.DataFrame({"金额": [1200, 3600], "部门": ["市场", "销售"]})
    data_summary = {
        "rows": len(df),
        "columns": len(df.columns),
        "column_names": list(df.columns),
        "basic_stats": df.describe(include="all").to_string(),
    }

    result = DataAnalysisEngine._generate_chart_analysis(
        engine,
        query="结合制度分析哪些记录异常",
        df=df,
        chart_files=[],
        tables=[],
        data_summary=data_summary,
        business_context="制度要求：单笔金额超过3000元需要主管审批。",
    )

    assert result == "分析完成"

    create_call = engine.client.chat.completions.calls[0]
    prompt = create_call["messages"][0]["content"] + "\n" + create_call["messages"][1]["content"]
    assert "业务规则与口径上下文" in prompt
    assert "单笔金额超过3000元需要主管审批" in prompt
