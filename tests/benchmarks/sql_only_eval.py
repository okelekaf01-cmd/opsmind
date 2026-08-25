"""
SQL-only 评测 — 只测 NL2SQL 生成链路，db_execute_sql 完成后立即 cancel，跳过图表分析

用法：
  python tests/benchmarks/sql_only_eval.py

与 quick_eval.py 的区别：
  quick_eval: process_query() 全链路 → 含 plan_analysis + execute_analysis → 60-130s/题
  sql_only:  db_execute_sql 完成后 cancel → 只含 SQL 生成 → 15-30s/题
"""

import asyncio
import json
import os
import sys
import time
from pathlib import Path

project_root = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(project_root))
os.chdir(str(project_root))

from tests.benchmarks.bird_eval import (
    _execute_sql_on_duckdb,
    compare_execution_results,
    extract_predicted_sql,
    extract_all_sqls,
)

TEST_CASES = [
    # simple
    {"id": 1, "difficulty": "simple", "desc": "COUNT",
     "question": "How many rows in dim_tenant?",
     "gold": "SELECT COUNT(*) FROM dim_tenant"},
    {"id": 2, "difficulty": "simple", "desc": "DISTINCT",
     "question": "List distinct industries in dim_tenant, sorted alphabetically.",
     "gold": "SELECT DISTINCT industry FROM dim_tenant ORDER BY industry"},
    {"id": 3, "difficulty": "simple", "desc": "GROUP BY + ORDER",
     "question": "Count tenants by size_tier, from most to least.",
     "gold": "SELECT size_tier, COUNT(*) AS cnt FROM dim_tenant GROUP BY size_tier ORDER BY cnt DESC"},
    {"id": 4, "difficulty": "simple", "desc": "WHERE equality",
     "question": "Show name and industry of tenants in country='CN', sorted by name.",
     "gold": "SELECT name, industry FROM dim_tenant WHERE country = 'CN' ORDER BY name"},
    {"id": 5, "difficulty": "simple", "desc": "GROUP BY country",
     "question": "Count tenants by country, sorted by count descending.",
     "gold": "SELECT country, COUNT(*) AS cnt FROM dim_tenant GROUP BY country ORDER BY cnt DESC"},
    {"id": 6, "difficulty": "simple", "desc": "SUM",
     "question": "What is the total MRR in fact_subscription?",
     "gold": "SELECT SUM(mrr) FROM fact_subscription"},
    {"id": 7, "difficulty": "simple", "desc": "AVG",
     "question": "Average MRR in fact_subscription?",
     "gold": "SELECT AVG(mrr) FROM fact_subscription"},
    {"id": 8, "difficulty": "simple", "desc": "COUNT + WHERE",
     "question": "How many active subscriptions? Filter status='active'.",
     "gold": "SELECT COUNT(*) FROM fact_subscription WHERE status = 'active'"},

    # moderate
    {"id": 9, "difficulty": "moderate", "desc": "SUM + GROUP BY",
     "question": "Total MRR per plan_tier? Group by plan_tier, sum mrr, sorted highest first.",
     "gold": "SELECT plan_tier, SUM(mrr) AS total_mrr FROM fact_subscription GROUP BY plan_tier ORDER BY total_mrr DESC"},
    {"id": 10, "difficulty": "moderate", "desc": "COUNT + GROUP BY status",
     "question": "Count subscriptions by status. Show status and count.",
     "gold": "SELECT status, COUNT(*) AS cnt FROM fact_subscription GROUP BY status ORDER BY cnt DESC"},
    {"id": 11, "difficulty": "moderate", "desc": "JOIN 2 tables",
     "question": "Total MRR per country? Join fact_subscription with dim_tenant on tenant_id, sum mrr, group by country.",
     "gold": "SELECT dt.country, SUM(fs.mrr) AS total_mrr FROM fact_subscription fs JOIN dim_tenant dt ON fs.tenant_id = dt.tenant_id GROUP BY dt.country ORDER BY total_mrr DESC"},
    {"id": 12, "difficulty": "moderate", "desc": "JOIN + WHERE",
     "question": "Count active subscriptions per plan_tier. Join fact_subscription with dim_plan on plan_tier, filter status='active'.",
     "gold": "SELECT fs.plan_tier, COUNT(*) AS cnt FROM fact_subscription fs JOIN dim_plan dp ON fs.plan_tier = dp.plan_tier WHERE fs.status = 'active' GROUP BY fs.plan_tier ORDER BY cnt DESC"},
    {"id": 13, "difficulty": "moderate", "desc": "DATE filter",
     "question": "How many subscriptions started in 2025? Count by month, ordered by month.",
     "gold": "SELECT EXTRACT(MONTH FROM start_date) AS month, COUNT(*) AS cnt FROM fact_subscription WHERE start_date >= '2025-01-01' AND start_date < '2026-01-01' GROUP BY EXTRACT(MONTH FROM start_date) ORDER BY month"},
    {"id": 14, "difficulty": "moderate", "desc": "JOIN channel + tenant",
     "question": "Count channels per country. Join dim_channel with dim_tenant on tenant_id.",
     "gold": "SELECT dt.country, COUNT(*) AS channel_cnt FROM dim_channel dc JOIN dim_tenant dt ON dc.tenant_id = dt.tenant_id GROUP BY dt.country ORDER BY channel_cnt DESC"},
    {"id": 15, "difficulty": "moderate", "desc": "HAVING",
     "question": "Which countries have more than 20 tenants? Show country and count.",
     "gold": "SELECT country, COUNT(*) AS cnt FROM dim_tenant GROUP BY country HAVING COUNT(*) > 20 ORDER BY cnt DESC"},
    {"id": 16, "difficulty": "moderate", "desc": "Multi-col GROUP BY",
     "question": "Count tenants by country AND industry. Sort by country then count descending.",
     "gold": "SELECT country, industry, COUNT(*) AS cnt FROM dim_tenant GROUP BY country, industry ORDER BY country, cnt DESC"},

    # challenging
    {"id": 17, "difficulty": "challenging", "desc": "Three-table JOIN",
     "question": "Count subscriptions per country AND plan_tier. Join fact_subscription, dim_tenant, dim_plan.",
     "gold": "SELECT dt.country, dp.plan_tier, COUNT(*) AS cnt FROM fact_subscription fs JOIN dim_tenant dt ON fs.tenant_id = dt.tenant_id JOIN dim_plan dp ON fs.plan_tier = dp.plan_tier GROUP BY dt.country, dp.plan_tier ORDER BY dt.country, cnt DESC"},
    {"id": 18, "difficulty": "challenging", "desc": "Top-N + LIMIT",
     "question": "Top 10 tenants by total MRR. Show name and total MRR, highest first.",
     "gold": "SELECT dt.name, SUM(fs.mrr) AS total_mrr FROM dim_tenant dt JOIN fact_subscription fs ON dt.tenant_id = fs.tenant_id GROUP BY dt.tenant_id, dt.name ORDER BY total_mrr DESC LIMIT 10"},
    {"id": 19, "difficulty": "challenging", "desc": "NOT IN / anti-join",
     "question": "Which tenants have no subscriptions? List name and tenant_id.",
     "gold": "SELECT tenant_id, name FROM dim_tenant WHERE tenant_id NOT IN (SELECT DISTINCT tenant_id FROM fact_subscription) ORDER BY name"},
    {"id": 20, "difficulty": "challenging", "desc": "REPAIR table typo",
     "question": "SELECT COUNT(*) FROM dim_tenants (note: table should be dim_tenant, there's a typo)",
     "gold": "SELECT COUNT(*) FROM dim_tenant"},
    {"id": 21, "difficulty": "challenging", "desc": "REPAIR column typo",
     "question": "SELECT company_name, industry FROM dim_tenant (note: column should be 'name', not 'company_name')",
     "gold": "SELECT name, industry FROM dim_tenant"},
    {"id": 22, "difficulty": "challenging", "desc": "REPAIR column+value",
     "question": "SELECT tenant_name, country FROM dim_tenant WHERE country='China' (note: name not tenant_name, CN not China)",
     "gold": "SELECT name, country FROM dim_tenant WHERE country = 'CN'"},
    {"id": 23, "difficulty": "challenging", "desc": "BETWEEN + AND + DATE",
     "question": "Count subscriptions where mrr between 1000 and 10000, status='active', started in 2025. Show plan_tier and count.",
     "gold": "SELECT plan_tier, COUNT(*) AS cnt FROM fact_subscription WHERE mrr BETWEEN 1000 AND 10000 AND status = 'active' AND start_date >= '2025-01-01' AND start_date < '2026-01-01' GROUP BY plan_tier ORDER BY cnt DESC"},
    {"id": 24, "difficulty": "challenging", "desc": "CASE aggregation",
     "question": "Group subscriptions: high-value (mrr>=5000) vs low-value (mrr<5000). Show group label and count.",
     "gold": "SELECT CASE WHEN mrr >= 5000 THEN 'high' ELSE 'low' END AS value_group, COUNT(*) AS cnt FROM fact_subscription GROUP BY CASE WHEN mrr >= 5000 THEN 'high' ELSE 'low' END ORDER BY cnt DESC"},
    {"id": 25, "difficulty": "challenging", "desc": "EXTRACT year-month",
     "question": "Count subscriptions by start month (format YYYY-MM). Group by year-month, sorted chronologically.",
     "gold": "SELECT FORMAT('{:d}-{:02d}', EXTRACT(YEAR FROM start_date), EXTRACT(MONTH FROM start_date)) AS ym, COUNT(*) AS cnt FROM fact_subscription GROUP BY ym ORDER BY ym"},
]


