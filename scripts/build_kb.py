"""OpsMind 多表 AI 知识库构建 CLI —— 阶段零·周期 1+2 交付物。

PRD 阶段零要点（严格对齐）：
  - 任意 CSV 数仓通过**显式导入流程**加载进 DuckDB（真 SQL，非 pandas 伪 SQL）
  - Agent 运行时对 DATA_DICTIONARY 不可见：**本脚本严禁接收或读取任何字典文件路径**
  - 导入成功后立即触发知识库四层构建的上游素材
  - 工具本身数据集无关；CloudWork 仅作为首个验证场景

命令：
  # 1. 导入 + profiling + 导出报告（周期 1）
  python -m scripts.build_kb ingest \\
      --csv-dir <path-to-csv-dir> \\
      --db-path data/dataspaces/<space_id>.duckdb \\
      --report-path data/dataspaces/<space_id>.import_report.json

  # 2. 对已导入 DB 做 schema 快照（周期 1，复用 SchemaInspector）
  python -m scripts.build_kb describe \\
      --db-path data/dataspaces/<space_id>.duckdb \\
      --schema-path data/dataspaces/<space_id>.schema_context.json

  # 3. 构建 KB 三层（周期 2 末新增）
  python -m scripts.build_kb build \\
      --space-id <space_id> \\
      --report data/dataspaces/<space_id>.import_report.json \\
      [--llm]                  # 启用真实 DeepSeek LLM 推断（需 .env 中 DEEPSEEK_API_KEY）
      [--force-rebuild]        # 忽略已存在的 KB 记录全部重建
      [--batch-size 8] [--workers 4]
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

# 加载项目根目录 .env（DEEPSEEK_API_KEY 等）
try:
    from dotenv import load_dotenv
    load_dotenv(dotenv_path=_PROJECT_ROOT / ".env")
except Exception:  # noqa: BLE001
    pass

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


# ── 子命令：build（周期 2 末新增） ──────────────────────────────────────────


def _make_deepseek_callable():
    """构造一个调用 DeepSeek Chat 的 llm_callable，期望返回 JSON 字符串。"""
    import os
    from openai import OpenAI

    api_key = os.getenv("DEEPSEEK_API_KEY")
    api_base = os.getenv("DEEPSEEK_API_BASE")
    if not api_key:
        raise RuntimeError("DEEPSEEK_API_KEY 未设置；无法启用 --llm")
    model = os.getenv("DEEPSEEK_MODEL", "deepseek-chat")
    client = OpenAI(api_key=api_key, base_url=api_base)
    logger.info("[build_kb] DeepSeek llm_callable 就绪 model=%s", model)

    # 用闭包记录最近一次 prompt + response 样本，写到 sample 文件供调优
    last_sample: dict = {"prompt": None, "response": None}

    def call(prompt: str) -> str:
        # DeepSeek json_object 模式要求 prompt 必须包含 "json" 一词
        messages = [
            {"role": "system", "content": "你只输出 JSON 对象，不输出其他内容。严格按照用户要求的 JSON 格式输出。"},
            {"role": "user", "content": prompt},
        ]
        content = ""
        max_retries = 2
        for attempt in range(1 + max_retries):
            try:
                resp = client.chat.completions.create(
                    model=model,
                    messages=messages,
                    temperature=0.1,
                    response_format={"type": "json_object"},
                    timeout=60,
                )
                content = resp.choices[0].message.content or ""
                if content.strip():
                    break
                if attempt < max_retries:
                    logger.warning("[build_kb] JSON mode 返回空 content，重试 %d/%d", attempt + 1, max_retries)
            except Exception as exc:  # noqa: BLE001
                if attempt < max_retries:
                    logger.warning("[build_kb] DeepSeek 调用重试 %d/%d: %s", attempt + 1, max_retries, exc)
                else:
                    logger.warning("[build_kb] DeepSeek 调用最终失败: %s", exc)
                    raise
        last_sample["prompt"] = prompt
        last_sample["response"] = content
        return content

    call._last_sample = last_sample  # type: ignore[attr-defined]
    return call


def cmd_build(args: argparse.Namespace) -> int:
    space_id = args.space_id.strip()
    report_path = Path(args.report).resolve()
    if not report_path.exists():
        logger.error("import_report 不存在: %s", report_path)
        return 2

    from src.services.dataspace import DataSpace
    from src.services.knowledge_base import build_kb_for_dataspace

    # 直接构造 DataSpace 对象，让 KB 文件用人类可读的 space-id（如 cloudwork-real）
    # 而非 registry 自动生成的 32 位 hex。Registry 注册留给 main_workflow 周期 3 接入。
    space = DataSpace(
        id=space_id,
        name=space_id,
        db_path="",
        ingest_report_path=str(report_path),
    )

    llm_callable = None
    if args.llm:
        llm_callable = _make_deepseek_callable()

    summary = build_kb_for_dataspace(
        space,
        ingest_report_path=str(report_path),
        llm_callable=llm_callable,
        batch_size=int(args.batch_size),
        max_workers=int(args.workers),
        force_rebuild=bool(args.force_rebuild),
    )

    _print_ascii(f"[OK] KB built for dataspace_id={space.id} (name={space.name})")
    _print_ascii(json.dumps(summary, ensure_ascii=False, indent=2))

    # 抓一个 prompt+response 样本写盘，方便调 prompt
    if llm_callable is not None and getattr(llm_callable, "_last_sample", {}).get("prompt"):
        sample_path = Path(args.sample_out) if args.sample_out else (
            report_path.parent / f"{space.id}.llm_sample.json"
        )
        sample_path.write_text(
            json.dumps(llm_callable._last_sample, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
        _print_ascii(f"[OK] LLM sample (last batch) -> {sample_path}")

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

    # build（KB 三层构建，周期 2 末新增）
    p_build = sub.add_parser(
        "build",
        help="构建 KB 三层（SemanticStore + RelationGraph + QualityProfile）",
    )
    p_build.add_argument("--space-id", required=True,
                         help="DataSpace name；不存在则自动注册")
    p_build.add_argument("--report", required=True,
                         help="import_report.json 路径（来自 ingest 子命令）")
    p_build.add_argument("--llm", action="store_true",
                         help="启用 DeepSeek LLM 推断；不传则走 profile-only 兜底")
    p_build.add_argument("--force-rebuild", action="store_true",
                         help="忽略已有 KB 记录全量重建")
    p_build.add_argument("--batch-size", type=int, default=8,
                         help="单次 LLM 调用塞几张表（默认 8）")
    p_build.add_argument("--workers", type=int, default=4,
                         help="并发 batch 数（默认 4）")
    p_build.add_argument("--sample-out", default=None,
                         help="保存最后一次 LLM prompt+response 到此 JSON 文件；"
                              "默认 <report_dir>/<space_id>.llm_sample.json")
    p_build.set_defaults(func=cmd_build)

    return p


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    _setup_logging(args.verbose)
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())
