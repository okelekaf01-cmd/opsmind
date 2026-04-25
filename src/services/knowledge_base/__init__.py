"""OpsMind 多表 AI 知识库（阶段零）—— 四层接口骨架。

PRD 阶段零：知识库至少包含四层
  1. 语义层       SemanticStore    —— 表/字段业务含义、粒度、主键、典型分布
  2. 关系图谱     RelationGraph    —— 表间 JOIN 键、关联类型、推荐 JOIN 顺序
  3. 数据质量档案 QualityProfile   —— NULL 比例、枚举脏数据、时间异常、口径冲突
  4. 查询经验库   ExperienceStore  —— 已验证 JOIN 路径、踩坑记录、规避方案

当前版本（周期 1）：
  - 仅敲定 API 边界，方法体抛 NotImplementedError
  - 周期 2 再落地具体实现（LLM 语义推断 / profiling 深化 / Chroma 语义索引融合）

重要约束：
  - 所有层 **不得** 读取 DATA_DICTIONARY 类文件。字典只能被 tests/ 的评测脚本使用。
  - 语义层推断的唯一输入源：导入后的 DuckDB + Ingestor 产出的 import_report.json。
"""
from .semantic_store import ColumnSemantic, SemanticStore, TableSemantic
from .relation_graph import JoinEdge, JoinPath, RelationGraph
from .quality_profile import QualityIssue, QualityProfile
from .experience_store import ExperienceCase, ExperienceStore

__all__ = [
    "SemanticStore",
    "TableSemantic",
    "ColumnSemantic",
    "RelationGraph",
    "JoinEdge",
    "JoinPath",
    "QualityProfile",
    "QualityIssue",
    "ExperienceStore",
    "ExperienceCase",
]
