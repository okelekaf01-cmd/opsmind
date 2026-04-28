"""AgentPhase 枚举 —— 周期 4 落地。

PRD 反过度抽象红线（"新对象 ↔ 现有载体映射表"）：
  - **不重写 _record_trace 签名**
  - **不新建独立 trace 体系**
  - 只定义稳定的 phase 字符串值，在阶段化协调点按统一字典调用

向后兼容性：
  - 继承 `str`（StrEnum），所有现有 `phase="agent_loop"` 调用与 enum 值字符串相等
  - `json.dumps({"phase": phase})` 直接输出字符串，无需 .value
  - 现有散乱 phase 字符串保留为 enum member，不强制替换调用点

PRD 第 213 行约定的"周期 4 阶段枚举":
  kb_retrieve / relation_discover / sql_generate / sql_execute /
  repair / validate / output

为兼容现有 agent.py 已使用的 phase 值，同时收纳为枚举（标 "legacy" 子段）。
"""
from __future__ import annotations

import sys
from enum import Enum

# StrEnum 在 Python 3.11+ 才有；3.10 用等价的 (str, Enum) backport。
# 行为一致：member == "value" 成立、str(member) → value、json.dumps 直接输出 value。
if sys.version_info >= (3, 11):
    from enum import StrEnum  # type: ignore[attr-defined]
else:
    class StrEnum(str, Enum):  # type: ignore[no-redef]
        """3.10 兼容的 StrEnum backport。"""

        def __str__(self) -> str:  # noqa: D401
            return str.__str__(self)


class AgentPhase(StrEnum):
    """Agent 流水线阶段稳定枚举。

    分类：
      - 周期 4 新增（对应 PRD 阶段化协调）：KB_RETRIEVE / RELATION_DISCOVER /
        SQL_GENERATE / SQL_EXECUTE / REPAIR / VALIDATE / OUTPUT
      - 现有 ReAct 调用点（向后兼容，保留作为已注册值）：
        AGENT_LOOP / TOOL_DISPATCH / TOOL_RESULT / GUARDRAIL / FINALIZE /
        DIRECT_ANALYSIS / SANDBOX_EXEC / PLAN_ANALYSIS / EXECUTE_ANALYSIS
    """

    # ── 周期 4 新增（阶段化流水线 + 周期 3 自修复 wire） ─────────────────────
    KB_RETRIEVE = "kb_retrieve"
    RELATION_DISCOVER = "relation_discover"
    SQL_GENERATE = "sql_generate"
    SQL_EXECUTE = "sql_execute"
    REPAIR = "repair"
    VALIDATE = "validate"
    OUTPUT = "output"

    # ── 既有调用点（向后兼容，agent.py 已大量使用） ──────────────────────────
    AGENT_LOOP = "agent_loop"
    TOOL_DISPATCH = "tool_dispatch"
    TOOL_RESULT = "tool_result"
    GUARDRAIL = "guardrail"
    FINALIZE = "finalize"
    DIRECT_ANALYSIS = "direct_analysis"
    SANDBOX_EXEC = "sandbox_exec"
    PLAN_ANALYSIS = "plan_analysis"
    EXECUTE_ANALYSIS = "execute_analysis"


__all__ = ["AgentPhase"]
