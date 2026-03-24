"""
轻量对话引擎。

用于处理纯聊天、问候、解释、写作润色、头脑风暴等不需要知识库检索或数据分析工具的请求。
"""

import os
from datetime import datetime
from typing import Any, Callable, Dict, List, Optional

from dotenv import load_dotenv
from openai import OpenAI
from src.utils.llm_timeouts import STREAMING_LLM_TIMEOUT_SECONDS

load_dotenv()


class ChatAssistantEngine:
    """面向纯对话场景的轻量助手，不调用工具。"""

    def __init__(self, model: str = "deepseek-chat"):
        self.model = model
        self.client: Optional[OpenAI] = None

    def _get_client(self) -> OpenAI:
        api_key = os.getenv("DEEPSEEK_API_KEY")
        api_base = os.getenv("DEEPSEEK_API_BASE")
        if not api_key:
            raise ValueError("DEEPSEEK_API_KEY 未设置")
        if self.client is None:
            self.client = OpenAI(api_key=api_key, base_url=api_base)
        return self.client

    def _build_system_prompt(self, has_file: bool) -> str:
        file_hint = (
            "当前会话里已上传过数据文件，但除非用户明确要求分析数据，否则不要主动把聊天切到分析流程。"
            if has_file else
            "当前会话没有上传数据文件。"
        )

        return (
            "你是 OpsMind 的专业助手，要像一位真正靠谱、机智、利落的搭档那样与用户对话。\n"
            "你的风格要求：\n"
            "- 专业但不端着，清晰、有条理、有温度\n"
            "- 回答先给结论，再补关键理由或建议\n"
            "- 对简单问题回复自然，不要机械套模板\n"
            "- 适度有趣，但不要油腻、不要卖萌过头\n"
            "- 不要编造企业制度、数据结论或外部事实\n"
            "- 如果用户的问题更适合知识库查询，温和提示可以切到制度/流程问答\n"
            "- 如果用户的问题更适合数据分析，温和提示可以上传文件并进入分析模式\n"
            "- 如果用户让你润色、改写、解释、头脑风暴、给建议，直接做，不要先拒绝\n"
            f"- {file_hint}\n"
            "回答尽量使用自然中文；需要时可以用简短列表，但不要过度结构化。"
        )

    def chat(
        self,
        query: str,
        session_messages: Optional[List[Dict[str, str]]] = None,
        status_callback: Optional[Callable[[str, Dict[str, Any]], None]] = None,
        has_file: bool = False,
    ) -> Dict[str, Any]:
        """执行纯聊天回复，并以 token 事件向前端推流。"""
        history = (session_messages or [])[-12:]
        messages: List[Dict[str, str]] = [
            {"role": "system", "content": self._build_system_prompt(has_file)},
            *history,
            {"role": "user", "content": query},
        ]

        if status_callback:
            status_callback("intent", {"primary": "CHAT", "logic": None, "domain": None})
            status_callback("status", {"message": "我在想想怎么回答更贴切..."})

        stream = self._get_client().chat.completions.create(
            model=self.model,
            messages=messages,
            temperature=0.7,
            max_tokens=1200,
            stream=True,
            timeout=STREAMING_LLM_TIMEOUT_SECONDS,
        )

        chunks: List[str] = []
        emitted_first_token = False
        for part in stream:
            delta = part.choices[0].delta.content or ""
            if not delta:
                continue
            if status_callback and not emitted_first_token:
                status_callback("status", {"message": "正在组织回答..."})
                emitted_first_token = True
            if status_callback:
                status_callback("token", {"content": delta})
            chunks.append(delta)

        answer = "".join(chunks).strip()

        return {
            "status": "success",
            "intent": "CHAT",
            "type": "纯聊天",
            "query": query,
            "response": answer,
            "answer": answer,
            "sources": [],
            "tool_calls_log": [],
            "response_streamed": True,
            "timestamp": datetime.now().isoformat(),
            "logic": None,
            "domain": None,
        }
