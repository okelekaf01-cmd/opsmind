"""
事实卡 Schema（PRD 4.29 阶段 B · Sub-B1）

把"自然语言总结"从"自由作家"约束成"填证据卡的填表员"。

设计要点：
- 所有 claim 必须有 evidence
- evidence 类型只允许：result_table / computed / kb_lookup
- narrative_template 只能用 {f1.evidence.columns.col_name} 这种引用占位符填数字，
  禁止 LLM 直接在 template 里写具体数值（这样 GroundingVerifier 才能在渲染前拦截）
- 该模块只定义 schema 与渲染工具；具体校验在 grounding_verifier 中
"""

from __future__ import annotations

import json
import logging
import re
from typing import Any, Dict, List, Literal, Optional, Union

from pydantic import BaseModel, Field, ValidationError, model_validator

logger = logging.getLogger(__name__)


# ── Evidence 子模型 ──────────────────────────────────────────────────────────

class ResultTableEvidence(BaseModel):
    """直接引用 result_df 中某一行某一列的值。"""

    source: Literal["result_table"] = "result_table"
    row_index: int = Field(..., description="result_df 中的行号（0-based）")
    columns: Dict[str, Any] = Field(
        default_factory=dict,
        description="该行被引用的列名→值映射；GroundingVerifier 会逐一与 df.iloc[row_index][col] 对账",
    )


class ComputedRef(BaseModel):
    """computed evidence 的输入引用：指向 result_df 中某行某列。"""

    row_index: int
    col: str


class ComputedEvidence(BaseModel):
    """计算类 claim：把 inputs 中所有引用解析回真实值，再按 formula 重算。"""

    source: Literal["computed"] = "computed"
    formula: str = Field(
        ...,
        description=(
            "受限运算表达式，仅支持 + - * / 与括号 + 比例（如 a/(a+b+c)）。"
            "占位符 {ref0}/{ref1}/... 对应 inputs 中同序号引用"
        ),
    )
    inputs: List[ComputedRef] = Field(default_factory=list)
    expected_value: Optional[float] = Field(
        default=None,
        description="LLM 自己计算出的预期值，供 verifier 对账（容差匹配）",
    )


class KBLookupEvidence(BaseModel):
    """KB 引用类 claim：实体（表/字段/关系）必须在 KB 中存在。"""

    source: Literal["kb_lookup"] = "kb_lookup"
    entity_type: Literal["table", "column", "relation"] = "table"
    entity: str = Field(..., description="引用的具体实体名（表名 / 列名 / 关系名）")


Evidence = Union[ResultTableEvidence, ComputedEvidence, KBLookupEvidence]


# ── 主结构 ──────────────────────────────────────────────────────────────────

class KeyFinding(BaseModel):
    """单条事实主张（claim）。"""

    claim_id: str = Field(..., description="格式 f1/f2/...，narrative_template 用此引用")
    claim_text: str = Field(..., description="该 claim 的自然语言表述（不含具体数字时也允许）")
    evidence: Evidence = Field(..., description="支撑该 claim 的证据")

    @model_validator(mode="after")
    def _validate_claim_id(self) -> "KeyFinding":
        if not re.fullmatch(r"f\d+", self.claim_id):
            raise ValueError(f"claim_id 必须形如 f1/f2/...，收到 {self.claim_id!r}")
        return self


class FactCard(BaseModel):
    """LLM 生成的事实卡，渲染层与 verifier 的输入。"""

    key_findings: List[KeyFinding] = Field(default_factory=list)
    narrative_template: str = Field(
        "",
        description=(
            "最终回答的渲染模板。LLM 必须用 {f1.claim_text}/{f1.evidence.columns.<col>} 引用，"
            "禁止直接写具体数字（数字必须从 evidence 引用进来）"
        ),
    )
    data_quality_notes: List[str] = Field(default_factory=list)

    def to_json(self, **kwargs: Any) -> str:
        return self.model_dump_json(**kwargs)

    @classmethod
    def from_dict(cls, payload: Dict[str, Any]) -> "FactCard":
        return cls.model_validate(payload)


# ── 工具函数 ─────────────────────────────────────────────────────────────────

# narrative_template 占位符：{f1.claim_text}, {f2.evidence.columns.country},
# {f3.evidence.expected_value}, {f4.data_quality_notes[0]} 等
_PLACEHOLDER_RE = re.compile(r"\{(f\d+)\.([A-Za-z_][\w\.\[\]]*)\}")


def _resolve_path(obj: Any, path: str) -> Optional[Any]:
    """在 KeyFinding 对象上按 path 取值，例如 'evidence.columns.country'。

    取不到（中间任意层 None / KeyError）返回 None，由调用方决定降级策略。
    """
    cur: Any = obj
    for part in path.split("."):
        if cur is None:
            return None
        # 支持 columns[country] 形式简单解析（不支持嵌套，避免引入复杂依赖）
        m = re.fullmatch(r"([A-Za-z_]\w*)\[([^\]]+)\]", part)
        if m:
            attr, key = m.group(1), m.group(2).strip("\"'")
            cur = getattr(cur, attr, None) if not isinstance(cur, dict) else cur.get(attr)
            if cur is None:
                return None
            cur = cur.get(key) if isinstance(cur, dict) else None
            continue
        if isinstance(cur, dict):
            cur = cur.get(part)
        else:
            cur = getattr(cur, part, None)
    return cur


