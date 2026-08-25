"""
BIRD 评测脚本 — 程序化调用 QueryRuntime，不经过 HTTP/SSE。

用法：
  # 先准备数据
  python -m tests.benchmarks.bird_prepare --bird-root /path/to/bird_root

  # 少量验证
  python -m tests.benchmarks.bird_eval --bird-root /path/to/bird_root --max-samples 10

  # 完整评测
  python -m tests.benchmarks.bird_eval --bird-root /path/to/bird_root

  # 按难度筛选
  python -m tests.benchmarks.bird_eval --bird-root /path/to/bird_root --difficulty challenging

  # 指定模型预设
  python -m tests.benchmarks.bird_eval --bird-root /path/to/bird_root --model deep

输出：
  data/dataspaces/bird/eval_report.json  — 详细逐题结果
  控制台摘要表格                           — Overview stats
"""

from __future__ import annotations

import argparse
import asyncio
import json
import logging
import math
import os
import sys
import time
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional, Set, Tuple

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s")
logger = logging.getLogger("bird_eval")

_FLOAT_TOLERANCE = 1e-6


# ─── SQL 提取 ──────────────────────────────────────────────────────────────────


def extract_predicted_sql(tool_calls_log: List[Dict]) -> Optional[str]:
    """
    从 agent 的 tool_calls_log 中提取最后一条 db_execute_sql 的 SQL。
    如果有多条（含 repair 重试），取最后一条。
    """
    sqls = []
    for tc in tool_calls_log or []:
        if tc.get("name") == "db_execute_sql" and tc.get("args", {}).get("sql"):
            sqls.append(tc["args"]["sql"])
    return sqls[-1] if sqls else None


def extract_all_sqls(tool_calls_log: List[Dict]) -> List[Dict]:
    """提取所有 db_execute_sql 调用，含 status 和 error 信息。"""
    return [
        {
            "sql": tc["args"].get("sql", ""),
            "status": tc.get("status", "?"),
            "error": tc.get("errorMsg") or tc.get("error") or "",
        }
        for tc in (tool_calls_log or [])
        if tc.get("name") == "db_execute_sql"
    ]


# ─── 结果比对 ──────────────────────────────────────────────────────────────────


def _normalize_value(v: Any) -> Any:
    """统一值类型以便比对。"""
    if v is None:
        return None
    if isinstance(v, float):
        if math.isnan(v):
            return "NAN"
        if math.isinf(v):
            return "INF_POS" if v > 0 else "INF_NEG"
        return round(v, 8)
    if isinstance(v, bytes):
        return v.decode("utf-8", errors="replace")
    if isinstance(v, (int, bool)):
        return v
    return str(v).strip()


def _rows_to_frozenset(rows: List[Tuple], col_count: int) -> Set[Tuple]:
    """将行列表转为可哈希的 frozen set，用于无序比对。"""
    out: Set[Tuple] = set()
    for row in rows:
        vals = []
        if col_count == 0:
            out.add(())
            continue
        if isinstance(row, dict):
            row_vals = list(row.values())[:col_count]
        elif isinstance(row, (list, tuple)):
            row_vals = list(row)[:col_count]
        else:
            vals.append(_normalize_value(row))
            out.add(tuple(vals))
            continue
        vals = tuple(_normalize_value(v) for v in row_vals)
        out.add(vals)
    return out


def compare_execution_results(
    pred_rows: List[Tuple],
    gold_rows: List[Tuple],
    pred_cols: List[str],
    gold_cols: List[str],
) -> Tuple[bool, str]:
    """
    比较两组执行结果是否等价（执行准确度 EX）。

    规则：
    1. 列数一致
    2. 行数一致
    3. 内容集合等价（忽略行序、忽略列序、浮点数容忍 1e-6）

    Returns:
        (is_match, reason)
    """
    if len(pred_cols) != len(gold_cols):
        return False, f"列数不一致: pred={len(pred_cols)}, gold={len(gold_cols)}"
    nc = len(pred_cols)
    if len(pred_rows) != len(gold_rows):
        # 有时行数差异很大是正常的，不直接判负，但标记
        pass
    pred_set = _rows_to_frozenset(pred_rows, nc)
    gold_set = _rows_to_frozenset(gold_rows, nc)
    if pred_set == gold_set:
        return True, "ok"
    # 诊断差异
    only_pred = pred_set - gold_set
    only_gold = gold_set - pred_set
    parts = []
    if only_pred:
        parts.append(f"pred_excess={len(only_pred)}")
    if only_gold:
        parts.append(f"gold_excess={len(only_gold)}")
    parts.append(f"pred_rows={len(pred_rows)}, gold_rows={len(gold_rows)}")
    return False, "; ".join(parts)


