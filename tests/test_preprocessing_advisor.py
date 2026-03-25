from typing import Any, Dict, List, Optional, Union

import pandas as pd

from src.main_workflow import IntentType, OpsMindCore
from src.services.data_preprocessor import DataIssue, DataPreprocessor, IssueType


class FakePreprocessor:
    def __init__(
        self,
        issues: Union[List[DataIssue], List[List[DataIssue]], None] = None,
        evaluated: Union[List[Dict[str, Any]], List[List[Dict[str, Any]]], None] = None,
        validation: Optional[Dict[str, Any]] = None,
    ):
        issues = issues or []
        evaluated = evaluated or []
        self._issues_batches = issues if issues and isinstance(issues[0], list) else [issues]  # type: ignore[index]
        self._evaluated_batches = evaluated if evaluated and isinstance(evaluated[0], list) else [evaluated]  # type: ignore[index]
        self._validation = validation or {
            "decision": "ask_user",
            "confidence": 0.0,
            "reason": "需要用户确认",
        }
        self._detect_index = 0
        self._evaluate_index = 0

    def llm_diagnose_and_evaluate(self, df: pd.DataFrame, query: str):
        batch = self._evaluated_batches[min(self._evaluate_index, len(self._evaluated_batches) - 1)]
        self._evaluate_index += 1
        normalized = []
        for item in batch:
            next_item = dict(item)
            if next_item.get("decision") == "apply":
                next_item["decision"] = "auto"
            normalized.append(next_item)
        return normalized

    def detect_all_issues(self, df: pd.DataFrame) -> List[DataIssue]:
        batch = self._issues_batches[min(self._detect_index, len(self._issues_batches) - 1)]
        self._detect_index += 1
        return list(batch)

    def llm_evaluate_issues(self, df: pd.DataFrame, query: str, issues: List[DataIssue]) -> List[Dict[str, Any]]:
        batch = self._evaluated_batches[min(self._evaluate_index, len(self._evaluated_batches) - 1)]
        self._evaluate_index += 1
        return list(batch)

    def llm_validate_trial_fix_result(
        self,
        query: str,
        original_df: pd.DataFrame,
        trial_df: pd.DataFrame,
        issues: List[Dict[str, Any]],
    ) -> Dict[str, Any]:
        return dict(self._validation)

    def apply_preprocess_fixes(
        self,
        df: pd.DataFrame,
        preprocess_config: Optional[Dict[str, Any]],
    ):
        return df.copy(), {"applied": list((preprocess_config or {}).get("fixes", []) or [])}

    def normalize_validation_confidence(self, decision: str, confidence: Any) -> float:
        value = float(confidence or 0.0)
        if decision == "accept":
            return value
        if decision == "ask_user":
            return min(value, 0.68) if value > 0 else 0.55
        return value

    def normalize_validation_reason(self, reason: Any) -> str:
        return str(reason or "").strip()


class FakeDataEngine:
    def __init__(self, df: pd.DataFrame, preprocessor: FakePreprocessor):
        self.df = df
        self.preprocessor = preprocessor
        self.runtime_preprocess_config: Optional[Dict[str, Any]] = None
        self.runtime_table_config: Optional[Dict[str, Any]] = None

    def load_data(self, file_path: str) -> pd.DataFrame:
        return self.df.copy()

    def set_preprocess_config(self, config: Optional[Dict[str, Any]]) -> None:
        self.runtime_preprocess_config = config

    def set_table_config(self, config: Optional[Dict[str, Any]]) -> None:
        self.runtime_table_config = config


def _advisor_issue(
    issue_type: str,
    user_message: str,
    params: Optional[Dict[str, Any]],
    confidence: float,
    *,
    decision: str,
    columns_explanation: Optional[str] = None,
) -> Dict[str, Any]:
    payload: Dict[str, Any] = {
        "issue_type": issue_type,
        "user_message": user_message,
        "params": params,
        "confidence": confidence,
        "decision": decision,
    }
    if columns_explanation is not None:
        payload["columns_explanation"] = columns_explanation
    return payload


