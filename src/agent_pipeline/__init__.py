"""Agent 阶段化协调流水线（PRD 第 205 / 223-224 行）。

定位：
  - 在现有 `agent.py · ReAct 循环` 之上扩展的**新执行模式**，并存而非替换
  - 简单单表 / 文件分析继续走 ReAct；多表数仓分析走本流水线
  - 由 `router.py · classify_query()` 的 needs_kb / needs_data / mix_mode 信号决定走哪种

六个阶段（每阶段一个函数，读写共享 `AgentContext`）：
    KB 检索 → 关联发现 → SQL 生成 → 执行 → 结果校验 → 分析输出

周期 1 末交付：context 模型 + 阶段函数签名（body 为 pass）；阶段实现按周期推进
（周期 2-4 见 PRD 迭代策略）。
"""
from .context import AgentContext
from .stages import (
    stage_analysis_output,
    stage_kb_retrieve,
    stage_relation_discover,
    stage_result_validate,
    stage_sql_execute,
    stage_sql_generate,
)

__all__ = [
    "AgentContext",
    "stage_kb_retrieve",
    "stage_relation_discover",
    "stage_sql_generate",
    "stage_sql_execute",
    "stage_result_validate",
    "stage_analysis_output",
]