def find_dataspace():
    import sqlite3
    reg = Path("data/dataspaces/_registry.sqlite3")
    con = sqlite3.connect(str(reg))
    con.row_factory = sqlite3.Row
    rows = con.execute(
        "SELECT id, db_path FROM dataspaces WHERE name LIKE '%cloudwork%' ORDER BY last_active_at DESC"
    ).fetchall()
    con.close()
    for r in rows:
        p = Path(r["db_path"])
        if p.exists() and p.stat().st_size > 100_000:
            return r["id"], str(p.resolve())
    return None, None


async def run():
    from src.main_workflow import get_core
    from src.api.routers.db_connections import persist_db_connection_for_session
    from src.runtime import (
        Principal,
        QueryRequest,
        QueryRuntimeClient,
        get_or_create_query_runtime,
        project_legacy_result,
    )

    space_id, duckdb_path = find_dataspace()
    if not space_id:
        print("[FAIL] no cloudwork dataspace found")
        return

    print(f"dataspace: {space_id}")
    print(f"duckdb: {duckdb_path}")
    print()

    core = get_core()
    runtime_client = QueryRuntimeClient(get_or_create_query_runtime(core))
    user_id = "sql_only_eval"
    results = []
    t0 = time.time()

    for idx, tc in enumerate(TEST_CASES, 1):
        qid = tc["id"]
        desc = tc["desc"]
        question = tc["question"]
        gold_sql = tc["gold"]
        diff = tc["difficulty"]

        print(f"[{idx}/{len(TEST_CASES)}] Q{qid} [{diff}] {desc}")
        print(f"  Q: {question[:90]}")

        item = {
            "question_id": qid, "desc": desc, "difficulty": diff,
            "question": question, "gold_sql": gold_sql,
            "status": "running", "elapsed_s": 0,
        }
        t1 = time.time()

        try:
            session_id = core.create_session(f"sqlonly_q{qid}", user_id=user_id)
            db_config = {
                "dialect": "duckdb", "file": duckdb_path,
                "display_name": f"sqlonly_q{qid}",
            }
            persist_db_connection_for_session(
                core, session_id, user_id, db_config,
                extra_metadata={"dataspace_id": space_id},
            )

            sql_detected = False

            def stop_after_sql(event) -> bool:
                nonlocal sql_detected
                if (
                    event.kind == "tool.completed"
                    and event.data.get("name") == "db_execute_sql"
                ):
                    sql_detected = True
                    return True
                return False

            runtime_result = await runtime_client.collect(
                QueryRequest(
                    query=question,
                    session_id=session_id,
                    principal=Principal(subject=user_id, kind="service"),
                    model_preset="fast",
                ),
                event_handler=stop_after_sql,
            )
            query_result = project_legacy_result(runtime_result)

            elapsed = time.time() - t1
            item["elapsed_s"] = round(elapsed, 1)
            item["cancelled_after_sql"] = sql_detected

            pred_sql = extract_predicted_sql(query_result.get("tool_calls_log", []))
            all_sqls = extract_all_sqls(query_result.get("tool_calls_log", []))
            item["pred_sql"] = pred_sql
            item["sql_attempts"] = len(all_sqls)
            item["repair_used"] = any(s.get("status") == "error" for s in all_sqls[:-1]) and len(all_sqls) > 1
            item["tool_count"] = len(query_result.get("tool_calls_log", []))
            item["tools_used"] = list(dict.fromkeys(
                tc["name"] for tc in (query_result.get("tool_calls_log") or [])
            ))
            item["agent_status"] = query_result.get("status", "?")

            if not pred_sql:
                item["status"] = "no_sql"
                item["ex_match"] = False
                item["ex_reason"] = "agent did not execute any SQL"
                print(f"  X No SQL. tools: {item['tools_used']}")
            else:
                from src.services.db_engine import invalidate_connector
                invalidate_connector(db_config)

                gold_rows, gold_cols, gold_err = _execute_sql_on_duckdb(duckdb_path, gold_sql)
                pred_rows, pred_cols, pred_err = _execute_sql_on_duckdb(duckdb_path, pred_sql)

                item["gold_error"] = gold_err
                item["pred_error"] = pred_err
                item["pred_rows_count"] = len(pred_rows)
                item["gold_rows_count"] = len(gold_rows)

                if gold_err:
                    item["status"] = "gold_error"
                    item["ex_match"] = False
                    item["ex_reason"] = gold_err[:80]
                    print(f"  X Gold SQL failed: {gold_err[:60]}")
                elif pred_err:
                    item["status"] = "pred_error"
                    item["ex_match"] = False
                    item["ex_reason"] = pred_err[:80]
                    print(f"  X SQL error: {pred_err[:60]}")
                else:
                    match, reason = compare_execution_results(pred_rows, gold_rows, pred_cols, gold_cols)
                    item["ex_match"] = match
                    item["ex_reason"] = reason
                    item["status"] = "ok" if match else "mismatch"
                    flag = "OK" if match else "MISMATCH"
                    print(f"  [{flag}] pred={len(pred_rows)}r/{len(pred_cols)}c gold={len(gold_rows)}r/{len(gold_cols)}c")

            print(f"  time={elapsed:.1f}s tools={item['tool_count']} sql_attempts={item['sql_attempts']}")
            print()

        except Exception as exc:
            item["elapsed_s"] = round(time.time() - t1, 1)
            item["status"] = "exception"
            item["ex_match"] = False
            item["ex_reason"] = str(exc)[:120]
            print(f"  X Exception: {exc}")

        results.append(item)

    # summary
    total = len(results)
    ok = sum(1 for r in results if r.get("ex_match"))
    mism = sum(1 for r in results if r.get("status") == "mismatch")
    no_sql = sum(1 for r in results if r.get("status") == "no_sql")
    pred_err = sum(1 for r in results if r.get("status") == "pred_error")
    gold_err = sum(1 for r in results if r.get("status") == "gold_error")
    agent_err = sum(1 for r in results if r.get("status") == "agent_error")
    exc_cnt = sum(1 for r in results if r.get("status") == "exception")
    repairs = sum(1 for r in results if r.get("repair_used"))

    # by difficulty
    by_diff = {}
    for r in results:
        d = r.get("difficulty", "?")
        by_diff.setdefault(d, {"total": 0, "ok": 0})
        by_diff[d]["total"] += 1
        if r.get("ex_match"):
            by_diff[d]["ok"] += 1

    repairable = total - gold_err
    times = [r["elapsed_s"] for r in results if r.get("elapsed_s")]

    print("=" * 60)
    print("  SQL-only 评测报告 (cancel after db_execute_sql)")
    print("=" * 60)
    print(f"  Execution Accuracy: {ok}/{repairable} ({ok*100//max(repairable,1)}%)")
    print(f"  OK: {ok}  Mismatch: {mism}  NoSQL: {no_sql}  PredErr: {pred_err}  GoldErr: {gold_err}  AgentErr: {agent_err}  Exc: {exc_cnt}")
    print(f"  Repairs: {repairs}")
    print(f"  Avg time: {sum(times)/max(len(times),1):.1f}s  Total: {time.time()-t0:.0f}s")
    for d in sorted(by_diff.keys()):
        v = by_diff[d]
        print(f"  {d:15s}: {v['ok']}/{v['total']} ({v['ok']*100//max(v['total'],1)}%)")
    print("=" * 60)

    out_path = Path("data/dataspaces/bird/sql_only_report.json")
    out_path.parent.mkdir(parents=True, exist_ok=True)
    with open(out_path, "w", encoding="utf-8") as f:
        json.dump({
            "generated_at": __import__("datetime").datetime.now().isoformat(),
            "summary": {"total": total, "ok": ok, "ex_pct": ok*100//max(repairable,1) if repairable else 0},
            "details": results,
        }, f, ensure_ascii=False, indent=2)
    print(f"  json: {out_path}")


if __name__ == "__main__":
    asyncio.run(run())