def test_detect_all_issues_finds_wide_table_subtotal_and_unit() -> None:
    df = pd.DataFrame(
        {
            "地区": ["华东", "华南", "合计"],
            "销售额（万元）": [120, 88, 208],
            "2021": [100, 70, 170],
            "2022": [110, 80, 190],
            "2023": [120, 88, 208],
        }
    )

    preprocessor = DataPreprocessor(client=None)
    issues = preprocessor.detect_all_issues(df)
    issue_types = {issue.issue_type for issue in issues}

    assert IssueType.WIDE_TABLE in issue_types
    assert IssueType.SUBTOTAL_ROWS in issue_types
    assert IssueType.UNIT_IN_COLNAME in issue_types


def test_prepare_applies_preprocess_config_with_subtotal_and_wide_table() -> None:
    df = pd.DataFrame(
        {
            "地区": ["华东", "华南", "合计"],
            "2021": [100, 70, 170],
            "2022": [110, 80, 190],
            "2023": [120, 88, 208],
        }
    )
    preprocessor = DataPreprocessor(client=None)

    cleaned_df, report = preprocessor.prepare(
        df,
        query="分析各地区近三年趋势",
        use_llm_suggestions=False,
        preprocess_config={
            "checked": True,
            "fixes": [
                {"type": IssueType.SUBTOTAL_ROWS, "row_indices": [2]},
                {
                    "type": IssueType.WIDE_TABLE,
                    "action": "melt",
                    "id_vars": ["地区"],
                    "value_vars": ["2021", "2022", "2023"],
                    "var_name": "年份",
                    "value_name": "销售额",
                    "drop_cols": [],
                },
            ],
            "pending_fixes": [],
        },
    )

    assert list(cleaned_df.columns) == ["地区", "年份", "销售额"]
    assert cleaned_df["地区"].nunique() == 2
    assert "issue_fixes" in report
    assert report["issue_fixes"]["applied"][0]["issue_type"] == IssueType.SUBTOTAL_ROWS


def test_check_and_advise_preprocessing_asks_user_when_trial_fix_still_ambiguous(tmp_path) -> None:
    core = OpsMindCore(db_path=str(tmp_path / "opsmind.db"))
    data_file = tmp_path / "report.csv"
    data_file.write_text("地区,2021,2022,2023\n华东,100,110,120\n", encoding="utf-8")

    evaluated = [[
        _advisor_issue(
            IssueType.SUBTOTAL_ROWS,
            "检测到合计行，系统会先自动移除，避免重复统计。",
            {"row_indices": [2]},
            0.95,
            decision="auto",
        ),
        _advisor_issue(
            IssueType.WIDE_TABLE,
            "检测到宽表格式，我先试做了一版长表转换，但还需要你确认是否按这版理解源表。",
            {
                "action": "melt",
                "id_vars": ["地区"],
                "value_vars": ["2021", "2022", "2023"],
                "var_name": "年份",
                "value_name": "值",
                "drop_cols": [],
            },
            0.78,
            decision="ask",
            columns_explanation="地区保持为维度；年份列转为行。",
        ),
    ]]
    fake_engine = FakeDataEngine(
        df=pd.DataFrame({"地区": ["华东"], "2021": [100], "2022": [110], "2023": [120]}),
        preprocessor=FakePreprocessor(
            [],
            evaluated,
            validation={"decision": "ask_user", "confidence": 0.42, "reason": "仍有歧义"},
        ),
    )

    core.set_uploaded_file(str(data_file), core.current_session_id)
    core._ensure_data_engine = lambda: fake_engine  # type: ignore[method-assign]

    payload = core._check_and_advise_preprocessing(
        file_path=str(data_file),
        query="分析近三年各地区趋势",
        session_id=core.current_session_id,
    )

    assert payload is not None
    assert len(payload["auto_applied"]) == 1
    assert len(payload["ask_issues"]) == 1
    assert payload["requires_confirmation"] is True

    saved = core._get_session_preprocess_config(core.current_session_id)
    assert saved is not None
    assert saved["checked"] is True
    assert saved["fixes"][0]["issue_type"] == IssueType.SUBTOTAL_ROWS
    assert len(saved["pending_confirmations"]) == 1
    assert saved["requires_confirmation"] is True
    assert fake_engine.runtime_preprocess_config is not None
    assert fake_engine.runtime_preprocess_config["fixes"][0]["issue_type"] == IssueType.SUBTOTAL_ROWS
    assert fake_engine.runtime_table_config is None


