"""Deep investigation: repair detection, grounding, SQL accuracy"""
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

def run_query_verbose(query_text, timeout=90):
    """Run query and capture ALL SSE events in detail."""
    result = {
        'events': [],
        'full_text': '',
        'db_query_raw': None,
        'all_tool_events': [],
        'agent_trace': [],
        'error': None,
        'done': False,
        'elapsed_s': None,
    }
    start = time.time()
    payload = {'session_id': SESSION_ID, 'query': query_text, 'deep_thinking': False}
    evt = ''
    try:
        with httpx.stream('POST', f'{BASE}/api/chat/stream',
                          headers=HEADERS, json=payload, timeout=timeout) as resp:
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
                    except:
                        continue
                    result['events'].append((evt, data))
                    if evt == 'token':
                        result['full_text'] += data.get('content', '')
                    elif evt == 'db_query_export':
                        result['db_query_raw'] = data
                    elif evt == 'tool':
                        result['all_tool_events'].append(data)
                    elif evt == 'agent_trace':
                        result['agent_trace'].append(data)
                    elif evt == 'done':
                        result['done'] = True
                        break
                    elif evt == 'error':
                        result['error'] = data.get('message','')
                        break
    except Exception as e:
        result['error'] = str(e)
    result['elapsed_s'] = round(time.time() - start, 1)
    return result

# ─── TEST 1: T6 repair detection ─────────────────────────────────────────────
print("=== T6: Typo-table repair deep investigation ===")
r6 = run_query_verbose('Use dim_tenants table (wrong plural) to count companies per country', timeout=90)
print(f"Done={r6['done']} | Time={r6['elapsed_s']}s")
print(f"DB query raw event:")
if r6['db_query_raw']:
    # print all keys except large ones
    safe = {k: v for k, v in r6['db_query_raw'].items() if k != 'rows'}
    print("  ", json.dumps(safe, ensure_ascii=False, indent=2)[:600])
print(f"Tool events ({len(r6['all_tool_events'])}):")
for t in r6['all_tool_events']:
    print(f"  name={t.get('name')} status={t.get('status')} result={str(t.get('result',''))[:80]}")
print(f"Text (ASCII): {r6['full_text'].encode('ascii','replace').decode()[:300]}")
print()

# ─── TEST 2: T10 grounding verification ──────────────────────────────────────
print("=== T10: Grounding check - avg MRR per plan_tier ===")
r10 = run_query_verbose('What is the average MRR per plan_tier in fact_subscription? Give exact numbers sorted highest to lowest', timeout=90)
print(f"Done={r10['done']} | Time={r10['elapsed_s']}s")

# Get actual numbers from DB
db = r10['db_query_raw']
if db:
    print(f"DB rows={db.get('total_rows')} cols={db.get('columns')}")

# Extract numbers from text
nums_text = re.findall(r'\d[\d,]*\.?\d*', r10['full_text'])
print(f"Numbers in text response: {nums_text[:20]}")

# Check for hallucination: do numbers in text appear in DB export?
print(f"Text (ASCII): {r10['full_text'].encode('ascii','replace').decode()[:500]}")
print()

# ─── TEST 3: T8 schema awareness ─────────────────────────────────────────────
print("=== T8: Schema awareness - tool calls ===")
r8 = run_query_verbose('What tables are in the current data space? How many rows each?', timeout=60)
print(f"Done={r8['done']} | Time={r8['elapsed_s']}s")
known = {'dim_channel','dim_department','dim_feature','dim_org_structure','dim_plan','dim_tenant','fact_subscription'}
# check for phantom tables
mentioned = set(re.findall(r'(?:fact|dim|stg|raw)_\w+', r8['full_text'].lower()))
phantom = mentioned - known
print(f"Tables mentioned in response: {mentioned}")
print(f"Phantom tables (NOT in dataspace): {phantom}")
print(f"Tool calls: {[t.get('name') for t in r8['all_tool_events']]}")
print(f"Text (ASCII): {r8['full_text'].encode('ascii','replace').decode()[:400]}")
print()

# ─── TEST 4: T9 3-table JOIN correctness ─────────────────────────────────────
print("=== T9: 3-table JOIN - correctness check ===")
r9 = run_query_verbose('Count subscriptions by country and plan_tier: JOIN dim_tenant + fact_subscription + dim_plan', timeout=90)
print(f"Done={r9['done']} | Time={r9['elapsed_s']}s")
db9 = r9['db_query_raw']
if db9:
    print(f"DB rows={db9.get('total_rows')} cols={db9.get('columns')}")
kb_tools = [t.get('name') for t in r9['all_tool_events'] if 'kb' in t.get('name','')]
print(f"KB tools used: {kb_tools}")
print(f"Text (ASCII): {r9['full_text'].encode('ascii','replace').decode()[:300]}")

# ─── Latency breakdown ────────────────────────────────────────────────────────
print()
print("=== ADDITIONAL LATENCY TESTS ===")
# Run 3 simple queries to get clean latency numbers
simple_queries = [
    ('simple_count', 'How many rows in fact_subscription?'),
    ('simple_agg',   'What is the total MRR in fact_subscription?'),
    ('chat_only',    'What does MRR stand for?'),
]
for qid, q in simple_queries:
    start = time.time()
    r = run_query_verbose(q, timeout=60)
    t = round(time.time()-start, 1)
    db_rows = r['db_query_raw'].get('total_rows','none') if r['db_query_raw'] else 'none'
    print(f"  {qid:15} {t:5.1f}s  intent={r.get('intent','?'):5}  db_rows={db_rows}")
