"""
模型角色注册表 + 预设系统 — 集中管理 LLM 模型选择和超时时间。

所有 LLM 调用通过 ModelRole 区分任务类型，通过 ModelPreset 切换模型档位：
  FAST  快速模式 — V4 Flash 无推理（默认）
  DEEP  深度思考 — V4 Flash 推理模式（PLAN + INSIGHT）
  PRO   旗舰模式 — V4 Pro 推理模式（PLAN + INSIGHT）

通过 .env 可逐角色覆盖模型（仅覆盖 model 字段，thinking 不变）：
  AGENT_PLAN_MODEL=deepseek-v4-flash
  INSIGHT_MODEL=deepseek-v4-pro
"""

import os
import logging
from dataclasses import dataclass
from enum import Enum
from typing import Optional

logger = logging.getLogger(__name__)


class ModelRole(str, Enum):
    PLAN        = "plan"        # Agent 循环：规划 / 决策 / 工具选择
    FAST_PLAN   = "fast_plan"   # Agent 循环：快速模式编排（无 run_code）
    STRUCT_JSON = "struct_json" # 结构化 JSON 输出（图表类型/列映射/配置）
    INSIGHT     = "insight"     # 深度分析：洞察文本 / 数据解读
    SYNTHESIS   = "synthesis"   # 最终答案合成 / 摘要
    ROUTE       = "route"       # 轻量意图分类


class ModelPreset(str, Enum):
    """用户可选模型档位（前端下拉菜单）"""
    FAST = "fast"   # V4 Flash 无推理 — 快速低成本
    DEEP = "deep"   # V4 Flash 推理模式 — 深度思考
    PRO  = "pro"    # V4 Pro 推理模式 — 旗舰最强


@dataclass(frozen=True)
class RoleConfig:
    """单个角色在某 preset 下的完整配置。"""
    model: str                              # 模型 ID
    thinking_mode: bool = False             # 是否启用 thinking
    reasoning_effort: Optional[str] = None  # "high" | "max"，仅 thinking_mode=True 时有效
    timeout: int = 30


# ── 三套预设：per-role 完整配置 ────────────────────────────────────────────────

_PRESETS: dict[ModelPreset, dict[ModelRole, RoleConfig]] = {
    ModelPreset.FAST: {
        ModelRole.PLAN:        RoleConfig("deepseek-v4-flash", timeout=30),
        ModelRole.FAST_PLAN:   RoleConfig("deepseek-v4-flash", timeout=30),
        ModelRole.STRUCT_JSON: RoleConfig("deepseek-v4-flash", timeout=30),
        ModelRole.INSIGHT:     RoleConfig("deepseek-v4-flash", timeout=120),
        ModelRole.SYNTHESIS:   RoleConfig("deepseek-v4-flash", timeout=45),
        ModelRole.ROUTE:       RoleConfig("deepseek-v4-flash", timeout=15),
    },
    ModelPreset.DEEP: {
        ModelRole.PLAN:        RoleConfig("deepseek-v4-flash", thinking_mode=True, reasoning_effort="high", timeout=90),
        ModelRole.FAST_PLAN:   RoleConfig("deepseek-v4-flash", timeout=30),
        ModelRole.STRUCT_JSON: RoleConfig("deepseek-v4-flash", timeout=30),
        ModelRole.INSIGHT:     RoleConfig("deepseek-v4-flash", thinking_mode=True, reasoning_effort="high", timeout=120),
        ModelRole.SYNTHESIS:   RoleConfig("deepseek-v4-flash", timeout=45),
        ModelRole.ROUTE:       RoleConfig("deepseek-v4-flash", timeout=15),
    },
    ModelPreset.PRO: {
        ModelRole.PLAN:        RoleConfig("deepseek-v4-pro", thinking_mode=True, reasoning_effort="high", timeout=90),
        ModelRole.FAST_PLAN:   RoleConfig("deepseek-v4-flash", timeout=30),
        ModelRole.STRUCT_JSON: RoleConfig("deepseek-v4-flash", timeout=30),
        ModelRole.INSIGHT:     RoleConfig("deepseek-v4-pro", thinking_mode=True, reasoning_effort="high", timeout=120),
        ModelRole.SYNTHESIS:   RoleConfig("deepseek-v4-flash", timeout=45),
        ModelRole.ROUTE:       RoleConfig("deepseek-v4-flash", timeout=15),
    },
}


# ── 环境变量 → 角色映射（仅覆盖 model 字段，保持 thinking 不变） ─────────────

_ENV_KEYS: dict[ModelRole, str] = {
    ModelRole.PLAN:        "AGENT_PLAN_MODEL",
    ModelRole.FAST_PLAN:   "FAST_PLAN_MODEL",
    ModelRole.STRUCT_JSON: "STRUCT_JSON_MODEL",
    ModelRole.INSIGHT:     "INSIGHT_MODEL",
    ModelRole.SYNTHESIS:   "SYNTHESIS_MODEL",
    ModelRole.ROUTE:       "ROUTE_MODEL",
}

_DEFAULT_PRESET = ModelPreset.FAST


# ── 公共 API ────────────────────────────────────────────────────────────────────

def get_preset(name: Optional[str]) -> ModelPreset:
    """将字符串解析为 ModelPreset，无效值回退 FAST。"""
    if not name:
        return _DEFAULT_PRESET
    try:
        return ModelPreset(name.strip().lower())
    except ValueError:
        logger.warning("未知 preset '%s'，回退 '%s'", name, _DEFAULT_PRESET.value)
        return _DEFAULT_PRESET


def get_role_config(role: ModelRole, preset: ModelPreset = _DEFAULT_PRESET) -> RoleConfig:
    """获取指定角色在指定 preset 下的完整配置。

    环境变量（如 AGENT_PLAN_MODEL）可覆盖 model 字段，
    但 thinking_mode / reasoning_effort 仍由 preset 决定。
    """
    cfg = _PRESETS.get(preset, _PRESETS[_DEFAULT_PRESET]).get(
        role, _PRESETS[_DEFAULT_PRESET][role]
    )
    env_key = _ENV_KEYS.get(role)
    if env_key:
        env_model = os.getenv(env_key)
        if env_model:
            return RoleConfig(
                model=env_model,
                thinking_mode=cfg.thinking_mode,
                reasoning_effort=cfg.reasoning_effort,
                timeout=cfg.timeout,
            )
    return cfg


def get_extra_body(role: ModelRole, preset: ModelPreset = _DEFAULT_PRESET) -> Optional[dict]:
    """构建 extra_body dict 用于 OpenAI SDK 的 thinking 参数。

    仅在 role 启用了 thinking_mode 时返回有效 dict，否则返回 None。
    """
    cfg = get_role_config(role, preset)
    if not cfg.thinking_mode:
        return None
    body: dict = {"thinking": {"type": "enabled"}}
    if cfg.reasoning_effort:
        body["thinking"]["reasoning_effort"] = cfg.reasoning_effort
    return body


# ── 向后兼容封装（带弃用提醒，后续可移除） ──────────────────────────────────────

def get_model(role: ModelRole) -> str:
    """返回给定角色在 FAST preset 下的模型 ID。

    弃用提醒：新代码应使用 get_role_config(role, preset).model。
    """
    return get_role_config(role, _DEFAULT_PRESET).model


def get_timeout(role: ModelRole) -> int:
    """返回给定角色在 FAST preset 下的超时时间。

    弃用提醒：新代码应使用 get_role_config(role, preset).timeout。
    """
    return get_role_config(role, _DEFAULT_PRESET).timeout
