#!/bin/bash
# =============================================================
# OpsMind 一键部署脚本
# 适用：Ubuntu 22.04 LTS（腾讯云 / 阿里云 / 其他 VPS）
#
# 用法：
#   bash deploy.sh                      # 首次部署
#   bash deploy.sh --update             # 拉取新代码并重启服务
#   DOMAIN=yourdomain.com bash deploy.sh  # 指定域名（启用 SSL）
# =============================================================
set -e

PROJECT_DIR="/opt/opsmind"
PYTHON_BIN="python3"
NODE_VERSION="20"
DOMAIN="${DOMAIN:-}"
UPDATE_ONLY=false

# ── 解析参数 ──────────────────────────────────────────────────
for arg in "$@"; do
  case $arg in
    --update) UPDATE_ONLY=true ;;
  esac
done

log()  { echo -e "\033[1;32m[OpsMind]\033[0m $*"; }
warn() { echo -e "\033[1;33m[WARN]\033[0m $*"; }
err()  { echo -e "\033[1;31m[ERROR]\033[0m $*"; exit 1; }

# ── 检查 root ────────────────────────────────────────────────
[ "$(id -u)" -eq 0 ] || err "请使用 root 用户运行此脚本"

# ── 仅更新模式 ───────────────────────────────────────────────
if [ "$UPDATE_ONLY" = true ]; then
  log "拉取最新代码..."
  cd "$PROJECT_DIR"
  git pull
  log "更新 Python 依赖..."
  .venv/bin/pip install -r requirements.txt -q
  log "重新构建前端..."
  cd frontend && npm install --silent && npm run build && cd ..
  log "重启服务..."
  systemctl restart opsmind-backend opsmind-frontend
  log "更新完成！"
  exit 0
fi

# ═══════════════════════════════════════════════════════════════
# 首次部署流程
# ═══════════════════════════════════════════════════════════════

log "=== 1/7 更新系统包 ==="
apt-get update -qq
apt-get install -y -qq git curl wget nginx certbot python3-certbot-nginx \
  python3 python3-pip python3-venv build-essential libssl-dev

# ── Node.js ──────────────────────────────────────────────────
if ! command -v node &>/dev/null || [[ "$(node -v)" != v${NODE_VERSION}* ]]; then
  log "安装 Node.js ${NODE_VERSION}..."
  curl -fsSL https://deb.nodesource.com/setup_${NODE_VERSION}.x | bash - >/dev/null 2>&1
  apt-get install -y -qq nodejs
fi
log "Node.js: $(node -v)  npm: $(npm -v)"

# ── 代码目录 ──────────────────────────────────────────────────
log "=== 2/7 准备项目目录 ==="
if [ ! -d "$PROJECT_DIR/.git" ]; then
  err "项目目录不存在或未初始化，请先 git clone 到 $PROJECT_DIR"
fi
cd "$PROJECT_DIR"

# 确保 data 目录结构存在
for dir in data/uploads data/kb_docs data/chroma_db data/exports data/processed data/raw data/testdata; do
  mkdir -p "$dir"
done

# ── 检查 .env ─────────────────────────────────────────────────
log "=== 3/7 检查环境变量 ==="
if [ ! -f .env ]; then
  warn ".env 文件不存在！"
  warn "请先将配置文件传到服务器："
  warn "  scp .env root@$(curl -s ifconfig.me):$PROJECT_DIR/.env"
  warn "然后重新运行此脚本"
  exit 1
fi
log ".env 已就绪"

# ── Python 虚拟环境 ──────────────────────────────────────────
log "=== 4/7 安装 Python 依赖 ==="
if [ ! -d .venv ]; then
  $PYTHON_BIN -m venv .venv
fi
.venv/bin/pip install --upgrade pip -q
.venv/bin/pip install -r requirements.txt -q
log "Python 依赖安装完成"

# ── 前端构建 ─────────────────────────────────────────────────
log "=== 5/7 构建前端 ==="
cd frontend
npm install --silent
npm run build
cd ..
log "前端构建完成"

# ── systemd 服务：后端 ────────────────────────────────────────
log "=== 6/7 配置 systemd 服务 ==="

