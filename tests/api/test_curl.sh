#!/bin/bash
# OpsMind FastAPI 接口 curl 测试脚本
# 用法：bash tests/api/test_curl.sh
# 前提：FastAPI 服务已在 localhost:8000 运行

set -e
BASE="http://localhost:8000"
GREEN="\033[32m"
RED="\033[31m"
RESET="\033[0m"

pass() { echo -e "${GREEN}[PASS]${RESET} $1"; }
fail() { echo -e "${RED}[FAIL]${RESET} $1"; exit 1; }

echo "========================================"
echo " OpsMind API curl 测试"
echo "========================================"

# ── 1. 健康检查 ─────────────────────────────
echo ""
echo "1. GET /api/health"
RESP=$(curl -sf "$BASE/api/health")
echo "$RESP" | python3 -m json.tool
echo "$RESP" | python3 -c "import sys,json; d=json.load(sys.stdin); assert d['status']=='ok'" \
  && pass "health check" || fail "health check"

# ── 2. 创建会话 ─────────────────────────────
echo ""
echo "2. POST /api/sessions"
RESP=$(curl -sf -X POST "$BASE/api/sessions" \
  -H "Content-Type: application/json" \
  -d '{"name": "curl测试会话"}')
echo "$RESP" | python3 -m json.tool
SESSION_ID=$(echo "$RESP" | python3 -c "import sys,json; print(json.load(sys.stdin)['session_id'])")
echo "  => session_id: $SESSION_ID"
pass "create session"

# ── 3. 列出会话 ─────────────────────────────
echo ""
echo "3. GET /api/sessions"
RESP=$(curl -sf "$BASE/api/sessions")
echo "$RESP" | python3 -m json.tool
echo "$RESP" | python3 -c "import sys,json; d=json.load(sys.stdin); assert len(d['sessions'])>0" \
  && pass "list sessions" || fail "list sessions"

# ── 4. 重命名会话 ────────────────────────────
echo ""
echo "4. PATCH /api/sessions/$SESSION_ID"
RESP=$(curl -sf -X PATCH "$BASE/api/sessions/$SESSION_ID" \
  -H "Content-Type: application/json" \
  -d '{"name": "重命名测试"}')
echo "$RESP" | python3 -m json.tool
echo "$RESP" | python3 -c "import sys,json; d=json.load(sys.stdin); assert d['success']==True" \
  && pass "rename session" || fail "rename session"

# ── 5. 文件上传（可选，需要 test.csv） ────────
echo ""
echo "5. POST /api/upload (跳过，如需测试请放 test.csv 到项目根目录)"
if [ -f "test.csv" ]; then
  RESP=$(curl -sf -X POST "$BASE/api/files/upload" \
    -F "file=@test.csv" \
    -F "session_id=$SESSION_ID")
  echo "$RESP" | python3 -m json.tool
  echo "$RESP" | python3 -c "import sys,json; d=json.load(sys.stdin); assert d['success']==True" \
    && pass "upload file" || fail "upload file"
else
  echo "  => test.csv 不存在，跳过上传测试"
fi

# ── 6. SSE 流式对话 ──────────────────────────
echo ""
echo "6. POST /api/chat/stream (RAG 查询，输出前 10 行)"
curl -sf -N -X POST "$BASE/api/chat/stream" \
  -H "Content-Type: application/json" \
  -d "{\"session_id\": \"$SESSION_ID\", \"query\": \"你好，介绍一下你自己\"}" \
  | head -20
pass "SSE stream (manual verify output above)"

# ── 7. 删除会话 ─────────────────────────────
echo ""
echo "7. DELETE /api/sessions/$SESSION_ID"
RESP=$(curl -sf -X DELETE "$BASE/api/sessions/$SESSION_ID")
echo "$RESP" | python3 -m json.tool
echo "$RESP" | python3 -c "import sys,json; d=json.load(sys.stdin); assert d['success']==True" \
  && pass "delete session" || fail "delete session"

echo ""
echo "========================================"
echo " 全部测试通过 ✓"
echo "========================================"
