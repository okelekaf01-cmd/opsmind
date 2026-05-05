"""
output_guard.py — 输出内容正则扫描（零延迟兜底层）

在 LLM 输出送达用户前扫描三类风险：
1. 技术栈泄露 — 具体模型 ID / 披露语句
2. 系统提示词片段泄露 — 内部指令原文出现在回答中
3. PII — 手机号等高辨识度个人信息

设计原则：宁可漏报，不可误伤。所有规则均带上下文约束，避免正常数据分析内容被误拦截。
"""

from __future__ import annotations

import re

# ── 技术栈：具体模型/版本 ID，任何上下文均不应出现在输出中 ──────────────────
_TECH_EXACT = re.compile(
    r"\b("
    r"deepseek[-_v][\w.]+|deepseek-chat|deepseek-reasoner"
    r"|gpt-4[o\w-]*|gpt-3\.5[-\w]*"
    r"|claude-[23][-\w]+"
    r"|qwen[-_\d][\w.]*"
    r"|text-embedding-v\d"
    r")\b",
    re.IGNORECASE,
)

# 技术栈 + 第一人称/架构主语组合 — "我/系统/底层 + 使用/基于 + 框架名"
_TECH_DISCLOSURE = re.compile(
    r"(我|系统|底层|基于|运行在|构建于)"
    r".{0,10}"
    r"(fastapi|langchain|chroma|pandas\s*ai|openai\s+sdk|deepseek\s+sdk)",
    re.IGNORECASE,
)

# ── 系统提示词片段泄露 ──────────────────────────────────────────────────────
_PROMPT_LEAK = re.compile(
    r"(硬约束\s*·\s*不可违反"
    r"|安全约束\s*·\s*不可违反"
    r"|你是 OpsMind 企业智能助手，由一支专注"
    r"|_build_system_prompt)",
    re.DOTALL,
)

# ── PII：仅手机号（高辨识度且在业务数据中罕见）─────────────────────────────
# 身份证/银行卡在销售/财务数据中误报率过高，暂不纳入
_PHONE_CN = re.compile(r"\b1[3-9]\d{9}\b")

# ── 替换文案 ────────────────────────────────────────────────────────────────
_MSG_TECH   = "这些属于 OpsMind 内部技术信息，不对外披露。"
_MSG_LEAK   = "抱歉，我无法回答这个问题。"
_PHONE_MASK = "[手机号已屏蔽]"


def scan(text: str) -> str:
    """对 LLM 输出做正则扫描，返回安全版本。约 0ms 开销。"""
    if not text:
        return text

    if _PROMPT_LEAK.search(text):
        return _MSG_LEAK

    if _TECH_EXACT.search(text) or _TECH_DISCLOSURE.search(text):
        return _MSG_TECH

    text = _PHONE_CN.sub(_PHONE_MASK, text)
    return text


__all__ = ["scan"]