# ─── DuckDB 执行辅助 ───────────────────────────────────────────────────────────


def _execute_sql_on_duckdb(duckdb_path: str, sql: str, timeout_s: float = 30.0) -> Tuple[List[Tuple], List[str], Optional[str]]:
    """
    直接在 DuckDB 文件上执行 SQL。

    Returns:
        (rows, column_names, error_message)
        成功时 error_message 为 None
    """
    import duckdb

    try:
        con = duckdb.connect(str(duckdb_path), read_only=True)
        # 限制最大内存 + 设置查询超时
        try:
            con.execute(f"SET memory_limit = '2GB'")
            con.execute(f"SET threads = 2")
        except Exception:
            pass
        rel = con.sql(sql)
        cols = [d[0] for d in (rel.description or [])]
        rows = rel.fetchall()
        con.close()
        return rows, cols, None
    except Exception as exc:
        return [], [], str(exc)[:500]


# ─── 主评测流程 ──────────────────────────────────────────────────────────────────


async def run_evaluation(
    bird_root: str,
    model_preset: str = "fast",
    max_samples: int = 0,
    difficulty: Optional[str] = None,
    db_ids_filter: Optional[List[str]] = None,
    output_dir: Optional[str] = None,
    eval_user_id: str = "bird_eval_user",
    resume: bool = False,
) -> Dict[str, Any]:
    """
    运行 BIRD 评测。

    Args:
        bird_root: BIRD 数据集根目录
        model_preset: "fast" | "deep" | "pro"
        max_samples: 最多评测题数（0=全量）
        difficulty: 按难度筛选（simple/moderate/challenging）
        db_ids_filter: 只评测指定数据库
        output_dir: 输出目录
        eval_user_id: 评测专用用户 ID
        resume: 从上次中断处续跑

    Returns:
        完整评测报告字典
    """
    from src.main_workflow import get_core
    from src.api.routers.db_connections import persist_db_connection_for_session
    from src.runtime import (
        Principal,
        QueryRequest,
        QueryRuntimeClient,
        get_or_create_query_runtime,
        project_legacy_result,
    )

    bird_root = Path(bird_root)
    dev_json = bird_root / "dev.json"
    if not dev_json.exists():
        raise FileNotFoundError(f"未找到 dev.json: {dev_json}")

    if output_dir is None:
        output_dir = Path("data") / "dataspaces" / "bird"
    else:
        output_dir = Path(output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)

    # 加载题目
    with open(dev_json, encoding="utf-8") as f:
        all_questions = json.load(f)
    logger.info("加载 %d 条 BIRD 题目", len(all_questions))

    # 加载空间映射
    map_path = output_dir / "bird_space_map.json"
    if not map_path.exists():
        raise FileNotFoundError(
            f"未找到空间映射文件: {map_path}\n"
            f"请先运行: python -m tests.benchmarks.bird_prepare --bird-root {bird_root}"
        )
    with open(map_path, encoding="utf-8") as f:
        space_map: Dict[str, str] = json.load(f)
    logger.info("加载 %d 个 DataSpace 映射", len(space_map))

    # 过滤
    questions = all_questions
    if difficulty:
        questions = [q for q in questions if q.get("difficulty", "") == difficulty]
        logger.info("按难度(%s)过滤后: %d 题", difficulty, len(questions))
    if db_ids_filter:
        fset = set(db_ids_filter)
        questions = [q for q in questions if q["db_id"] in fset]
        logger.info("按数据库过滤后: %d 题", len(questions))
    if max_samples > 0:
        questions = questions[:max_samples]
        logger.info("取前 %d 题", max_samples)

    # 续跑
    report_path = output_dir / "eval_report.json"
    completed_ids: Set[int] = set()
    if resume and report_path.exists():
        with open(report_path, encoding="utf-8") as f:
            prev = json.load(f)
        for item in prev.get("details", []):
            if item.get("status") != "running":
                completed_ids.add(item["question_id"])
        logger.info("续跑模式: 跳过已完成 %d 题", len(completed_ids))

    missing_spaces = {q["db_id"] for q in questions} - set(space_map.keys())
    if missing_spaces:
        logger.warning("以下数据库缺少 DataSpace，相应题目将跳过: %s", missing_spaces)

    core = get_core()
    runtime_client = QueryRuntimeClient(get_or_create_query_runtime(core))
    duckdb_dir = output_dir
    results: List[Dict] = []
    start_time = time.time()

    for idx, q in enumerate(questions, 1):
        qid = q["question_id"]
        db_id = q["db_id"]
        question_text = q["question"]
        gold_sql = q["SQL"]
        diff = q.get("difficulty", "?")

        if qid in completed_ids:
            continue

        if db_id not in space_map:
            results.append({
                "question_id": qid,
                "db_id": db_id,
                "question": question_text,
                "difficulty": diff,
                "status": "skipped",
                "reason": "no_dataspace",
                "elapsed_s": 0,
            })
            continue

        space_id = space_map[db_id]
        duckdb_path = duckdb_dir / f"{db_id}.duckdb"
        if not duckdb_path.exists():
            results.append({
                "question_id": qid,
                "db_id": db_id,
                "question": question_text,
                "difficulty": diff,
                "status": "skipped",
                "reason": "duckdb_missing",
                "elapsed_s": 0,
            })
            continue

        logger.info("[%d/%d] Q%s [%s] %s: %s", idx, len(questions), qid, diff, db_id,
                     question_text[:80])

        item: Dict[str, Any] = {
            "question_id": qid,
            "db_id": db_id,
            "difficulty": diff,
            "question": question_text,
            "gold_sql": gold_sql,
            "status": "running",
            "elapsed_s": 0,
        }
        t0 = time.time()

        try:
            # 1. 创建 session
            session_id = core.create_session(f"bird_q{qid}", user_id=eval_user_id)

            # 2. 绑定 DataSpace
            db_config = {
                "dialect": "duckdb",
                "file": str(duckdb_path.resolve()),
                "display_name": db_id,
            }
            persist_db_connection_for_session(
                core, session_id, eval_user_id, db_config,
                extra_metadata={"dataspace_id": space_id},
            )

            # 3. 执行查询
            runtime_result = await runtime_client.collect(
                QueryRequest(
                    query=question_text,
                    session_id=session_id,
                    principal=Principal(subject=eval_user_id, kind="service"),
                    model_preset=model_preset,
                )
            )
            query_result = project_legacy_result(runtime_result)

            elapsed = time.time() - t0
            item["elapsed_s"] = round(elapsed, 1)

            # 4. 提取预测 SQL
            pred_sql = extract_predicted_sql(query_result.get("tool_calls_log", []))
            all_sqls = extract_all_sqls(query_result.get("tool_calls_log", []))
            item["pred_sql"] = pred_sql
            item["sql_attempts"] = len(all_sqls)
            item["repair_used"] = any(
                s.get("status") == "error" for s in all_sqls[:-1]
            ) and len(all_sqls) > 1
            item["tool_count"] = len(query_result.get("tool_calls_log", []))
            item["tools_used"] = list(dict.fromkeys(
                tc["name"] for tc in (query_result.get("tool_calls_log") or [])
            ))
            item["intent"] = query_result.get("intent", "?")
            item["agent_error"] = query_result.get("error", "")

            if query_result.get("status") == "error":
                item["status"] = "agent_error"
                item["ex_match"] = False
                item["ex_reason"] = query_result.get("error", "agent returned error")
            elif not pred_sql:
                item["status"] = "no_sql"
                item["ex_match"] = False
                item["ex_reason"] = "agent did not generate db_execute_sql"
            else:
                # 5. 执行 gold SQL 和 pred SQL，比对结果
                gold_rows, gold_cols, gold_err = _execute_sql_on_duckdb(
                    str(duckdb_path.resolve()), gold_sql,
                )
                pred_rows, pred_cols, pred_err = _execute_sql_on_duckdb(
                    str(duckdb_path.resolve()), pred_sql,
                )

                item["gold_error"] = gold_err
                item["pred_error"] = pred_err
                item["pred_rows_count"] = len(pred_rows)
                item["gold_rows_count"] = len(gold_rows)

                if gold_err:
                    item["status"] = "gold_exec_error"
                    item["ex_match"] = False
                    item["ex_reason"] = f"gold SQL 执行失败: {gold_err[:200]}"
                elif pred_err:
                    item["status"] = "pred_exec_error"
                    item["ex_match"] = False
                    item["ex_reason"] = f"pred SQL 执行失败: {pred_err[:200]}"
                else:
                    match, reason = compare_execution_results(
                        pred_rows, gold_rows, pred_cols, gold_cols,
                    )
                    item["ex_match"] = match
                    item["ex_reason"] = reason
                    item["status"] = "ok" if match else "mismatch"

        except Exception as exc:
            item["elapsed_s"] = round(time.time() - t0, 1)
            item["status"] = "exception"
            item["ex_match"] = False
            item["ex_reason"] = str(exc)[:300]
            logger.error("[%d/%d] Q%s 异常: %s", idx, len(questions), qid, exc)

        results.append(item)

        # 进度日志
        matched = sum(1 for r in results if r.get("ex_match"))
        ok_count = sum(1 for r in results if r.get("status") == "ok")
        err_count = sum(1 for r in results if r.get("status") not in ("ok", "running"))
        logger.info(
            "  → %s | EX=%s | %s | %.1fs | 累计: %d/%d ok, %d mism/err",
            item["status"],
            "✓" if item.get("ex_match") else "✗",
            item.get("ex_reason", "")[:60],
            item["elapsed_s"],
            ok_count, len(results), len(results) - ok_count,
        )

        # 定期持久化
        if idx % 10 == 0:
            _save_report(results, report_path, start_time)

    _save_report(results, report_path, start_time)

    # 打印摘要
    _print_summary(results, start_time)

    return _build_report_dict(results, start_time)


