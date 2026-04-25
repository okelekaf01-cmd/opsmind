"""六阶段函数签名（PRD 第 223 行）—— 周期 1 末骨架。

执行顺序：
    stage_kb_retrieve
        → stage_relation_discover
        → stage_sql_generate
        → stage_sql_execute
        → stage_result_validate
        → stage_analysis_output

工程契约（所有填实现的人必须遵守）：
  1. **同一 ctx 实例进出**：函数返回 `ctx` 自身（不是 `ctx.model_copy()` 也不是新对象）。
     原因：阶段间共享状态、阶段失败时上游已写入的字段对调试可见、避免内存倍增。
  2. **追加而非覆盖**：写 list 字段一律 `.append()` 或 `.extend()`，写 dict 字段
     做合并而非替换。`join_path` 是唯一可整体覆盖的字段（每次重选）。
  3. **失败处理**：阶段内捕获到不可恢复错误时往 `ctx.errors.append({"stage": ...,
     "kind": ..., "message": ...})`，**不要 raise** 出阶段；调度器据此决定是否
     进入自修复循环或提前终止。
  4. **预算**：在 `ctx.stage_budgets[<stage_name>]` 上自增；调度器据此触发软 / 硬
     上限，对接现有 ReAct 三层防死循环（PRD 188 行）。
  5. **数据集无关**：阶段实现不得硬编码具体表名 / 字段名 / 业务域（PRD 第 41 行
     和第 342 行的反过拟合约束）。所有数据集知识从 KB 与 DataSpace 动态获取。
"""
from __future__ import annotations

from .context import AgentContext


def stage_kb_retrieve(ctx: AgentContext) -> AgentContext:
    """阶段 1 — KB 检索。

    职责（周期 2 实现）：
      - 调用 SemanticStore.search_tables(ctx.query) 召回相关表
      - 调用 ExperienceStore.search(ctx.query) 召回历史经验案例
      - 写入 ctx.kb_refs

    依赖（周期 2 落地）：
      - src.services.knowledge_base.SemanticStore
      - src.services.knowledge_base.ExperienceStore
    """
    pass  # noqa: PIE790  -- 周期 2 填实现


def stage_relation_discover(ctx: AgentContext) -> AgentContext:
    """阶段 2 — 关联发现。

    职责（周期 2 / 周期 3 实现）：
      - 基于 ctx.kb_refs 中相关表，调用 RelationGraph.find_join_paths()
      - 选最优 / 最安全 JOIN 路径，写入 ctx.join_path
      - 关联不确定时往 ctx.errors 写澄清需求，让调度器触发 Q&A

    依赖（周期 2 落地）：
      - src.services.knowledge_base.RelationGraph
    """
    pass  # noqa: PIE790  -- 周期 2/3 填实现


def stage_sql_generate(ctx: AgentContext) -> AgentContext:
    """阶段 3 — SQL 生成。

    职责（周期 3 实现）：
      - 基于 ctx.query + ctx.kb_refs + ctx.join_path，组装 prompt 让 LLM 生成 SQL
      - 显式注入 KB 证据（哪张表、哪条 JOIN 路径、哪个字段含义）
      - 显式提示粒度匹配 / NULL 语义 / 去重 / 时间窗口对齐等通用陷阱
      - 写入 ctx.sql_drafts.append(generated_sql)

    依赖：DeepSeek LLM（已通过 OpenAI 兼容 API 接入）
    """
    pass  # noqa: PIE790  -- 周期 3 填实现


def stage_sql_execute(ctx: AgentContext) -> AgentContext:
    """阶段 4 — SQL 执行。

    职责（周期 3 实现）：
      - 取 ctx.sql_drafts[-1]，过 SQLValidator 校验
      - 通过 DBConnector 执行
      - 写入 ctx.execution_results.append({"rows": ..., "cols": ..., "error": ...})
      - 失败时不 raise，写 ctx.errors，由调度器路由到自修复

    依赖（已就绪）：
      - src.services.db_engine.DBConnector / SQLValidator
    """
    pass  # noqa: PIE790  -- 周期 3 填实现


def stage_result_validate(ctx: AgentContext) -> AgentContext:
    """阶段 5 — 结果合理性校验。

    职责（周期 4 实现）：
      - 检查 ctx.execution_results[-1] 的合理性：行数、聚合值范围、与 KB 口径一致性
      - 异常时往 ctx.errors 写明分类（"row_count_anomaly" / "caliber_conflict" / ...）
      - 触发自修复循环：调度器读到错误后回到 stage_sql_generate 带上修复提示
      - 通过校验时落 ctx.execution_results[-1]["validated"] = True

    依赖（周期 4 落地）：
      - 新建结果合理性校验器模块
      - 已有的 QualityProfile 提供口径参考
    """
    pass  # noqa: PIE790  -- 周期 4 填实现


def stage_analysis_output(ctx: AgentContext) -> AgentContext:
    """阶段 6 — 分析产出。

    职责（复用现有能力 + 周期 4 lineage 接入）：
      - 把 ctx.execution_results[-1] 转成 DataFrame 喂给 data_engine.analyze()
      - 复用 39 种 Plotly 图表 + 表格生成管线产出 Artifact
      - 写入 ctx.artifacts
      - 周期 4：每个 Artifact 写 Lineage 记录（来源 SQL / 表 / 字段 / 修复轨迹）

    依赖（已就绪）：
      - src.services.data_engine.DataAnalysisEngine
      - src.services.interactive_charts.InteractiveChartGenerator
      - src.services.chart_recommender.ChartRecommender
    """
    pass  # noqa: PIE790  -- 阶段 6 输出层已就绪，只差与 ctx 适配
