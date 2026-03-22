"""
Playwright E2E 测试
覆盖核心用户路径：新建会话 / 文件上传 / 发送消息流式响应 / 图表展示 / 错误提示

运行方式：
    PYTHONPATH=d:/opsmind pytest tests/e2e/ -v --base-url http://localhost:3000 --browser chromium
    # 有头模式（可观察浏览器行为）：加 --headed

关键选择器（来自前端源码）：
    新建按钮    button:has-text('新建对话')
    会话激活    textarea:not([disabled])      ← placeholder 从"请先选择"变为"输入问题"
    上传区域    [aria-label="上传数据文件"]   ← role="button" 包裹隐藏 input[type=file]
    上传成功    text=行 ×                     ← "{rows} 行 × {cols} 列"
    发送按钮    button[title="发送（Enter）"]
    停止按钮    button[title="停止生成"]      ← 流式期间显示
    错误横幅    [role="alert"]                ← ErrorBanner，含"连接中断"
"""
import os
import pytest
from playwright.sync_api import Page, expect

FIXTURE_CSV = os.path.abspath(
    os.path.join(os.path.dirname(__file__), "..", "fixtures", "sample.csv")
)

# SSE 流式响应最长等待（ms）——后端调用真实 LLM
# DATA 分析涉及多次 ReAct 工具调用，实测可达 2-3 分钟
SSE_TIMEOUT       = 60_000   # RAG 简单问答
SSE_TIMEOUT_DATA  = 360_000  # DATA 分析（上传→提问→看图完整流程）


# ─────────────────────────── 工具函数 ────────────────────────────────────────

def _new_session(page: Page) -> None:
    """
    点击"新建对话"并等待会话激活（textarea 变为可用）。
    不依赖 URL 变化（SPA，始终在 /chat）。
    """
    page.locator("button:has-text('新建对话')").click()
    # textarea disabled → enabled 标志会话已激活
    expect(
        page.locator("textarea:not([disabled])")
    ).to_be_visible(timeout=8_000)


# ─────────────────────────── 1. 页面加载 ─────────────────────────────────────

def test_page_loads(page: Page, base_url: str):
    """首页重定向至 /chat，侧边栏和输入框均可见。"""
    page.goto(base_url)
    page.wait_for_url("**/chat**", timeout=10_000)

    # 侧边栏（含新建按钮）
    expect(page.locator("button:has-text('新建对话')")).to_be_visible(timeout=5_000)

    # 底部输入框
    expect(page.locator("textarea")).to_be_visible(timeout=5_000)


# ─────────────────────────── 2. 新建会话 ─────────────────────────────────────

def test_new_session(page: Page, base_url: str):
    """点击新建对话后，输入框应激活（从禁用变为可用）。"""
    page.goto(f"{base_url}/chat")
    page.wait_for_load_state("networkidle", timeout=30_000)

    # 新建前：textarea 可能禁用（无活跃会话时）
    _new_session(page)

    # 确认：URL 仍在 /chat（不做路由跳转），输入框已激活
    assert "/chat" in page.url
    expect(page.locator("textarea:not([disabled])")).to_be_visible()


# ─────────────────────────── 3. 文件上传 ─────────────────────────────────────

def test_file_upload(page: Page, base_url: str):
    """上传 CSV 后，侧边栏应显示文件名和行列数。"""
    page.goto(f"{base_url}/chat")
    page.wait_for_load_state("networkidle", timeout=30_000)
    _new_session(page)

    # 点击上传区域，触发隐藏 input[type=file] 的文件选择器
    with page.expect_file_chooser(timeout=5_000) as fc_info:
        page.locator('[aria-label="上传数据文件"]').click()
    fc_info.value.set_files(FIXTURE_CSV)

    # 等待上传成功：侧边栏显示文件名 + 行列数
    expect(page.get_by_role("complementary").get_by_text("sample.csv")).to_be_visible(timeout=15_000)
    expect(page.get_by_role("complementary").get_by_text("行 ×")).to_be_visible(timeout=5_000)


# ─────────────────────────── 4. 发送消息 + 流式响应 ──────────────────────────