cat > /etc/systemd/system/opsmind-backend.service << EOF
[Unit]
Description=OpsMind Backend (FastAPI)
After=network.target
Wants=network-online.target

[Service]
Type=simple
User=root
WorkingDirectory=$PROJECT_DIR
EnvironmentFile=$PROJECT_DIR/.env
ExecStart=$PROJECT_DIR/.venv/bin/uvicorn src.api.main:app --host 127.0.0.1 --port 8000 --workers 2
Restart=always
RestartSec=5
StandardOutput=journal
StandardError=journal

[Install]
WantedBy=multi-user.target
EOF

# ── systemd 服务：前端 ────────────────────────────────────────
cat > /etc/systemd/system/opsmind-frontend.service << EOF
[Unit]
Description=OpsMind Frontend (Next.js)
After=network.target opsmind-backend.service

[Service]
Type=simple
User=root
WorkingDirectory=$PROJECT_DIR/frontend
Environment=NODE_ENV=production
Environment=PORT=3000
ExecStart=/usr/bin/npm start
Restart=always
RestartSec=5
StandardOutput=journal
StandardError=journal

[Install]
WantedBy=multi-user.target
EOF

systemctl daemon-reload
systemctl enable opsmind-backend opsmind-frontend
systemctl restart opsmind-backend opsmind-frontend
log "服务已启动"

# ── Nginx 配置 ────────────────────────────────────────────────
log "=== 7/7 配置 Nginx ==="

NGINX_CONF="/etc/nginx/sites-available/opsmind"

if [ -n "$DOMAIN" ]; then
  SERVER_NAME="$DOMAIN www.$DOMAIN"
else
  SERVER_NAME="_"
  warn "未指定域名，Nginx 将匹配所有请求（临时模式）"
fi

cat > "$NGINX_CONF" << EOF
server {
    listen 80;
    server_name $SERVER_NAME;

    # 上传文件大小限制
    client_max_body_size 50M;

    # SSE 流式响应：禁止缓冲
    proxy_buffering off;
    proxy_cache off;

    location / {
        proxy_pass http://127.0.0.1:3000;
        proxy_http_version 1.1;
        proxy_set_header Upgrade \$http_upgrade;
        proxy_set_header Connection 'upgrade';
        proxy_set_header Host \$host;
        proxy_set_header X-Real-IP \$remote_addr;
        proxy_set_header X-Forwarded-For \$proxy_add_x_forwarded_for;
        proxy_set_header X-Forwarded-Proto \$scheme;
        proxy_read_timeout 300s;
    }
}
EOF

ln -sf "$NGINX_CONF" /etc/nginx/sites-enabled/opsmind
rm -f /etc/nginx/sites-enabled/default
nginx -t && systemctl reload nginx
log "Nginx 配置完成"

# ── SSL（有域名时自动签发）───────────────────────────────────
if [ -n "$DOMAIN" ]; then
  log "签发 SSL 证书（Let's Encrypt）..."
  certbot --nginx -d "$DOMAIN" -d "www.$DOMAIN" \
    --non-interactive --agree-tos --email "admin@$DOMAIN" \
    --redirect || warn "SSL 签发失败，请确认域名已解析到此服务器后手动运行：certbot --nginx -d $DOMAIN"
fi

# ── 完成 ─────────────────────────────────────────────────────
echo ""
log "╔════════════════════════════════════════╗"
log "║     OpsMind 部署完成！                  ║"
log "╚════════════════════════════════════════╝"
echo ""
if [ -n "$DOMAIN" ]; then
  log "访问地址：https://$DOMAIN"
else
  SERVER_IP=$(curl -s ifconfig.me 2>/dev/null || echo "<服务器IP>")
  log "访问地址：http://$SERVER_IP"
  log "域名生效后运行：DOMAIN=yourdomain.com bash deploy.sh --ssl"
fi
echo ""
log "常用命令："
log "  查看后端日志：journalctl -u opsmind-backend -f"
log "  查看前端日志：journalctl -u opsmind-frontend -f"
log "  重启服务：    systemctl restart opsmind-backend opsmind-frontend"
log "  更新代码：    bash $PROJECT_DIR/deploy.sh --update"
