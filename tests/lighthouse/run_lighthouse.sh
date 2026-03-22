#!/bin/bash
# OpsMind Lighthouse 性能检查脚本
#
# 运行前提（production 模式）：
#   cd frontend && npm run build && npm start &   # 前台启动后在另一终端运行本脚本
#   或使用 PM2：pm2 start "npm start" --name opsmind-frontend
#
# 依赖：
#   npm install -g lighthouse                    # 安装 Lighthouse CLI
#   npx playwright install chromium             # Lighthouse 依赖 Chrome/Chromium
#
# 用法：
#   bash tests/lighthouse/run_lighthouse.sh
#   bash tests/lighthouse/run_lighthouse.sh --url http://localhost:3000/chat
#
# 验收标准（来自开发文档 §9）：
#   Lighthouse Performance  ≥ 80
#   FCP（First Contentful Paint）≤ 2s（localhost）

set -e

GREEN="\033[32m"
RED="\033[31m"
YELLOW="\033[33m"
RESET="\033[0m"

pass()  { echo -e "${GREEN}[PASS]${RESET} $1"; }
fail()  { echo -e "${RED}[FAIL]${RESET} $1"; }
warn()  { echo -e "${YELLOW}[WARN]${RESET} $1"; }
info()  { echo -e "       $1"; }

TARGET_URL="${1:-http://localhost:3000}"
REPORT_DIR="tests/lighthouse/reports"
REPORT_JSON="$REPORT_DIR/report_$(date +%Y%m%d_%H%M%S).json"

mkdir -p "$REPORT_DIR"

echo "========================================================"
echo " OpsMind Lighthouse 性能检查"
echo " 目标：$TARGET_URL"
echo "========================================================"
echo ""

# ── 1. 检查 Lighthouse 是否可用 ──────────────────────────────────────────────
if ! command -v lighthouse &>/dev/null; then
    fail "lighthouse 未安装，请执行：npm install -g lighthouse"
    exit 1
fi

# ── 2. 检查前端服务是否就绪 ───────────────────────────────────────────────────
echo "检查前端服务..."
if ! curl -sf "$TARGET_URL" -o /dev/null; then
    fail "前端服务未响应（$TARGET_URL），请先启动：cd frontend && npm start"
    exit 1
fi
info "前端服务正常"

# ── 3. 运行 Lighthouse ────────────────────────────────────────────────────────
echo ""
echo "运行 Lighthouse（仅 performance 分类，无头 Chromium）..."
lighthouse "$TARGET_URL" \
    --only-categories=performance \
    --output=json \
    --output-path="$REPORT_JSON" \
    --chrome-flags="--headless --no-sandbox --disable-gpu" \
    --quiet

# ── 4. 解析结果 ───────────────────────────────────────────────────────────────
echo ""
echo "解析报告：$REPORT_JSON"

PERF_SCORE=$(python3 -c "
import json, sys
with open('$REPORT_JSON') as f:
    d = json.load(f)
score = d['categories']['performance']['score']
print(int(score * 100))
")

FCP_MS=$(python3 -c "
import json
with open('$REPORT_JSON') as f:
    d = json.load(f)
fcp = d['audits']['first-contentful-paint']['numericValue']
print(int(fcp))
")

FCP_S=$(python3 -c "print(f'{$FCP_MS / 1000:.2f}')")

echo ""
echo "========================================================"
echo " 结果摘要"
echo "========================================================"
printf "  Performance Score : %s / 100\n" "$PERF_SCORE"
printf "  FCP               : %s ms (%s s)\n" "$FCP_MS" "$FCP_S"
echo "--------------------------------------------------------"

# ── 5. 验收判定 ───────────────────────────────────────────────────────────────
PASS=true

if [ "$PERF_SCORE" -ge 80 ]; then
    pass "Performance Score $PERF_SCORE ≥ 80"
else
    fail "Performance Score $PERF_SCORE < 80（验收不通过）"
    PASS=false
fi

if [ "$FCP_MS" -le 2000 ]; then
    pass "FCP ${FCP_S}s ≤ 2s"
else
    fail "FCP ${FCP_S}s > 2s（验收不通过）"
    PASS=false
fi

echo ""
info "完整 JSON 报告：$REPORT_JSON"

if [ "$PASS" = true ]; then
    echo ""
    echo -e "${GREEN}========================================================"
    echo " 全部性能指标通过 ✓"
    echo -e "========================================================${RESET}"
    exit 0
else
    echo ""
    echo -e "${RED}========================================================"
    echo " 性能指标未达标，请优化后重测"
    echo -e "========================================================${RESET}"
    exit 1
fi