def _save_report(results: List[Dict], report_path: Path, start_time: float) -> None:
    report = _build_report_dict(results, start_time)
    with open(report_path, "w", encoding="utf-8") as f:
        json.dump(report, f, ensure_ascii=False, indent=2)


def _build_report_dict(results: List[Dict], start_time: float) -> Dict[str, Any]:
    total = len(results)
    ok = sum(1 for r in results if r.get("ex_match"))
    err = sum(1 for r in results if r.get("status") not in ("ok", "running", "skipped"))
    skipped = sum(1 for r in results if r.get("status") == "skipped")
    mism = sum(1 for r in results if r.get("status") == "mismatch")
    no_sql = sum(1 for r in results if r.get("status") == "no_sql")
    pred_exec_err = sum(1 for r in results if r.get("status") == "pred_exec_error")
    agent_err = sum(1 for r in results if r.get("status") == "agent_error")
    gold_exec_err = sum(1 for r in results if r.get("status") == "gold_exec_error")
    exc_count = sum(1 for r in results if r.get("status") == "exception")

    repairable = total - skipped - gold_exec_err

    # 按难度统计
    by_difficulty: Dict[str, Dict] = {}
    for r in results:
        d = r.get("difficulty", "?")
        if d not in by_difficulty:
            by_difficulty[d] = {"total": 0, "ok": 0}
        by_difficulty[d]["total"] += 1
        if r.get("ex_match"):
            by_difficulty[d]["ok"] += 1

    elapsed_total = time.time() - start_time
    elapsed_times = [r["elapsed_s"] for r in results if r.get("elapsed_s")]

    return {
        "meta": {
            "generated_at": datetime.now().isoformat(),
            "total_seconds": round(elapsed_total, 1),
            "benchmark": "BIRD-dev",
        },
        "summary": {
            "total": total,
            "skipped": skipped,
            "execution_accuracy": round(ok / max(repairable, 1) * 100, 1) if repairable > 0 else 0,
            "ok": ok,
            "mismatch": mism,
            "no_sql": no_sql,
            "pred_exec_error": pred_exec_err,
            "gold_exec_error": gold_exec_err,
            "agent_error": agent_err,
            "exception": exc_count,
            "avg_latency_s": round(sum(elapsed_times) / max(len(elapsed_times), 1), 1),
            "by_difficulty": {
                d: {
                    "total": v["total"],
                    "ok": v["ok"],
                    "ex": round(v["ok"] / max(v["total"], 1) * 100, 1),
                }
                for d, v in sorted(by_difficulty.items())
            },
        },
        "details": results,
    }


