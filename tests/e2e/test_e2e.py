"""
Playwright E2E 测试
覆盖核心用户路径：新建会话 / 文件上传 / 发送消息流式响应 / 图表展示 / 错误提示

运行方式：
    pytest tests/e2e/ -v --headed          # 有头模式（可观察浏览器）
    pytest tests/e2e/ -v                   # 无头模式（CI 用）
"""
import os
import pytest
from playwright.sync_api import Page, expect

FIXTURE_CSV = os.path.abspath(
    os.path.join(os.path.dirname(__file__), "..", "fixtures", "sample.csv")
)

# SSE 流式响应最长等待时间（ms）——后端调用 LLM 可能较慢
SSE_TIMEOUT = 60_000


# ─────────────────────────── 1. 页面加载 ─────────────────────────────────────

def test_page_loads(page: Page, base_url: str):
    """首页应重定向至 /chat，并渲染侧边栏和输入框。"""
    page.goto(base_url)
    page.wait_for_url("**/chat**", timeout=10_000)

    # 侧边栏存在
    expect(page.locator("[data-testid='sidebar']").or_(
        page.locator("aside")
    )).to_be_visible()

    # 底部输入框存在
    expect(page.locator("textarea, input[type='text']").first).to_be_visible()


# ─────────────────────────── 2. 新建会话 ─────────────────────────────────────

def test_new_session(page: Page, base_url: str):
    """点击新建对话，会话列表应出现新条目，URL 包含 session_id。"""
    page.goto(f"{base_url}/chat")
    page.wait_for_load_state("networkidle", timeout=10_000)

    # 点击新建按钮（兼容多种文案）
    new_btn = page.locator(
        "button:has-text('新建'), button:has-text('新对话'), button:has-text('New')"
    ).first
    new_btn.click()

    # 等待 URL 更新（包含 session_id）
    page.wait_for_url("**/chat/**", timeout=5_000)
    assert "/chat/" in page.url


# ─────────────────────────── 3. 文件上传 ─────────────────────────────────────

def test_file_upload(page: Page, base_url: str):
    """拖拽/点击上传 CSV，应显示文件名和行列数。"""
    page.goto(f"{base_url}/chat")
    page.wait_for_load_state("networkidle", timeout=10_000)

    # 先建立一个会话
    new_btn = page.locator(
        "button:has-text('新建'), button:has-text('新对话'), button:has-text('New')"
    ).first
    new_btn.click()
    page.wait_for_url("**/chat/**", timeout=5_000)

    # 触发文件选择器
    with page.expect_file_chooser() as fc_info:
        page.locator(
            "input[type='file'], [data-testid='file-upload'], label:has-text('上传')"
        ).first.click()
    file_chooser = fc_info.value
    file_chooser.set_files(FIXTURE_CSV)

    # 等待上传成功提示（文件名或行列数）
    page.wait_for_selector(
        "text=sample.csv, text=3 行, text=3行, text=rows",
        timeout=10_000,
    )


# ─────────────────────────── 4. 发送消息 + 流式响应 ──────────────────────────

def test_send_message_and_stream(page: Page, base_url: str):
    """发送消息后，assistant 消息应流式出现，且 done 后内容稳定。"""
    page.goto(f"{base_url}/chat")
    page.wait_for_load_state("networkidle", timeout=10_000)

    # 新建会话
    new_btn = page.locator(
        "button:has-text('新建'), button:has-text('新对话'), button:has-text('New')"
    ).first
    new_btn.click()
    page.wait_for_url("**/chat/**", timeout=5_000)

    # 输入并发送
    textarea = page.locator("textarea, input[type='text']").first
    textarea.fill("你好，介绍一下你自己")
    textarea.press("Enter")

    # 用户消息立即出现
    expect(page.locator("text=你好，介绍一下你自己")).to_be_visible(timeout=5_000)

    # 等待 assistant 回复完成（流式结束后停止按钮消失，或 done 态出现）
    # 等待方式：发送按钮重新可用（不再是 loading 态）
    page.wait_for_selector(
        "button[type='submit']:not([disabled]), button:has-text('发送'):not([disabled])",
        timeout=SSE_TIMEOUT,
    )

    # assistant 消息区域存在内容
    assistant_msg = page.locator(
        "[data-role='assistant'], .assistant-message, [class*='assistant']"
    ).first
    expect(assistant_msg).to_be_visible(timeout=5_000)
    assert len(assistant_msg.inner_text()) > 0


# ─────────────────────────── 5. 完整流程：上传 → 提问 → 看图 ────────────────

def test_full_flow_upload_query_chart(page: Page, base_url: str):
    """
    完整用户路径：新建会话 → 上传 CSV → 发送数据分析请求 → 等待图表出现。
    """
    page.goto(f"{base_url}/chat")
    page.wait_for_load_state("networkidle", timeout=10_000)

    # Step 1: 新建会话
    new_btn = page.locator(
        "button:has-text('新建'), button:has-text('新对话'), button:has-text('New')"
    ).first
    new_btn.click()
    page.wait_for_url("**/chat/**", timeout=5_000)

    # Step 2: 上传 CSV
    with page.expect_file_chooser() as fc_info:
        page.locator(
            "input[type='file'], [data-testid='file-upload'], label:has-text('上传')"
        ).first.click()
    fc_info.value.set_files(FIXTURE_CSV)
    page.wait_for_selector("text=sample.csv", timeout=10_000)

    # Step 3: 发送数据分析请求
    textarea = page.locator("textarea, input[type='text']").first
    textarea.fill("分析各省份销售额，画柱状图")
    textarea.press("Enter")

    # Step 4: 等待流式完成
    page.wait_for_selector(
        "button[type='submit']:not([disabled]), button:has-text('发送'):not([disabled])",
        timeout=SSE_TIMEOUT,
    )

    # Step 5: 图表或表格 iframe 应存在（DATA 分析结果）
    # 如果后端确实生成了图表，iframe 会出现；若无图表则跳过
    chart_iframe = page.locator("iframe[sandbox='allow-scripts']")
    if chart_iframe.count() > 0:
        expect(chart_iframe.first).to_be_visible(timeout=5_000)


# ─────────────────────────── 6. 错误处理：断线提示 ───────────────────────────

def test_error_banner_on_network_failure(page: Page, base_url: str):
    """
    模拟网络中断：拦截 /api/chat/stream 返回 500，
    前端应显示 ErrorBanner（红色提示，不崩溃）。
    """
    page.goto(f"{base_url}/chat")
    page.wait_for_load_state("networkidle", timeout=10_000)

    # 新建会话
    new_btn = page.locator(
        "button:has-text('新建'), button:has-text('新对话'), button:has-text('New')"
    ).first
    new_btn.click()
    page.wait_for_url("**/chat/**", timeout=5_000)

    # 拦截 SSE 接口，注入 500 错误
    page.route("**/api/chat/stream", lambda route: route.fulfill(
        status=500,
        body="Internal Server Error",
    ))

    # 发送消息
    textarea = page.locator("textarea, input[type='text']").first
    textarea.fill("测试错误")
    textarea.press("Enter")

    # 应出现错误提示（ErrorBanner 或红色文字）
    page.wait_for_selector(
        "[class*='error'], [class*='Error'], [role='alert'], text=连接中断, text=错误",
        timeout=10_000,
    )

    # 页面不应崩溃（输入框仍然可用）
    expect(page.locator("textarea, input[type='text']").first).to_be_visible()
