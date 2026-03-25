"""
基于真实生成文件的预处理回归测试。

运行方式：
    PYTHONPATH=. pytest tests/test_generated_preprocessing_tables.py -q
"""

from pathlib import Path

import pandas as pd
import pytest

from src.services.data_engine import DataAnalysisEngine
from src.services.data_preprocessor import DataPreprocessor
from tests.preprocessing_case_factory import GENERATED_PREPROCESS_CASES, GeneratedPreprocessCase


def _load_generated_file(file_path: Path) -> pd.DataFrame:
    engine = object.__new__(DataAnalysisEngine)
    return DataAnalysisEngine.load_data(engine, str(file_path))


@pytest.mark.parametrize("case", GENERATED_PREPROCESS_CASES, ids=lambda case: case.name)
def test_generated_dirty_tables_surface_expected_preprocessing_signals(
    tmp_path: Path,
    case: GeneratedPreprocessCase,
) -> None:
    file_path = case.materialize(tmp_path)
    raw_df = _load_generated_file(file_path)

    preprocessor = DataPreprocessor(client=None)
    issues = preprocessor.detect_all_issues(raw_df)
    issue_types = {issue.issue_type for issue in issues}

    for expected_issue_type in case.expected_issue_types:
        assert expected_issue_type in issue_types


@pytest.mark.parametrize("case", GENERATED_PREPROCESS_CASES, ids=lambda case: case.name)
def test_generated_dirty_tables_prepare_with_confirmed_fixes(
    tmp_path: Path,
    case: GeneratedPreprocessCase,
) -> None:
    file_path = case.materialize(tmp_path)
    raw_df = _load_generated_file(file_path)

    preprocessor = DataPreprocessor(client=None)
    cleaned_df, report = preprocessor.prepare(
        raw_df,
        query=case.query,
        use_llm_suggestions=False,
        preprocess_config={
            "checked": True,
            "fixes": list(case.confirmed_fixes),
        },
    )

    assert tuple(map(str, cleaned_df.columns)) == tuple(case.expected_columns)
    assert len(cleaned_df) == case.expected_rows
    case.validator(cleaned_df, report)
