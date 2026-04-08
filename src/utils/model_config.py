"""
模型角色注册表 — 集中管理 LLM 模型选择和超时时间。

所有 LLM 调用通过 ModelRole 区分任务类型：
  PLAN        Agent 循环规划/决策    → deepseek-reasoner（强推理）
  STRUCT_JSON 结构化 JSON 输出       → deepseek-chat（快速，无需推理）
  INSIGHT     深度分析洞察文本       → deepseek-reasoner（强推理）
  SYNTHESIS   最终答案合成           → deepseek-chat（快速流畅）
  ROUTE       轻量分类/路由          → deepseek-chat（极速）

通过 .env 可逐角色覆盖模型，无需改代码：
  AGENT_PLAN_MODEL=deepseek-reasoner
  STRUCT_JSON_MODEL=deepseek-chat
  INSIGHT_MODEL=deepseek-reasoner
  SYNTHESIS_MODEL=deepseek-chat
  ROUTE_MODEL=deepseek-chat
"""

import os
from enum import Enum


class ModelRole(str, Enum):
    PLAN        = "plan"        # Agent 循环：规划 / 决策 / 工具选择（深度模式，thinking 模型）
    FAST_PLAN   = "fast_plan"   # Agent 循环：快速模式编排（chat 模型，无 run_code）
    STRUCT_JSON = "struct_json" # 结构化 JSON 输出（图表类型/列映射/配置）
    INSIGHT     = "insight"     # 深度分析：洞察文本 / 数据解读
    SYNTHESIS   = "synthesis"   # 最终答案合成 / 摘要
    ROUTE       = "route"       # 轻量意图分类


# ── 默认模型 ──────────────────────────────────────────────────────────────────
_DEFAULTS: dict[ModelRole, str] = {
    ModelRole.PLAN:        "deepseek-reasoner",
    ModelRole.FAST_PLAN:   "deepseek-chat",
    ModelRole.STRUCT_JSON: "deepseek-chat",
    ModelRole.INSIGHT:     "deepseek-reasoner",
    ModelRole.SYNTHESIS:   "deepseek-chat",
    ModelRole.ROUTE:       "deepseek-chat",
}

# ── 对应环境变量 ──────────────────────────────────────────────────────────────
_ENV_KEYS: dict[ModelRole, str] = {
    ModelRole.PLAN:        "AGENT_PLAN_MODEL",
    ModelRole.FAST_PLAN:   "FAST_PLAN_MODEL",
    ModelRole.STRUCT_JSON: "STRUCT_JSON_MODEL",
    ModelRole.INSIGHT:     "INSIGHT_MODEL",
    ModelRole.SYNTHESIS:   "SYNTHESIS_MODEL",
    ModelRole.ROUTE:       "ROUTE_MODEL",
}

# ── 超时时间（秒）：按模型特性分级 ──────────────────────────────────────────
# - deepseek-chat  调用快（3-8s），超时短即可
# - deepseek-reasoner 产生 <think> 块，需要更长超时
_TIMEOUTS: dict[ModelRole, int] = {
    ModelRole.PLAN:        90,   # 推理模型规划
    ModelRole.FAST_PLAN:   30,   # chat 模型快速编排
    ModelRole.STRUCT_JSON: 30,   # chat 模型快速 JSON
    ModelRole.INSIGHT:     120,  # 推理模型深度分析（最耗时）
    ModelRole.SYNTHESIS:   45,   # chat 模型合成答案
    ModelRole.ROUTE:       15,   # chat 模型极速分类
}


def get_model(role: ModelRole) -> str:
    """返回给定角色对应的模型 ID，优先读取 .env 环境变量。"""
    return os.getenv(_ENV_KEYS[role], _DEFAULTS[role])


def get_timeout(role: ModelRole) -> int:
    """返回给定角色的建议超时时间（秒）。"""
    return _TIMEOUTS[role]