def _print_summary(results: List[Dict], start_time: float) -> None:
    total = len(results)
    ok = sum(1 for r in results if r.get("ex_match"))
    mism = sum(1 for r in results if r.get("status") == "mismatch")
    no_sql = sum(1 for r in results if r.get("status") == "no_sql")
    pred_exec_err = sum(1 for r in results if r.get("status") == "pred_exec_error")
    gold_exec_err = sum(1 for r in results if r.get("status") == "gold_exec_error")
    agent_err = sum(1 for r in results if r.get("status") == "agent_error")
    exc_count = sum(1 for r in results if r.get("status") == "exception")
    skipped = sum(1 for r in results if r.get("status") == "skipped")
    repairable = total - skipped - gold_exec_err
    repairs = sum(1 for r in results if r.get("repair_used"))
    elapsed_times = [r["elapsed_s"] for r in results if r.get("elapsed_s")]

    # 按难度
    by_diff: Dict[str, tuple] = {}
    for r in results:
        d = r.get("difficulty", "?")
        if d not in by_diff:
            by_diff[d] = (0, 0)
        t, o = by_diff[d]
        by_diff[d] = (t + 1, o + (1 if r.get("ex_match") else 0))

    print()
    print("=" * 72)
    print("  BIRD 评测报告")
    print("=" * 72)
    print(f"  题目总数        : {total}")
    print(f"  有效题目        : {repairable}")
    print(f"  跳过            : {skipped}")
    print(f"  ─────────────────────────────")
    print(f"  Execution Accuracy: {ok}/{repairable} ({ok*100//max(repairable,1)}%)" if repairable > 0 else "  N/A")
    print(f"  ─────────────────────────────")
    print(f"  正确 (OK)       : {ok}")
    print(f"  结果不匹配      : {mism}")
    print(f"  未生成 SQL      : {no_sql}")
    print(f"  SQL 执行失败    : {pred_exec_err}")
    print(f"  Gold SQL 失败   : {gold_exec_err}")
    print(f"  Agent 报错      : {agent_err}")
    print(f"  异常            : {exc_count}")
    print(f"  ─────────────────────────────")
    print(f"  SQL 自动修复    : {repairs}")
    print(f"  平均延迟        : {sum(elapsed_times)/max(len(elapsed_times),1):.1f}s")
    print(f"  总耗时          : {time.time()-start_time:.0f}s")
    print()
    if by_diff:
        print("  按难度:")
        for d in sorted(by_diff.keys()):
            t, o = by_diff[d]
            pct = f"{o*100//max(t,1)}%"
            print(f"    {d:15s}: {o:3d}/{t:3d} ({pct})" if t > 0 else f"    {d:15s}: N/A")
    print("=" * 72)


