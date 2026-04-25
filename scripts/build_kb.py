"""OpsMind 多表 AI 知识库构建 CLI —— 阶段零·周期 1 交付物。

PRD 阶段零要点（严格对齐）：
  - 任意 CSV 数仓通过**显式导入流程**加载进 DuckDB（真 SQL，非 pandas 伪 SQL）
  - Agent 运行时对 DATA_DICTIONARY 不可见：**本脚本严禁接收或读取任何字典文件路径**
  - 导入成功后立即触发知识库四层构建的上游素材（周期 2 再消费）
  - 工具本身数据集无关；CloudWork 仅作为首个验证场景

命令：
  # 1. 导入 + profiling + 导出报告
  python -m scripts.build_kb ingest \\
      --csv-dir <path-to-csv-dir> \\
      --db-path data/dataspaces/<space_id>.duckdb \\
      --report-path data/dataspaces/<space_id>.import_report.json

  # 2. 对已导入 DB 做 schema 快照（复用 SchemaInspector）
  python -m scripts.build_kb describe \\
      --db-path data/dataspaces/<space_id>.duckdb \\
      --schema-path data/dataspaces/<space_id>.schema_context.json

周期 1 交付目标：能回答"库里有哪些表"。阶段交付品即 ingest + describe 两个命令跑通。
"""
from __future__ import annotations

import argparse
import json
import logging
import sys
from pathlib import Path

# 让脚本既能 `python -m scripts.build_kb ...` 也能 `python scripts/build_kb.py ...`
_PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(_PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(_PROJECT_ROOT))

from src.services.dataset_ingestor import DatasetIngestor, write_report_json

logger = logging.getLogger("build_kb")


def _setup_logging(verbose: bool) -> None:
    logging.basicConfig(
        level=logging.DEBUG if verbose else logging.INFO,
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
        datefmt="%H:%M:%S",
    )


# ── 子命令：ingest ───────────────────────────────────────────────────────────


def cmd_ingest(args: argparse.Namespace) -> int:
    csv_dir = Path(args.csv_dir).resolve()
    db_path = Path(args.db_path).resolve()
    report_path = Path(args.report_path).resolve()

    logger.info("csv_dir  = %s", csv_dir)
    logger.info("db_path  = %s", db_path)
    logger.info("report   = %s", report_path)

    ing = DatasetIngestor(
        csv_dir=csv_dir,
        db_path=db_path,
        sample_size_for_profile=args.sample,
        fk_overlap_sample=args.fk_sample,
    )
    report = ing.ingest_all()

    write_report_json(report, report_path)

    # 控制台摘要（纯 ASCII 以兼容 Windows GBK 终端）
    _print_ascii(f"[OK] imported {len(report.tables)} tables -> {db_path}")
    for t in report.tables:
        pk = ",".join(t.pk_candidates) if t.pk_candidates else "(no-pk)"
        _print_ascii(f"  - {t.table:<30} rows={t.row_count:<8} cols={len(t.columns):<3} pk=[{pk}]")
    if report.fk_candidates:
        _print_ascii(f"\n[OK] FK candidates: {len(report.fk_candidates)}")
        for fk in report.fk_candidates[:20]:
            op = f"{fk.overlap_pct:.2%}" if fk.overlap_pct is not None else "n/a"
            _print_ascii(f"  - {fk.from_table}.{fk.from_col} -> {fk.to_table}.{fk.to_col}   overlap={op}")
        if len(report.fk_candidates) > 20:
            _print_ascii(f"  ... {len(report.fk_candidates) - 20} more in report")
    if report.skipped_files:
        _print_ascii(f"\n[!] skipped files: {len(report.skipped_files)}")
        for sf in report.skipped_files:
            _print_ascii(f"  - {sf.get('path')} -- {sf.get('reason')}")
    _print_ascii(f"\nreport written -> {report_path}")
    return 0


def _print_ascii(msg: str) -> None:
    """Windows GBK 终端兜底：编码失败时替换为 ? 而非崩溃。"""
    try:
        print(msg)
    except UnicodeEncodeError:
        enc = sys.stdout.encoding or "ascii"
        print(msg.encode(enc, errors="replace").decode(enc, errors="replace"))


# ── 子命令：describe ─────────────────────────────────────────────────────────


def cmd_describe(args: argparse.Namespace) -> int:
    db_path = Path(args.db_path).resolve()
    schema_path = Path(args.schema_path).resolve()
    if not db_path.exists():
        logger.error("数据库文件不存在: %s", db_path)
        return 2

    # 延迟导入：只有 describe 子命令需要 db_engine（依赖 sqlparse）
    from src.services.db_engine import DBConnector, SchemaInspector

    connector = DBConnector({"dialect": "duckdb", "file": str(db_path)})
    try:
        inspector = SchemaInspector(connector, max_tables=args.max_tables)
        ctx = inspector.build_context()
    finally:
        connector.dispose()

    schema_path.parent.mkdir(parents=True, exist_ok=True)
    with schema_path.open("w", encoding="utf-8") as f:
        json.dump(ctx, f, ensure_ascii=False, indent=2, default=str)

    _print_ascii(f"[OK] schema_context -> {schema_path}")
    _print_ascii(f"  - dialect     = {ctx.get('dialect')}")
    _print_ascii(f"  - table_count = {ctx.get('table_count')}")
    names = ctx.get("table_names") or []
    preview = names[:10]
    _print_ascii(f"  - tables      = {preview}{' ...' if len(names) > 10 else ''}")
    return 0


# ── main ─────────────────────────────────────────────────────────────────────


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="build_kb",
        description="OpsMind 多表 AI 知识库构建 CLI（阶段零·周期 1）",
    )
    p.add_argument("-v", "--verbose", action="store_true", help="开启 DEBUG 日志")
    sub = p.add_subparsers(dest="cmd", required=True)

    # ingest
    p_ing = sub.add_parser("ingest", help="CSV 目录 → DuckDB + profiling + FK 候选")
    p_ing.add_argument("--csv-dir", required=True,
                       help="CSV 所在目录（例如 data/raw/<your_dataset>）")
    p_ing.add_argument("--db-path", required=True,
                       help="DuckDB 落盘路径（例如 data/dataspaces/<space_id>.duckdb）")
    p_ing.add_argument("--report-path", required=True,
                       help="import_report.json 输出路径")
    p_ing.add_argument("--sample", type=int, default=5,
                       help="每列采样条数（默认 5）")
    p_ing.add_argument("--fk-sample", type=int, default=500,
                       help="FK 重叠度抽样行数（默认 500）")
    p_ing.set_defaults(func=cmd_ingest)

    # describe
    p_desc = sub.add_parser("describe", help="已有 DuckDB → schema_context JSON")
    p_desc.add_argument("--db-path", required=True, help="DuckDB 文件路径")
    p_desc.add_argument("--schema-path", required=True, help="schema_context.json 输出路径")
    p_desc.add_argument("--max-tables", type=int, default=100,
                        help="最多输出多少张表（默认 100）")
    p_desc.set_defaults(func=cmd_describe)

    return p


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    _setup_logging(args.verbose)
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())
