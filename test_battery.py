"""OpsMind quantitative test battery - 10 queries"""
import httpx, json, time, re, sys
from datetime import datetime

TOKEN = 'eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9.eyJzdWIiOiIyODBmYmRlOS01MzAwLTQ0YzYtOTJmMS1kODU2MTg5MzJhZDQiLCJpYXQiOjE3NzczODY3ODUsImV4cCI6MTc3Nzk5MTU4NX0.Ng-o2rP2naxYxdm9q8U7EgbrROPaWM-OU9Ri-ei8dgg'
BASE = 'http://localhost:8000'
SESSION_ID = 'b9cc4dc9'

HEADERS = {
    'Authorization': f'Bearer {TOKEN}',
    'Content-Type': 'application/json',
    'Accept': 'text/event-stream',
}

def run_query(query_text, timeout=90):
    result = {
        'query': query_text,
        'start': time.time(),
        'elapsed_s': None,
        'intent': None,
        'tool_calls': [],
        'db_query': None,
        'full_text': '',
        'repair_found': False,
        'error': None,
        'done': False,
        'has_db_result': False,
    }
    payload = {'session_id': SESSION_ID, 'query': query_text, 'deep_thinking': False}

    try:
        with httpx.stream('POST', f'{BASE}/api/chat/stream',
                          headers=HEADERS, json=payload, timeout=timeout) as resp:
            if resp.status_code != 200:
                result['error'] = f'HTTP {resp.status_code}'
                return result
            evt = ''
            for line in resp.iter_lines():
                line = line.strip()
                if not line:
                    continue
                if line.startswith('event:'):
                    evt = line.split(':', 1)[1].strip()
                elif line.startswith('data:'):
                    raw = line.split(':', 1)[1].strip()
                    try:
                        data = json.loads(raw)
                    except Exception:
                        continue
                    if evt == 'intent':
                        result['intent'] = data.get('primary', '')
                    elif evt == 'tool':
                        name = data.get('name', '')
                        status = data.get('status', '')
                        result['tool_calls'].append(f"{name}:{status}")
                    elif evt == 'token':
                        result['full_text'] += data.get('content', '')
                    elif evt == 'db_query_export':
                        result['db_query'] = data
                        result['has_db_result'] = True
                        if data.get('auto_repaired'):
                            result['repair_found'] = True
                    elif evt == 'done':
                        result['done'] = True
                        break
                    elif evt == 'error':
                        result['error'] = data.get('message', 'unknown error')
                        break
    except Exception as e:
        result['error'] = str(e)[:120]

    result['elapsed_s'] = round(time.time() - result['start'], 1)
    return result

tests = [
    ('T1',  'Q1.1 country count',         'dim_tenant: count companies by country, sort descending'),
    ('T2',  'Q1.2 size_tier ratio',        'dim_tenant: count companies by size_tier, include % share to 2dp'),
    ('T3',  'Q1.3 country x industry',     'dim_tenant: show company count by country AND industry as a 2D table'),
    ('T4',  'Q3.1 plan subscription+MRR', 'JOIN fact_subscription and dim_plan: count active subscriptions and sum MRR per plan_tier for Oct 2025 (start_date<=2025-10-31 AND end_date>=2025-10-01 AND status=active)'),
    ('T5',  'Q3.2 MRR vs monthly_price',  'Which plan_tier has biggest gap between sum(mrr) and monthly_price? JOIN fact_subscription+dim_plan'),
    ('T6',  'REPAIR typo-table',           'Use dim_tenants table (wrong plural) to count companies per country'),
    ('T7',  'REPAIR typo-column',          'SELECT plan_tiers, SUM(mrr) FROM fact_subscription GROUP BY plan_tiers'),
    ('T8',  'SCHEMA awareness',            'What tables are in the current data space? How many rows does each table have?'),
    ('T9',  '3-table JOIN',                'Count subscriptions by country and plan_tier: JOIN dim_tenant + fact_subscription + dim_plan'),
    ('T10', 'Grounding check avg MRR',     'What is the average MRR per plan_tier in fact_subscription? Give exact numbers sorted highest to lowest'),
]

print("=" * 72)
print(f"OpsMind Quantitative Test Battery  {datetime.now().strftime('%Y-%m-%d %H:%M')}")
print(f"Session: {SESSION_ID}  Dataspace: cloudwork-test (7 tables)")
print("=" * 72)
print()

results = []
for tid, desc, query in tests:
    print(f"[{tid}] {desc}")
    sys.stdout.flush()
    r = run_query(query)
    results.append((tid, desc, r))

    tools_u = list(dict.fromkeys(t.split(':')[0] for t in r['tool_calls']))
    db_rows = r['db_query'].get('total_rows', '?') if r['db_query'] else 'none'
    repair = 'REPAIRED' if r['repair_found'] else '-'
    status = 'ERROR' if r['error'] else ('OK' if r['done'] else 'PARTIAL')

    print(f"     {status:7} | {r['elapsed_s']:5.1f}s | intent={r['intent']:5} | "
          f"tools={str(tools_u[:3]):40} | rows={str(db_rows):6} | {repair}")
    if r['error']:
        print(f"     ERR: {r['error'][:100]}")
    print()
    sys.stdout.flush()

# ─── SUMMARY ─────────────────────────────────────────────────────────────────
print("=" * 72)
print("QUANTITATIVE SUMMARY")
print("=" * 72)
total = len(results)
ok    = sum(1 for _,_,r in results if r['done'] and not r['error'])
errs  = sum(1 for _,_,r in results if r['error'])
reps  = sum(1 for _,_,r in results if r['repair_found'])
data_mode = sum(1 for _,_,r in results if r['intent'] == 'DATA')
has_db = sum(1 for _,_,r in results if r['has_db_result'])
times = [r['elapsed_s'] for _,_,r in results if r['elapsed_s']]

print(f"Success rate :  {ok}/{total}  ({ok*100//total}%)")
print(f"Errors       :  {errs}/{total}")
print(f"Auto-repairs :  {reps}/{total}")
print(f"DATA routing :  {data_mode}/{total}")
print(f"DB results   :  {has_db}/{total}")
print(f"Avg latency  :  {sum(times)/len(times):.1f}s")
print(f"Min/Max      :  {min(times):.1f}s / {max(times):.1f}s")
print()

# Grounding verification - T10
for tid, desc, r in results:
    if tid == 'T10':
        print("--- T10 GROUNDING VERIFICATION ---")
        if r['db_query']:
            print(f"DB result rows: {r['db_query'].get('total_rows','?')}")
        # extract numbers >=3 digits from response text
        nums_text = re.findall(r'\b\d[\d,.]+\b', r['full_text'])
        print(f"Numbers in text: {nums_text[:15]}")
        print(f"Text snippet: {r['full_text'][:400]}")

# Schema hallucination check - T8
for tid, desc, r in results:
    if tid == 'T8':
        print("\n--- T8 SCHEMA HALLUCINATION CHECK ---")
        known_tables = {'dim_channel','dim_department','dim_feature','dim_org_structure',
                        'dim_plan','dim_tenant','fact_subscription'}
        # find table-like names in response
        mentioned = re.findall(r'\b(?:fact|dim|stg|raw|ods|dws|ads)_\w+', r['full_text'])
        mentioned_set = set(m.lower() for m in mentioned)
        phantom = mentioned_set - known_tables
        print(f"Tables mentioned: {mentioned_set}")
        print(f"Phantom tables (hallucinated): {phantom}")
        print(f"Tool calls made: {r['tool_calls']}")