def render_narrative(card: FactCard) -> str:
    """按 fact card 渲染最终自然语言总结。

    占位符无法解析时保留原文（明显的 {fX.path} 字面量），便于 verifier 后续报告。
    """
    findings_by_id = {kf.claim_id: kf for kf in card.key_findings}

    def _replace(m: re.Match) -> str:
        ref_id, path = m.group(1), m.group(2)
        kf = findings_by_id.get(ref_id)
        if kf is None:
            return m.group(0)
        val = _resolve_path(kf, path)
        if val is None:
            return m.group(0)
        return str(val)

    return _PLACEHOLDER_RE.sub(_replace, card.narrative_template or "")


def safe_parse(payload: str) -> Optional[FactCard]:
    """容错解析 LLM 输出的 fact card JSON；解析失败返回 None。"""
    if not payload or not isinstance(payload, str):
        return None
    text = payload.strip()
    # 兼容 markdown 包裹
    if text.startswith("```"):
        text = re.sub(r"^```(?:json)?\s*", "", text)
        text = re.sub(r"\s*```\s*$", "", text)
    # 截取首个 {...} 段，防止 LLM 在 JSON 外附说明文字
    match = re.search(r"\{[\s\S]*\}", text)
    if match:
        text = match.group(0)
    try:
        data = json.loads(text)
    except json.JSONDecodeError as exc:
        logger.warning("[FactCard] JSON 解析失败: %s", exc)
        return None
    try:
        return FactCard.from_dict(data)
    except ValidationError as exc:
        logger.warning("[FactCard] schema 校验失败: %s", exc)
        return None


# ── 给 LLM 的 prompt 模板 ────────────────────────────────────────────────────

FACT_CARD_PROMPT_INSTRUCTION = """\
你是一名只能"填证据卡"的数据写作员。你不能在最终段落里直接写出具体数字 / 国家名 / 字段值——
所有事实主张都必须先以结构化 claim 形式登记到 key_findings 数组，再在 narrative_template 中
用 {f1.claim_text} / {f1.evidence.columns.<col>} 这种占位符引用。系统会在渲染前对账，凡是
narrative 里写"野生数字"（即未在任何 evidence 中登记的数字）都会被判为幻觉并标红。

【输出格式 — 严格 JSON，不要 markdown 包裹，不要任何注释】
{
  "key_findings": [
    {
      "claim_id": "f1",
      "claim_text": "<自然语言短句，可不含数字>",
      "evidence": {
        "source": "result_table",
        "row_index": <int>,
        "columns": {"<col_name>": <真实值>}
      }
    },
    {
      "claim_id": "f2",
      "claim_text": "<比例/总和等聚合主张>",
      "evidence": {
        "source": "computed",
        "formula": "({ref0}+{ref1})/{ref2}",
        "inputs": [
          {"row_index": 0, "col": "mrr_total"},
          {"row_index": 1, "col": "mrr_total"},
          {"row_index": 2, "col": "mrr_total"}
        ],
        "expected_value": 0.78
      }
    }
  ],
  "narrative_template": "本期共 {f1.evidence.columns.<count_col>} 个国家。{f1.claim_text}，{f2.claim_text}。",
  "data_quality_notes": ["<数据质量备注，如：聚合结果未做异常值截断>"]
}

【硬约束】
- evidence.source 仅允许 result_table / computed / kb_lookup
- claim_id 必须形如 f1, f2, ...
- narrative_template 中的所有数字必须以 {fX.evidence.columns.<col>} 或 {fX.evidence.expected_value} 引用
- 不要编造表名 / 字段名；引用的列名必须真实出现在【数据预览】的列清单里
- 引用的 row_index 必须真实存在于【数据预览】（即 < 数据预览行数）
- 没有数据支撑的"定性判断"（如"增长强劲"）不要硬塞，宁可省略
"""


def build_fact_card_prompt(
    *,
    query: str,
    df_preview_text: str,
    columns: List[str],
    cleaning_summary: str = "",
    sql: str = "",
    column_mappings_summary: str = "",
) -> str:
    """组装事实卡生成 prompt（Sub-B4 严格切片）。

    刻意只放：当前 query / result_df 预览 / cleaning_report / SQL / 列映射摘要。
    禁止注入：历史消息 / 上一题 chart_config / session-level 状态。
    """
    parts: List[str] = []
    parts.append(FACT_CARD_PROMPT_INSTRUCTION)
    parts.append("\n【用户原始问题】\n" + (query or "").strip())
    parts.append("\n【数据预览（仅当前查询的 result_df）】\n" + (df_preview_text or "").strip())
    parts.append("\n【可用列名】\n" + ", ".join(columns or []))
    if column_mappings_summary:
        parts.append("\n【图表/表格列映射摘要】\n" + column_mappings_summary.strip())
    if cleaning_summary:
        parts.append("\n【数据清洗摘要】\n" + cleaning_summary.strip())
    if sql:
        parts.append("\n【生成本结果的 SQL】\n" + sql.strip())
    parts.append("\n请仅输出符合上述 schema 的 JSON。")
    return "\n".join(parts)


__all__ = [
    "FactCard",
    "KeyFinding",
    "ResultTableEvidence",
    "ComputedEvidence",
    "ComputedRef",
    "KBLookupEvidence",
    "Evidence",
    "render_narrative",
    "safe_parse",
    "build_fact_card_prompt",
    "FACT_CARD_PROMPT_INSTRUCTION",
]
