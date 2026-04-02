"""Shared timeout budgets and LLM response utilities."""

import re

LLM_TIMEOUT_SECONDS = 60
STREAMING_LLM_TIMEOUT_SECONDS = 90
AGENT_TOTAL_TIMEOUT_SECONDS = 240
API_REQUEST_TIMEOUT_SECONDS = 300
MIN_AGENT_FINALIZATION_TIMEOUT_SECONDS = 5

# 匹配 DeepSeek-R1 / 其他推理模型的 <think>...</think> 思考块
_THINK_BLOCK_RE = re.compile(r"<think>.*?</think>", re.DOTALL | re.IGNORECASE)


def extract_json_text(raw: str) -> str:
    """
    从 LLM 响应中提取干净的 JSON 文本，兼容：
    1. DeepSeek-R1 等推理模型的 <think>...</think> 思考块
    2. Markdown ```json ... ``` 代码块
    3. 普通纯文本 JSON

    使用方式：
        clean = extract_json_text(response.choices[0].message.content)
        result = json.loads(clean)
    """
    text = _THINK_BLOCK_RE.sub("", raw).strip()

    # 提取 markdown 代码块内容
    if "```" in text:
        parts = text.split("```")
        # 取第一个代码块内容（索引 1）
        candidate = parts[1] if len(parts) > 1 else text
        if candidate.startswith("json"):
            candidate = candidate[4:]
        text = candidate.strip()

    return text
