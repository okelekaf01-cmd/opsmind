"""Shared timeout budgets and LLM response utilities."""

LLM_TIMEOUT_SECONDS = 60
STREAMING_LLM_TIMEOUT_SECONDS = 90
AGENT_TOTAL_TIMEOUT_SECONDS = 240
API_REQUEST_TIMEOUT_SECONDS = 300
MIN_AGENT_FINALIZATION_TIMEOUT_SECONDS = 5


def extract_json_text(raw: str) -> str:
    """
    从 LLM 响应中提取干净的 JSON 文本，处理 Markdown ```json ... ``` 代码块。
    V4 thinking 模型的 reasoning_content 已独立于 content，不再需要剥离 <think> 标签。
    """
    text = raw.strip()

    # 提取 markdown 代码块内容
    if "```" in text:
        parts = text.split("```")
        # 取第一个代码块内容（索引 1）
        candidate = parts[1] if len(parts) > 1 else text
        if candidate.startswith("json"):
            candidate = candidate[4:]
        text = candidate.strip()

    return text