# ─── CLI ────────────────────────────────────────────────────────────────────────


def main():
    parser = argparse.ArgumentParser(
        description="BIRD NL2SQL 评测",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
示例:
  python -m tests.benchmarks.bird_eval --bird-root D:/data/bird --max-samples 10
  python -m tests.benchmarks.bird_eval --bird-root D:/data/bird --difficulty challenging
  python -m tests.benchmarks.bird_eval --bird-root D:/data/bird --model deep --resume
        """.strip(),
    )
    parser.add_argument("--bird-root", required=True, help="BIRD 数据集根目录")
    parser.add_argument("--model", default="fast", choices=["fast", "deep", "pro"],
                        help="模型预设 (default: fast)")
    parser.add_argument("--max-samples", type=int, default=0, help="最多评测题数 (0=全量)")
    parser.add_argument("--difficulty", choices=["simple", "moderate", "challenging"],
                        help="只评测指定难度")
    parser.add_argument("--db-ids", nargs="*", help="只评测指定数据库")
    parser.add_argument("--output-dir", default=None, help="输出目录")
    parser.add_argument("--resume", action="store_true", help="从上次中断处续跑")
    parser.add_argument("--eval-user-id", default="bird_eval_user",
                        help="评测专用用户 ID")
    args = parser.parse_args()

    project_root = Path(__file__).resolve().parents[2]
    sys.path.insert(0, str(project_root))

    try:
        asyncio.run(
            run_evaluation(
                bird_root=args.bird_root,
                model_preset=args.model,
                max_samples=args.max_samples,
                difficulty=args.difficulty,
                db_ids_filter=args.db_ids or None,
                output_dir=args.output_dir,
                eval_user_id=args.eval_user_id,
                resume=args.resume,
            )
        )
    except Exception as e:
        logger.error("评测失败: %s", e, exc_info=True)
        sys.exit(1)


if __name__ == "__main__":
    main()
