"""
真正端到端 NL2SQL 评测 — 调用 LLM Agent 生成 SQL，与 gold SQL 对比

用法：
  python tests/benchmarks/quick_eval.py

功能：
  1. 用你现有的 cloudwork dataspace（含 7 张表 + KB）
  2. 跑多条真实 NL 查询
  3. 从 Agent 的 tool_calls_log 提取生成的 SQL
  4. 执行 gold SQL（预写好的正确答案）
  5. 对比两者执行结果 -> 计算 Execution Accuracy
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

# ─── 测试用例：cloudwork 数据集（dim_tenant, dim_plan, fact_subscription 等 7 表） ───

# 测试用例：cloudwork dataspace 的 7 张表
# dim_tenant(tenant_id,name,industry,size_tier,country,created_at)
# dim_plan(plan_name,plan_tier,monthly_price,annual_price,seat_limit,features)
# dim_channel(channel_id,tenant_id,channel_type,member_count,created_at)
# dim_department(dept_id,tenant_id,dept_name,parent_dept_id)
# dim_feature(feature_key,feature_name,module,category,launched_at)
# dim_org_structure(node_id,parent_node_id,tenant_id,node_type,level)
# fact_subscription(sub_id,tenant_id,plan_tier,start_date,end_date,mrr,status)
TEST_CASES = [
    # ─── simple: 单表聚合 ───
    {"id": 1, "difficulty": "simple", "desc": "COUNT all",
     "question": "How many rows are in dim_tenant?",
     "gold_sql": "SELECT COUNT(*) FROM dim_tenant"},
    {"id": 2, "difficulty": "simple", "desc": "DISTINCT",
     "question": "What are all the distinct industries in dim_tenant? List them alphabetically.",
     "gold_sql": "SELECT DISTINCT industry FROM dim_tenant ORDER BY industry"},
    {"id": 3, "difficulty": "simple", "desc": "GROUP BY + ORDER",
     "question": "How many tenants are there per size_tier? Show size_tier and count, from most to least.",
     "gold_sql": "SELECT size_tier, COUNT(*) AS cnt FROM dim_tenant GROUP BY size_tier ORDER BY cnt DESC"},
    {"id": 4, "difficulty": "simple", "desc": "WHERE equality",
     "question": "List the name and industry of all tenants in country='CN'. Sort by name.",
     "gold_sql": "SELECT name, industry FROM dim_tenant WHERE country = 'CN' ORDER BY name"},
    {"id": 5, "difficulty": "simple", "desc": "GROUP BY country",
     "question": "Count tenants by country. Show country name and count, sorted by count descending.",
     "gold_sql": "SELECT country, COUNT(*) AS cnt FROM dim_tenant GROUP BY country ORDER BY cnt DESC"},
    {"id": 6, "difficulty": "simple", "desc": "SUM mrr",
     "question": "What is the total MRR of all subscriptions? Use fact_subscription, sum the mrr column.",
     "gold_sql": "SELECT SUM(mrr) AS total_mrr FROM fact_subscription"},
    {"id": 7, "difficulty": "simple", "desc": "AVG mrr",
     "question": "What is the average MRR in fact_subscription?",
     "gold_sql": "SELECT AVG(mrr) FROM fact_subscription"},
    {"id": 8, "difficulty": "simple", "desc": "COUNT with WHERE",
     "question": "How many active subscriptions are there? Use fact_subscription, filter status='active'.",
     "gold_sql": "SELECT COUNT(*) FROM fact_subscription WHERE status = 'active'"},

    # ─── moderate: JOIN + 复杂条件 ───
    {"id": 9, "difficulty": "moderate", "desc": "SUM + GROUP BY plan_tier",
     "question": "What is the total MRR per plan_tier? Group fact_subscription by plan_tier, sum mrr. Show plan_tier and total, sorted highest first.",
     "gold_sql": "SELECT plan_tier, SUM(mrr) AS total_mrr FROM fact_subscription GROUP BY plan_tier ORDER BY total_mrr DESC"},
    {"id": 10, "difficulty": "moderate", "desc": "COUNT + GROUP BY status",
     "question": "Count subscriptions by status in fact_subscription. Show status and count.",
     "gold_sql": "SELECT status, COUNT(*) AS cnt FROM fact_subscription GROUP BY status ORDER BY cnt DESC"},
    {"id": 11, "difficulty": "moderate", "desc": "JOIN subscription + tenant",
     "question": "Show total MRR per country. Join fact_subscription with dim_tenant on tenant_id, sum mrr, group by country, sorted highest first.",
     "gold_sql": "SELECT dt.country, SUM(fs.mrr) AS total_mrr FROM fact_subscription fs JOIN dim_tenant dt ON fs.tenant_id = dt.tenant_id GROUP BY dt.country ORDER BY total_mrr DESC"},
    {"id": 12, "difficulty": "moderate", "desc": "JOIN subscription + plan",
     "question": "Count active subscriptions per plan_tier. Join fact_subscription with dim_plan on plan_tier. Filter status='active'. Show plan_tier and count, sorted by count descending.",
     "gold_sql": "SELECT fs.plan_tier, COUNT(*) AS cnt FROM fact_subscription fs JOIN dim_plan dp ON fs.plan_tier = dp.plan_tier WHERE fs.status = 'active' GROUP BY fs.plan_tier ORDER BY cnt DESC"},
    {"id": 13, "difficulty": "moderate", "desc": "DATE range filter",
     "question": "How many subscriptions started in 2025? Count by month. Show month number and count, ordered by month.",
     "gold_sql": "SELECT EXTRACT(MONTH FROM start_date) AS month, COUNT(*) AS cnt FROM fact_subscription WHERE start_date >= '2025-01-01' AND start_date < '2026-01-01' GROUP BY EXTRACT(MONTH FROM start_date) ORDER BY month"},
    {"id": 14, "difficulty": "moderate", "desc": "JOIN channel + tenant",
     "question": "Count channels per country. Join dim_channel with dim_tenant on tenant_id. Group by country, show country and count, sorted highest first.",
     "gold_sql": "SELECT dt.country, COUNT(*) AS channel_cnt FROM dim_channel dc JOIN dim_tenant dt ON dc.tenant_id = dt.tenant_id GROUP BY dt.country ORDER BY channel_cnt DESC"},
    {"id": 15, "difficulty": "moderate", "desc": "HAVING filter",
     "question": "Which countries have more than 20 tenants? Show country name and tenant count.",
     "gold_sql": "SELECT country, COUNT(*) AS cnt FROM dim_tenant GROUP BY country HAVING COUNT(*) > 20 ORDER BY cnt DESC"},
    {"id": 16, "difficulty": "moderate", "desc": "Multi-column GROUP BY",
     "question": "Count tenants by country AND industry. Show country, industry, count. Sort by country then count descending.",
     "gold_sql": "SELECT country, industry, COUNT(*) AS cnt FROM dim_tenant GROUP BY country, industry ORDER BY country, cnt DESC"},

    # ─── challenging: 复杂 JOIN / 子查询 / repair 场景 ───
    {"id": 17, "difficulty": "challenging", "desc": "Three-table JOIN",
     "question": "Count subscriptions per country AND plan_tier. Join fact_subscription, dim_tenant, dim_plan. Show country, plan_tier, count. Sort by country, count descending.",
     "gold_sql": "SELECT dt.country, dp.plan_tier, COUNT(*) AS cnt FROM fact_subscription fs JOIN dim_tenant dt ON fs.tenant_id = dt.tenant_id JOIN dim_plan dp ON fs.plan_tier = dp.plan_tier GROUP BY dt.country, dp.plan_tier ORDER BY dt.country, cnt DESC"},
    {"id": 18, "difficulty": "challenging", "desc": "Top-N with ORDER + LIMIT",
     "question": "Find the top 10 tenants by total MRR. Show tenant name and total MRR, highest first.",
     "gold_sql": "SELECT dt.name, SUM(fs.mrr) AS total_mrr FROM dim_tenant dt JOIN fact_subscription fs ON dt.tenant_id = fs.tenant_id GROUP BY dt.tenant_id, dt.name ORDER BY total_mrr DESC LIMIT 10"},
    {"id": 19, "difficulty": "challenging", "desc": "NOT IN subquery",
     "question": "Which tenants have no subscriptions? List their tenant_id and name, ordered by name.",
     "gold_sql": "SELECT tenant_id, name FROM dim_tenant WHERE tenant_id NOT IN (SELECT DISTINCT tenant_id FROM fact_subscription) ORDER BY name"},
    {"id": 20, "difficulty": "challenging", "desc": "REPAIR — 表名拼写错误",
     "question": "Count rows in dim_tenants (note: the table name has a typo 'dim_tenants' — the actual table is dim_tenant).",
     "gold_sql": "SELECT COUNT(*) FROM dim_tenant"},
    {"id": 21, "difficulty": "challenging", "desc": "REPAIR — 列名错误",
     "question": "Show company_name and industry from dim_tenant (note: the correct column name is 'name', not 'company_name').",
     "gold_sql": "SELECT name, industry FROM dim_tenant"},
    {"id": 22, "difficulty": "challenging", "desc": "REPAIR — 两处错误",
     "question": "SELECT tenant_name, country FROM dim_tenant where country='China' (note: correct column is 'name' not 'tenant_name', and country value is 'CN' not 'China').",
     "gold_sql": "SELECT name, country FROM dim_tenant WHERE country = 'CN'"},
    {"id": 23, "difficulty": "challenging", "desc": "复杂条件 AND + BETWEEN",
     "question": "Count subscriptions with mrr between 1000 and 10000 and status='active' that started in 2025. Show plan_tier and count.",
     "gold_sql": "SELECT plan_tier, COUNT(*) AS cnt FROM fact_subscription WHERE mrr BETWEEN 1000 AND 10000 AND status = 'active' AND start_date >= '2025-01-01' AND start_date < '2026-01-01' GROUP BY plan_tier ORDER BY cnt DESC"},
    {"id": 24, "difficulty": "challenging", "desc": "CASE conditional aggregation",
     "question": "Group subscriptions into high-value (mrr>=5000) vs low-value (mrr<5000). Show value_group and count.",
     "gold_sql": "SELECT CASE WHEN mrr >= 5000 THEN 'high' ELSE 'low' END AS value_group, COUNT(*) AS cnt FROM fact_subscription GROUP BY CASE WHEN mrr >= 5000 THEN 'high' ELSE 'low' END ORDER BY cnt DESC"},
    {"id": 25, "difficulty": "challenging", "desc": "EXTRACT year-month",
     "question": "Count subscriptions by start month (format YYYY-MM). Use fact_subscription, group by year-month, sorted chronologically.",
     "gold_sql": "SELECT FORMAT('{:d}-{:02d}', EXTRACT(YEAR FROM start_date), EXTRACT(MONTH FROM start_date)) AS ym, COUNT(*) AS cnt FROM fact_subscription GROUP BY ym ORDER BY ym"},
]


def find_existing_dataspace():
    """找到 cloudwork dataspace 的 space_id 和 duckdb 路径"""
    import sqlite3
    reg_path = Path("data/dataspaces/_registry.sqlite3")
    if not reg_path.exists():
        return None, None
    con = sqlite3.connect(str(reg_path))
    con.row_factory = sqlite3.Row
    # 优先找有 KB 的（即导入过 CSV 的）
    rows = con.execute(
        "SELECT id, name, db_path FROM dataspaces WHERE name LIKE '%cloudwork%' ORDER BY last_active_at DESC"
    ).fetchall()
    con.close()
    for r in rows:
        db_path = Path(r["db_path"])
        if db_path.exists() and db_path.stat().st_size > 100_000:  # >100KB = 有数据
            return r["id"], str(db_path.resolve())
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

    # 找现有 dataspace
    space_id, duckdb_path = find_existing_dataspace()
    if not space_id:
        print("[FAIL] 未找到可用的 cloudwork dataspace")
        print("  请先通过 Web UI 上传 CSV 并构建一个 DataSpace")
        return

    print(f"使用 DataSpace: {space_id}")
    print(f"DuckDB: {duckdb_path}")
    print()

    core = get_core()
    runtime_client = QueryRuntimeClient(get_or_create_query_runtime(core))
    eval_user_id = "quick_eval_user"
    results = []
    t0 = time.time()

    for idx, tc in enumerate(TEST_CASES, 1):
        qid = tc["id"]
        desc = tc["desc"]
        question = tc["question"]
        gold_sql = tc["gold_sql"]
        diff = tc["difficulty"]

        print(f"[{idx}/{len(TEST_CASES)}] Q{qid} [{diff}] {desc}")
        print(f"  Q: {question}")

        item = {
            "question_id": qid, "desc": desc, "difficulty": diff,
            "question": question, "gold_sql": gold_sql,
            "status": "running", "elapsed_s": 0,
        }
        t1 = time.time()

        try:
            # 1. 新建 session
            session_id = core.create_session(f"quick_eval_q{qid}", user_id=eval_user_id)

            # 2. 绑定 DataSpace
            db_config = {
                "dialect": "duckdb",
                "file": duckdb_path,
                "display_name": f"quick_eval_q{qid}",
            }
            persist_db_connection_for_session(
                core, session_id, eval_user_id, db_config,
                extra_metadata={"dataspace_id": space_id},
            )

            # 3. 调 Agent
            print("  -> 调用 Agent (ReAct + LLM) ...")
            runtime_result = await runtime_client.collect(
                QueryRequest(
                    query=question,
                    session_id=session_id,
                    principal=Principal(subject=eval_user_id, kind="service"),
                    model_preset="fast",
                )
            )
            query_result = project_legacy_result(runtime_result)
            elapsed = time.time() - t1
            item["elapsed_s"] = round(elapsed, 1)

            # 4. 提取生成的 SQL
            pred_sql = extract_predicted_sql(query_result.get("tool_calls_log", []))
            all_sqls = extract_all_sqls(query_result.get("tool_calls_log", []))
            item["pred_sql"] = pred_sql
            item["sql_attempts"] = len(all_sqls)
            item["tool_count"] = len(query_result.get("tool_calls_log", []))
            item["tools_used"] = list(dict.fromkeys(
                tc["name"] for tc in (query_result.get("tool_calls_log") or [])
            ))

            status = query_result.get("status", "?")
            item["agent_status"] = status

            if status == "error":
                item["status"] = "agent_error"
                item["ex_match"] = False
                item["ex_reason"] = query_result.get("error", "?")
                print(f"  X Agent error: {item['ex_reason'][:80]}")
            elif not pred_sql:
                item["status"] = "no_sql"
                item["ex_match"] = False
                item["ex_reason"] = "agent did not execute any SQL"
                print(f"  X No SQL generated. Tools used: {item['tools_used']}")
            else:
                # 5. 释放 agent 持有的 DuckDB 连接锁
                from src.services.db_engine import invalidate_connector
                invalidate_connector(db_config)
                # 6. 执行 gold + pred SQL，比对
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
                    print(f"  X Gold SQL failed: {gold_err[:80]}")
                elif pred_err:
                    item["status"] = "pred_error"
                    item["ex_match"] = False
                    item["ex_reason"] = pred_err[:80]
                    print(f"  X Pred SQL failed: {pred_err[:80]}")
                    print(f"  Pred SQL: {pred_sql[:120]}")
                else:
                    match, reason = compare_execution_results(
                        pred_rows, gold_rows, pred_cols, gold_cols,
                    )
                    item["ex_match"] = match
                    item["ex_reason"] = reason
                    item["status"] = "ok" if match else "mismatch"
                    flag = "[OK]" if match else "X"
                    print(f"  {flag} EX={'match' if match else 'mismatch'} | "
                          f"pred={len(pred_rows)}r/{len(pred_cols)}c, "
                          f"gold={len(gold_rows)}r/{len(gold_cols)}c")

            print(f"  [TIME] {elapsed:.1f}s | tools={item['tool_count']} | attempts={item['sql_attempts']}")
            print()

        except Exception as exc:
            item["elapsed_s"] = round(time.time() - t1, 1)
            item["status"] = "exception"
            item["ex_match"] = False
            item["ex_reason"] = str(exc)[:120]
            print(f"  X Exception: {exc}")

        results.append(item)

    # ── 汇总 ──
    total = len(results)
    ok = sum(1 for r in results if r.get("ex_match"))
    mism = sum(1 for r in results if r.get("status") == "mismatch")
    no_sql = sum(1 for r in results if r.get("status") == "no_sql")
    pred_err_cnt = sum(1 for r in results if r.get("status") == "pred_error")
    agent_err_cnt = sum(1 for r in results if r.get("status") == "agent_error")
    gold_err_cnt = sum(1 for r in results if r.get("status") == "gold_error")
    exc_cnt = sum(1 for r in results if r.get("status") == "exception")
    elapsed_total = time.time() - t0

    print("=" * 60)
    print("  端到端 NL2SQL 评测报告")
    print("=" * 60)
    print(f"  数据源: cloudwork (7 tables with KB)")
    print(f"  测试题数: {total}")
    print(f"  ─────────────────────────────")
    repairable = total - gold_err_cnt
    print(f"  Execution Accuracy: {ok}/{repairable} ({ok*100//max(repairable,1)}%)")
    print(f"  ─────────────────────────────")
    print(f"  [OK] 正确匹配 : {ok}")
    print(f"  X 结果不匹配: {mism}")
    print(f"  X 未生成SQL : {no_sql}")
    print(f"  X SQL执行失败: {pred_err_cnt}")
    print(f"  X Gold失败   : {gold_err_cnt}")
    print(f"  X Agent错误  : {agent_err_cnt}")
    print(f"  X 异常       : {exc_cnt}")
    print(f"  ─────────────────────────────")
    times = [r["elapsed_s"] for r in results if r.get("elapsed_s")]
    print(f"  平均延迟: {sum(times)/max(len(times),1):.1f}s")
    print(f"  总耗时  : {elapsed_total:.0f}s")
    print("=" * 60)

    # 保存结果
    output = {
        "generated_at": __import__("datetime").datetime.now().isoformat(),
        "model": "fast",
        "summary": {"total": total, "ok": ok, "ex_pct": ok*100//max(repairable,1) if repairable else 0},
        "details": results,
    }
    out_path = Path("data/dataspaces/bird/quick_eval_report.json")
    out_path.parent.mkdir(parents=True, exist_ok=True)
    with open(out_path, "w", encoding="utf-8") as f:
        json.dump(output, f, ensure_ascii=False, indent=2)
    print(f"\n详细结果: {out_path}")


if __name__ == "__main__":
    asyncio.run(run())