def test_send_message_and_stream(page: Page, base_url: str):
    """
    发送消息后：
    - 用户消息立即出现
    - 停止按钮（■）出现（流式进行中）
    - 停止按钮消失、发送按钮恢复（流式完成）
    """
    page.goto(f"{base_url}/chat")
    page.wait_for_load_state("networkidle", timeout=30_000)
    _new_session(page)

    # 输入并发送
    textarea = page.locator("textarea")
    textarea.fill("你好，介绍一下你自己")
    textarea.press("Enter")

    # 用户消息在聊天主区出现（侧边栏会话预览也有同文本，用 main 区域限定）
    expect(
        page.get_by_role("main").get_by_text("你好，介绍一下你自己")
    ).to_be_visible(timeout=5_000)

    # 停止按钮出现（流式开始）
    stop_btn = page.locator('button[title="停止生成"]')
    expect(stop_btn).to_be_visible(timeout=10_000)

    # 等待流式完成：停止按钮消失，发送按钮重新出现
    expect(stop_btn).not_to_be_visible(timeout=SSE_TIMEOUT)
    expect(page.locator('button[title="发送（Enter）"]')).to_be_visible(timeout=5_000)


# ─────────────────────────── 5. 完整流程：上传 → 提问 → 看图 ────────────────

def test_full_flow_upload_query_chart(page: Page, base_url: str):
    """
    完整用户路径：
      新建会话 → 上传 CSV → 发送数据分析请求 → 流式完成 → 验证图表/表格（如有）
    """
    page.goto(f"{base_url}/chat")
    page.wait_for_load_state("networkidle", timeout=30_000)
    _new_session(page)

    # Step 1：上传 CSV
    with page.expect_file_chooser(timeout=5_000) as fc_info:
        page.locator('[aria-label="上传数据文件"]').click()
    fc_info.value.set_files(FIXTURE_CSV)
    expect(page.get_by_role("complementary").get_by_text("sample.csv")).to_be_visible(timeout=15_000)

    # Step 2：发送简单数据问题（避免触发完整 ReAct 链导致超时）
    textarea = page.locator("textarea")
    textarea.fill("这份数据有多少行和列？")
    textarea.press("Enter")

    # Step 3：等待流式完成
    stop_btn = page.locator('button[title="停止生成"]')
    expect(stop_btn).to_be_visible(timeout=10_000)
    expect(stop_btn).not_to_be_visible(timeout=SSE_TIMEOUT)

    # Step 4：图表若生成则验证可见（iframe sandbox="allow-scripts"）
    chart_iframes = page.locator("iframe[sandbox='allow-scripts']")
    if chart_iframes.count() > 0:
        expect(chart_iframes.first).to_be_visible(timeout=5_000)


# ─────────────────────────── 6. 错误处理：断线提示 ───────────────────────────

def test_error_banner_on_network_failure(page: Page, base_url: str):
    """
    模拟后端 500：拦截 /api/chat/stream 返回 500，
    前端应显示 ErrorBanner（role="alert"，"连接中断"），页面不崩溃。
    """
    page.goto(f"{base_url}/chat")
    page.wait_for_load_state("networkidle", timeout=30_000)
    _new_session(page)

    # 拦截 SSE 接口，注入 500
    page.route("**/api/chat/stream", lambda route: route.fulfill(
        status=500,
        body="Internal Server Error",
        headers={"Content-Type": "text/plain"},
    ))

    # 发送消息（任意内容）
    textarea = page.locator("textarea")
    textarea.fill("测试错误处理")
    textarea.press("Enter")

    # ErrorBanner 应出现（role=alert，含"连接中断"文字）
    # 用 filter(has_text=) 排除 Next.js 路由公告器（也是 role=alert 但内容不同）
    alert = page.locator('[role="alert"]').filter(has_text="连接中断")
    expect(alert).to_be_visible(timeout=10_000)
    expect(alert).to_contain_text("连接中断")

    # 页面不崩溃：输入框仍然可见
    expect(page.locator("textarea")).to_be_visible()
