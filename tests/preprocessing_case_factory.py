from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Dict, List, Sequence

import pandas as pd

from src.services.data_preprocessor import IssueType


@dataclass(frozen=True)
class GeneratedPreprocessCase:
    name: str
    extension: str
    query: str
    expected_issue_types: Sequence[str]
    confirmed_fixes: Sequence[Dict[str, object]]
    expected_columns: Sequence[str]
    expected_rows: int
    writer: Callable[[Path], None]
    validator: Callable[[pd.DataFrame, Dict[str, object]], None]

    def materialize(self, tmp_path: Path) -> Path:
        file_path = tmp_path / f"{self.name}.{self.extension}"
        self.writer(file_path)
        return file_path


def _write_wide_sales_csv(path: Path) -> None:
    df = pd.DataFrame(
        {
            "地区": ["华东", "华南", "华北", "合计"],
            "2021": [100, 80, 60, 240],
            "2022": [110, 86, 68, 264],
            "2023": [125, 93, 72, 290],
        }
    )
    df.to_csv(path, index=False)


def _validate_wide_sales(cleaned_df: pd.DataFrame, report: Dict[str, object]) -> None:
    assert tuple(cleaned_df.columns) == ("地区", "年份", "销售额")
    assert cleaned_df["地区"].nunique() == 3
    assert set(cleaned_df["年份"].astype(int).tolist()) == {2021, 2022, 2023}
    issue_fixes = report["issue_fixes"]  # type: ignore[index]
    applied_types = [item["issue_type"] for item in issue_fixes["applied"]]  # type: ignore[index]
    assert applied_types == [IssueType.SUBTOTAL_ROWS, IssueType.WIDE_TABLE]


def _write_unit_missing_csv(path: Path) -> None:
    df = pd.DataFrame(
        {
            "部门": ["市场", "销售", "行政", "财务"],
            "报销金额（元）": ["1200", "3500", "800", "1500"],
            "备注": ["—", "需补票", "正常", "正常"],
        }
    )
    df.to_csv(path, index=False)


def _validate_unit_missing(cleaned_df: pd.DataFrame, report: Dict[str, object]) -> None:
    assert "报销金额" in cleaned_df.columns
    assert "报销金额（元）" not in cleaned_df.columns
    assert cleaned_df["报销金额"].dtype.kind in {"i", "u", "f"}
    assert not cleaned_df["备注"].astype(str).str.contains("—").any()
    issue_fixes = report["issue_fixes"]  # type: ignore[index]
    applied_types = {item["issue_type"] for item in issue_fixes["applied"]}  # type: ignore[index]
    assert applied_types == {IssueType.UNIT_IN_COLNAME, IssueType.SPECIAL_MISSING}


def _write_metadata_excel(path: Path) -> None:
    rows = [
        ["运营月报（内部）", None, None],
        ["部门", "支出金额", "说明"],
        ["市场", "1200", "线上投放"],
        ["销售", "3500", "差旅报销"],
        ["行政", "900", "办公耗材"],
    ]
    pd.DataFrame(rows).to_excel(path, index=False, header=False)


def _validate_metadata(cleaned_df: pd.DataFrame, report: Dict[str, object]) -> None:
    assert tuple(cleaned_df.columns) == ("部门", "支出金额", "说明")
    assert len(cleaned_df) == 3
    assert cleaned_df["支出金额"].dtype.kind in {"i", "u", "f"}
    issue_fixes = report["issue_fixes"]  # type: ignore[index]
    applied_types = [item["issue_type"] for item in issue_fixes["applied"]]  # type: ignore[index]
    assert applied_types == [IssueType.METADATA_ROWS]


def _write_transposed_csv(path: Path) -> None:
    df = pd.DataFrame(
        {
            "指标": ["员工数", "人均产出"],
            "2024-01": [21, 11.2],
            "2024-02": [22, 11.8],
            "2024-03": [22, 12.1],
            "2024-04": [23, 12.4],
            "2024-05": [24, 12.8],
            "2024-06": [24, 13.0],
        }
    )
    df.to_csv(path, index=False)


def _validate_transposed(cleaned_df: pd.DataFrame, report: Dict[str, object]) -> None:
    assert tuple(cleaned_df.columns) == ("指标", "员工数", "人均产出")
    assert len(cleaned_df) == 6
    assert cleaned_df["员工数"].dtype.kind in {"i", "u", "f"}
    issue_fixes = report["issue_fixes"]  # type: ignore[index]
    applied_types = [item["issue_type"] for item in issue_fixes["applied"]]  # type: ignore[index]
    assert applied_types == [IssueType.TRANSPOSED]


GENERATED_PREPROCESS_CASES: List[GeneratedPreprocessCase] = [
    GeneratedPreprocessCase(
        name="wide_sales_with_subtotal",
        extension="csv",
        query="分析各地区近三年销售趋势",
        expected_issue_types=(IssueType.WIDE_TABLE, IssueType.SUBTOTAL_ROWS),
        confirmed_fixes=(
            {"issue_type": IssueType.SUBTOTAL_ROWS, "params": {"row_indices": [3]}},
            {
                "issue_type": IssueType.WIDE_TABLE,
                "params": {
                    "id_vars": ["地区"],
                    "value_vars": ["2021", "2022", "2023"],
                    "var_name": "年份",
                    "value_name": "销售额",
                },
            },
        ),
        expected_columns=("地区", "年份", "销售额"),
        expected_rows=9,
        writer=_write_wide_sales_csv,
        validator=_validate_wide_sales,
    ),
    GeneratedPreprocessCase(
        name="expense_with_unit_and_missing",
        extension="csv",
        query="统计各部门报销金额并检查备注缺失",
        expected_issue_types=(IssueType.UNIT_IN_COLNAME, IssueType.SPECIAL_MISSING),
        confirmed_fixes=(
            {
                "issue_type": IssueType.UNIT_IN_COLNAME,
                "params": {
                    "mapping": {
                        "报销金额（元）": {
                            "clean_name": "报销金额",
                            "unit": "元",
                        }
                    }
                },
            },
            {
                "issue_type": IssueType.SPECIAL_MISSING,
                "params": {
                    "columns": {
                        "备注": {
                            "markers": ["—"],
                        }
                    }
                },
            },
        ),
        expected_columns=("部门", "报销金额", "备注"),
        expected_rows=4,
        writer=_write_unit_missing_csv,
        validator=_validate_unit_missing,
    ),
    GeneratedPreprocessCase(
        name="sheet_with_metadata_rows",
        extension="xlsx",
        query="分析各部门支出金额",
        expected_issue_types=(IssueType.METADATA_ROWS,),
        confirmed_fixes=(
            {
                "issue_type": IssueType.METADATA_ROWS,
                "params": {
                    "header_row": 0,
                },
            },
        ),
        expected_columns=("部门", "支出金额", "说明"),
        expected_rows=3,
        writer=_write_metadata_excel,
        validator=_validate_metadata,
    ),
    GeneratedPreprocessCase(
        name="transposed_headcount_metrics",
        extension="csv",
        query="分析上半年员工数与人均产出走势",
        expected_issue_types=(IssueType.TRANSPOSED,),
        confirmed_fixes=(
            {
                "issue_type": IssueType.TRANSPOSED,
                "params": {
                    "index_col": "指标",
                },
            },
        ),
        expected_columns=("指标", "员工数", "人均产出"),
        expected_rows=6,
        writer=_write_transposed_csv,
        validator=_validate_transposed,
    ),
]