def test_check_and_advise_preprocessing_persists_auto_fix_without_confirmation(tmp_path) -> None:
    core = OpsMindCore(db_path=str(tmp_path / "opsmind.db"))
    data_file = tmp_path / "report.csv"
    data_file.write_text("地区,2021,2022,2023\n华东,100,110,120\n", encoding="utf-8")

    evaluated = [[
        _advisor_issue(
            IssueType.WIDE_TABLE,
            "检测到宽表格式，系统先试做了一版整理，并判断这版可以直接沿用。",
            {
                "action": "melt",
                "id_vars": ["地区"],
                "value_vars": ["2021", "2022", "2023"],
                "var_name": "年份",
                "value_name": "值",
                "drop_cols": [],
            },
            0.78,
            decision="auto",
            columns_explanation="地区保持为维度；年份列转为行。",
        ),
    ]]
    fake_engine = FakeDataEngine(
        df=pd.DataFrame({"地区": ["华东"], "2021": [100], "2022": [110], "2023": [120]}),
        preprocessor=FakePreprocessor(
            [],
            evaluated,
            validation={"decision": "accept", "confidence": 0.86, "reason": "试做结果已经足够清晰"},
        ),
    )

    core.set_uploaded_file(str(data_file), core.current_session_id)
    core._ensure_data_engine = lambda: fake_engine  # type: ignore[method-assign]

    payload = core._check_and_advise_preprocessing(
        file_path=str(data_file),
        query="分析近三年各地区趋势",
        session_id=core.current_session_id,
    )

    assert payload is not None
    assert payload["requires_confirmation"] is False
    assert len(payload["auto_applied"]) == 1
    assert payload["ask_issues"] == []
    saved = core._get_session_preprocess_config(core.current_session_id)
    assert saved is not None
    assert saved["requires_confirmation"] is False
    assert saved["fixes"][0]["issue_type"] == IssueType.WIDE_TABLE


def test_update_preprocess_fix_confirm_and_revert_wide_table_fix(tmp_path) -> None:
    core = OpsMindCore(db_path=str(tmp_path / "opsmind.db"))
    session_id = core.current_session_id
    core._save_session_preprocess_config(
        session_id,
        {
            "checked": True,
            "fixes": [],
            "pending_confirmations": [
                {
                    "issue_type": IssueType.WIDE_TABLE,
                    "user_message": "请确认宽表转换方案。",
                    "params": {
                        "action": "melt",
                        "id_vars": ["地区"],
                        "value_vars": ["2021", "2022", "2023"],
                        "var_name": "年份",
                        "value_name": "值",
                        "drop_cols": [],
                    },
                    "confidence": 0.88,
                }
            ],
        },
    )

    assert core.update_preprocess_fix(
        session_id,
        IssueType.WIDE_TABLE,
        "confirm",
        {
            "action": "melt",
            "id_vars": ["地区"],
            "value_vars": ["2021", "2022", "2023"],
            "var_name": "年份",
            "value_name": "值",
            "drop_cols": [],
        },
    )

    promoted = core._get_session_preprocess_config(session_id)
    assert promoted is not None
    assert promoted["pending_fixes"] == []
    assert promoted["fixes"][0]["issue_type"] == IssueType.WIDE_TABLE
    assert core._get_session_table_config(session_id)["action"] == "melt"

    assert core.update_preprocess_fix(session_id, IssueType.WIDE_TABLE, "revert", None)
    cleared = core._get_session_preprocess_config(session_id)
    assert cleared is not None
    assert cleared["fixes"] == []
    assert core._get_session_table_config(session_id) is None


