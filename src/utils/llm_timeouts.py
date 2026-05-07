"""Shared timeout budgets and LLM response utilities."""

# 兼容常量（FAST 档基线，老代码继续用这些）
LLM_TIMEOUT_SECONDS = 60
STREAMING_LLM_TIMEOUT_SECONDS = 90
AGENT_TOTAL_TIMEOUT_SECONDS = 240
API_REQUEST_TIMEOUT_SECONDS = 750  # 提升以容纳 PRO 12 分钟思考链 + 缓冲
MIN_AGENT_FINALIZATION_TIMEOUT_SECONDS = 5

# ── 按 preset 分级的时限/迭代上限 ─────────────────────────────────────────────
# 设计：FAST 简单任务≤90s，DEEP 中等思考≤6 分钟，PRO 旗舰深度推理≤12 分钟。
# 实际仍受重复指纹拦截 + 单轮 LLM 超时双重护栏，不会无限循环。

_LLM_TIMEOUT_BY_PRESET: dict[str, int] = {
    "fast": 30,    # v4-flash 无推理，30s 足够
    "deep": 90,    # v4-flash thinking high
    "pro":  150,   # v4-pro thinking max
}

_AGENT_TIMEOUT_BY_PRESET: dict[str, int] = {
    "fast": 180,   # 3 分钟 — 多步分析 + SYNTHESIS 足够
    "deep": 360,   # 6 分钟深度思考
    "pro":  720,   # 12 分钟旗舰任务
}

_ITERATIONS_BY_PRESET: dict[str, int] = {
    "fast": 10,    # 原 6→10：简单任务用不完，复杂任务多 4 轮空间
    "deep": 20,    # 翻倍：深度思考本来就该多探索
    "pro":  40,    # 旗舰任务彻底放开，30+ 轮 SQL 复杂推理空间
}


def get_llm_timeout(preset: str | None) -> int:
    """单次 LLM 调用超时（秒），按 preset 取值，未知值回退 fast。"""
    return _LLM_TIMEOUT_BY_PRESET.get((preset or "fast").lower(), _LLM_TIMEOUT_BY_PRESET["fast"])


def get_agent_timeout(preset: str | None) -> int:
    """Agent ReAct 循环总时限（秒），按 preset 取值。"""
    return _AGENT_TIMEOUT_BY_PRESET.get((preset or "fast").lower(), _AGENT_TIMEOUT_BY_PRESET["fast"])


def get_max_iterations(preset: str | None) -> int:
    """ReAct 最大迭代次数，按 preset 取值。"""
    return _ITERATIONS_BY_PRESET.get((preset or "fast").lower(), _ITERATIONS_BY_PRESET["fast"])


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
