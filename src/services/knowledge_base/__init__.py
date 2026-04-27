"""OpsMind 多表 AI 知识库（阶段零）—— 四层。

PRD 阶段零：知识库至少包含四层
  1. 语义层       SemanticStore    —— 表/字段业务含义、粒度、主键、典型分布
  2. 关系图谱     RelationGraph    —— 表间 JOIN 键、关联类型、推荐 JOIN 顺序
  3. 数据质量档案 QualityProfile   —— NULL 比例、PK 唯一性、类型不匹配、时间字段异常
  4. 查询经验库   ExperienceStore  —— 已验证 JOIN 路径、踩坑记录、规避方案（周期 3/4 实现）

周期 2 落地：1/2/3 三层方法体已填充，统一通过 `build_kb_for_dataspace()`
入口构建。ExperienceStore 仍是骨架，本期仅准备 seed yaml 供周期 3 接入消费。

重要约束：
  - 所有层 **不得** 读取 DATA_DICTIONARY 类文件。字典只能被 tests/ 的评测脚本使用。
  - 推断输入仅限 IngestReport（来自 DatasetIngestor）+ LLM 语义推断。
"""
from .semantic_store import ColumnSemantic, SemanticStore, TableSemantic
from .relation_graph import JoinEdge, JoinPath, RelationGraph
from .quality_profile import QualityIssue, QualityProfile
from .experience_store import ExperienceCase, ExperienceStore
from .builder import build_kb_for_dataspace, load_ingest_report
from .seed_loader import load_seed_experiences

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
    "build_kb_for_dataspace",
    "load_ingest_report",
    "load_seed_experiences",
]