def test_process_query_waits_for_user_confirmation_before_continuing_analysis(monkeypatch, tmp_path) -> None:
    core = OpsMindCore(db_path=str(tmp_path / "opsmind.db"))
    data_file = tmp_path / "report.csv"
    data_file.write_text("地区,2021,2022\n华东,100,110\n", encoding="utf-8")
    core.set_uploaded_file(str(data_file), core.current_session_id)

    monkeypatch.setattr(
        core,
        "recognize_intent",
        lambda query: (
            IntentType.DATA,
            {
                "primary": "DATA",
                "domain": "FINANCE",
                "logic": "TREND",
                "needs_kb": False,
                "needs_data": True,
                "mix_mode": None,
            },
        ),
    )

    monkeypatch.setattr(
        core,
        "_check_and_advise_preprocessing",
        lambda **kwargs: {
            "auto_applied": [],
            "ask_issues": [
                {
                    "issue_type": "wide_table",
                    "user_message": "我先试做了一版长表转换，但还需要你确认对源表的理解是否正确。",
                    "params": {"action": "melt"},
                    "confidence": 0.72,
                }
            ],
            "inform_issues": [],
            "requires_confirmation": True,
        },
    )
    monkeypatch.setattr(
        core,
        "_ensure_agent",
        lambda: (_ for _ in ()).throw(AssertionError("需要确认时不应继续进入 agent")),
    )

    result = core.process_query("分析这份数据")

    assert result["status"] == "waiting"
    assert result["type"] == "预处理确认"
    assert result["preprocessing_issues"]["requires_confirmation"] is True


def test_staged_preprocessing_does_not_surface_conflicting_followup_issue_from_original_table(tmp_path) -> None:
    core = OpsMindCore(db_path=str(tmp_path / "opsmind.db"))
    data_file = tmp_path / "report.csv"
    data_file.write_text("地区,2009,2010,2011\n北京,1,2,3\n", encoding="utf-8")

    fake_engine = FakeDataEngine(
        df=pd.DataFrame({"地区": ["北京"], "2009": [1], "2010": [2], "2011": [3]}),
        preprocessor=FakePreprocessor(
            evaluated=[
                [
                    _advisor_issue(
                        IssueType.WIDE_TABLE,
                        "检测到宽表格式，这版转换结果已经足够可靠，可以直接用于后续分析。",
                        {
                            "action": "melt",
                            "id_vars": ["地区"],
                            "value_vars": ["2009", "2010", "2011"],
                            "var_name": "年份",
                            "value_name": "值",
                            "drop_cols": [],
                        },
                        0.9,
                        decision="auto",
                    )
                ]
            ],
        ),
    )

    core.set_uploaded_file(str(data_file), core.current_session_id)
    core._ensure_data_engine = lambda: fake_engine  # type: ignore[method-assign]

    payload = core._check_and_advise_preprocessing(
        file_path=str(data_file),
        query="分析近三年趋势",
        session_id=core.current_session_id,
    )

    assert payload is not None
    assert payload["ask_issues"] == []
    assert payload["inform_issues"] == []
    assert len(payload["auto_applied"]) == 1


def test_check_and_advise_preprocessing_apply_decision_does_not_block_analysis(tmp_path) -> None:
    core = OpsMindCore(db_path=str(tmp_path / "opsmind.db"))
    data_file = tmp_path / "report.csv"
    data_file.write_text("地区,2021,2022,2023\n华东,100,110,120\n", encoding="utf-8")

    fake_engine = FakeDataEngine(
        df=pd.DataFrame({"地区": ["华东"], "2021": [100], "2022": [110], "2023": [120]}),
        preprocessor=FakePreprocessor(
            evaluated=[[
                _advisor_issue(
                    IssueType.WIDE_TABLE,
                    "检测到宽表格式，建议直接按这版长表结果继续分析。",
                    {
                        "action": "melt",
                        "id_vars": ["地区"],
                        "value_vars": ["2021", "2022", "2023"],
                        "var_name": "年份",
                        "value_name": "值",
                        "drop_cols": [],
                    },
                    0.83,
                    decision="auto",
                    columns_explanation="地区保持为维度；年份列转为行。",
                )
            ]],
        ),
    )

    core.set_uploaded_file(str(data_file), core.current_session_id)
    core._ensure_data_engine = lambda: fake_engine  # type: ignore[method-assign]

    payload = core._check_and_advise_preprocessing(
        file_path=str(data_file),
        query="分析近三年各地区趋势",
        session_id=core.current_session_id,
    )

    assert payload is None or payload.get("requires_confirmation") is False
    saved = core._get_session_preprocess_config(core.current_session_id)
    assert saved is not None
    assert saved["requires_confirmation"] is False
    assert saved["fixes"][0]["issue_type"] == IssueType.WIDE_TABLE
    assert fake_engine.runtime_preprocess_config is not None
    assert fake_engine.runtime_preprocess_config["fixes"][0]["issue_type"] == IssueType.WIDE_TABLE
