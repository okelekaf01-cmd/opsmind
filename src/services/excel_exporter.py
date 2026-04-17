"""
格式化 Excel 导出服务。

特性：
- 主题色背景表头（可配置）
- 数字列自动千位分隔符
- 最后一行自动加 SUM 公式
- 支持多 Sheet（图表数据 + 明细数据）
- 单文件大小上限由 guardrails.json export.max_file_size_mb 控制

对外接口：
  ExcelExporter.export(sheets, output_path, title_color) -> str
  export_dataframe(df, output_path, sheet_name, title_color) -> str
"""

from __future__ import annotations

import logging
import os
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Union

import pandas as pd

logger = logging.getLogger(__name__)

# 默认表头主题色（深蓝）
DEFAULT_HEADER_COLOR = "1F4E79"
DEFAULT_HEADER_FONT_COLOR = "FFFFFF"


class ExcelExporter:
    """
    格式化 Excel 导出器。

    sheets 参数格式：
      [
        {"name": "销售数据", "df": pd.DataFrame, "add_sum": True},
        {"name": "明细", "df": pd.DataFrame, "add_sum": False},
      ]
    """

    def __init__(self, header_color: str = DEFAULT_HEADER_COLOR):
        self.header_color = header_color.lstrip("#")

    def export(
        self,
        sheets: List[Dict[str, Any]],
        output_path: str,
        check_size: bool = True,
    ) -> str:
        try:
            from openpyxl import Workbook
            from openpyxl.styles import Alignment, Font, PatternFill
            from openpyxl.utils import get_column_letter
        except ImportError as exc:
            raise RuntimeError("请先安装 openpyxl：pip install openpyxl") from exc

        wb = Workbook()
        wb.remove(wb.active)  # 删除默认空 Sheet

        for sheet_spec in sheets:
            df: pd.DataFrame = sheet_spec["df"]
            sheet_name: str = str(sheet_spec.get("name", "Sheet"))[:31]
            add_sum: bool = bool(sheet_spec.get("add_sum", True))

            ws = wb.create_sheet(title=sheet_name)
            self._write_sheet(ws, df, add_sum=add_sum)

        Path(output_path).parent.mkdir(parents=True, exist_ok=True)
        wb.save(output_path)

        if check_size:
            self._check_size(output_path)

        logger.info("[ExcelExporter] saved %s", output_path)
        return output_path

    def _write_sheet(self, ws, df: pd.DataFrame, add_sum: bool = True) -> None:
        from openpyxl.styles import Alignment, Font, PatternFill
        from openpyxl.utils import get_column_letter

        header_fill = PatternFill("solid", fgColor=self.header_color)
        header_font = Font(bold=True, color=DEFAULT_HEADER_FONT_COLOR)
        center = Alignment(horizontal="center", vertical="center")

        # ── 写表头 ────────────────────────────────────────────────────────────
        for col_idx, col_name in enumerate(df.columns, start=1):
            cell = ws.cell(row=1, column=col_idx, value=str(col_name))
            cell.fill = header_fill
            cell.font = header_font
            cell.alignment = center

        # ── 写数据行 ──────────────────────────────────────────────────────────
        numeric_cols = set(df.select_dtypes(include="number").columns)
        for row_idx, row in enumerate(df.itertuples(index=False), start=2):
            for col_idx, (col_name, value) in enumerate(zip(df.columns, row), start=1):
                cell = ws.cell(row=row_idx, column=col_idx)
                if pd.isna(value):
                    cell.value = None
                elif col_name in numeric_cols:
                    try:
                        cell.value = float(value)
                        cell.number_format = '#,##0.##'
                    except (TypeError, ValueError):
                        cell.value = value
                else:
                    cell.value = value

        data_row_count = len(df)

        # ── SUM 行 ────────────────────────────────────────────────────────────
        if add_sum and data_row_count > 0:
            sum_row = data_row_count + 2
            sum_font = Font(bold=True)
            for col_idx, col_name in enumerate(df.columns, start=1):
                cell = ws.cell(row=sum_row, column=col_idx)
                if col_name in numeric_cols:
                    col_letter = get_column_letter(col_idx)
                    cell.value = f"=SUM({col_letter}2:{col_letter}{data_row_count + 1})"
                    cell.number_format = '#,##0.##'
                    cell.font = sum_font
                elif col_idx == 1:
                    cell.value = "合计"
                    cell.font = sum_font

        # ── 自适应列宽 ────────────────────────────────────────────────────────
        for col_idx, col_name in enumerate(df.columns, start=1):
            col_letter = get_column_letter(col_idx)
            max_len = max(
                len(str(col_name)),
                *(len(str(v)) for v in df[col_name].fillna("").astype(str)),
                1,
            )
            ws.column_dimensions[col_letter].width = min(max_len + 2, 40)

    @staticmethod
    def _check_size(path: str) -> None:
        from src.services.guardrails import get_policy
        max_mb = get_policy().get("export", {}).get("max_file_size_mb", 50)
        size_mb = os.path.getsize(path) / (1024 * 1024)
        if size_mb > max_mb:
            os.remove(path)
            raise ValueError(f"导出文件 {size_mb:.1f}MB 超过限制 {max_mb}MB，请缩小数据范围后重试。")


def export_dataframe(
    df: pd.DataFrame,
    output_path: str,
    sheet_name: str = "数据",
    header_color: str = DEFAULT_HEADER_COLOR,
    add_sum: bool = True,
) -> str:
    """单 DataFrame 快速导出，供 Agent tool handler 调用。"""
    exporter = ExcelExporter(header_color=header_color)
    return exporter.export(
        sheets=[{"name": sheet_name, "df": df, "add_sum": add_sum}],
        output_path=output_path,
    )
