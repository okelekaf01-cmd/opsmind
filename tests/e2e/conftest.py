"""
Playwright E2E 测试 fixtures

运行前提：
  1. uvicorn src.api.main:app --port 8000
  2. cd frontend && npm run build && npm start   （production 模式，3000 端口）
  确保两端均已就绪再执行：
      pytest tests/e2e/ -v

安装依赖（首次）：
    pip install -r requirements-dev.txt
    playwright install chromium
"""
import os
import pytest


# pytest-playwright 内置 base_url fixture，可通过 --base-url 命令行参数覆盖
# 默认指向本地 Next.js production server
@pytest.fixture(scope="session")
def base_url():
    return os.getenv("FRONTEND_URL", "http://localhost:3000")


# 复用 pytest-playwright 提供的 page fixture，无需额外配置
# browser / context / page 均由 pytest-playwright 自动管理
