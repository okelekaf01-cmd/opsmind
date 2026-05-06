"""
GroundingVerifier — 事实卡对账校验器（PRD 4.29 阶段 B · Sub-B2）

级联模式：
  1. 第一段：纯规则校验（毫秒级、零 LLM 成本）—— 处理 99% 的"数字事实"型 claim
  2. 第二段：LLM 兜底（仅当第一段判 unverified 时触发）—— 处理"集中度高/增长强劲"
     这种规则查不出的定性结论；走 cheap 模型，限于 unverified 子集

另外提供一个独立的"野生数字白名单扫描"接口（scan_wild_numbers），
不依赖事实卡，直接对最终 response_text + result_df 做兜底，
专门解决 B1/B3 那种"图表/表格正确，文字凭空捏造"的场景。
"""

from __future__ import annotations

import json
import logging
import math
import os
import re
from dataclasses import dataclass, field
from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple

import pandas as pd

from src.services import fact_card as _fc

logger = logging.getLogger(__name__)


# ── 配置 ─────────────────────────────────────────────────────────────────────

@dataclass
class GroundingConfig:
    """GroundingVerifier 行为配置。"""

    # 浮点容差（绝对差 + 相对差均允许）
    abs_tol: float = 1e-3
    rel_tol: float = 0.02
    # 野生数字阈值：扫描 4 位以上数字（避免误伤年份占比等小数）
    wild_number_min_digits: int = 4
    # 拒绝阈值：unverified 比例超过此值，标 should_regenerate=True
    reject_ratio_threshold: float = 0.30
    # 是否启用 LLM 兜底校验（默认 True；阶段 B 起步留开关，便于离线诊断）
    llm_fallback_enabled: bool = True
    # mark 文案
    unverified_mark: str = " ⚠️[数据不支持此结论]"
    wild_number_mark: str = " ⚠️[此数字未在结果数据中找到]"


_DEFAULT_CONFIG = GroundingConfig()


# ── 结果对象 ─────────────────────────────────────────────────────────────────

@dataclass
class ClaimVerdict:
    """单条 claim 的校验结果。"""

    claim_id: str
    status: str  # "verified" | "verified_by_llm" | "unverified"
    reason: str = ""


@dataclass
class GroundingResult:
    """GroundingVerifier 的整体输出。"""

    fact_card_present: bool
    total_claims: int = 0
    verified: int = 0
    verified_by_llm: int = 0
    unverified: int = 0
    miss_ratio: float = 0.0
    verdicts: List[ClaimVerdict] = field(default_factory=list)
    wild_numbers: List[str] = field(default_factory=list)
    wild_numbers_unverified: List[str] = field(default_factory=list)
    marked_text: str = ""
    should_regenerate: bool = False
    reason: str = ""

    def to_dict(self) -> Dict[str, Any]:
        return {
            "fact_card_present": self.fact_card_present,
            "total_claims": self.total_claims,
            "verified": self.verified,
            "verified_by_llm": self.verified_by_llm,
            "unverified": self.unverified,
            "miss_ratio": round(self.miss_ratio, 4),
            "verdicts": [
                {"claim_id": v.claim_id, "status": v.status, "reason": v.reason}
                for v in self.verdicts
            ],
            "wild_numbers": list(self.wild_numbers),
            "wild_numbers_unverified": list(self.wild_numbers_unverified),
            "should_regenerate": self.should_regenerate,
            "reason": self.reason,
        }


# ── 数值容差与归一化 ─────────────────────────────────────────────────────────

def _to_float(v: Any) -> Optional[float]:
    """尽量把任意值转 float。失败返回 None（用 _values_match 判等于）。

    兼容 numpy 标量（np.int64/np.float64）、pandas NA、Python int/float、字符串数字。
    """
    if v is None:
        return None
    if isinstance(v, bool):  # bool 是 int 的子类，单独排除
        return None
    # numpy/pandas 标量：先尝试 .item() 取出 Python 原生值
    if hasattr(v, "item") and not isinstance(v, str):
        try:
            v = v.item()
        except Exception:  # noqa: BLE001
            pass
    if isinstance(v, (int, float)):
        if isinstance(v, float) and (math.isnan(v) or math.isinf(v)):
            return None
        return float(v)
    if isinstance(v, str):
        s = v.replace(",", "").replace("，", "").strip()
        # 去掉常见百分号/货币符号
        s = re.sub(r"[¥$€£￥%\s]", "", s)
        try:
            return float(s)
        except ValueError:
            return None
    # 兜底：尝试 float()
    try:
        f = float(v)  # type: ignore[arg-type]
        if math.isnan(f) or math.isinf(f):
            return None
        return f
    except (TypeError, ValueError):
        return None


def _values_match(a: Any, b: Any, cfg: GroundingConfig) -> bool:
    """智能判等：数值用容差，字符串用 trim+casefold。"""
    fa = _to_float(a)
    fb = _to_float(b)
    if fa is not None and fb is not None:
        if fa == fb:
            return True
        denom = max(abs(fa), abs(fb), 1e-12)
        return abs(fa - fb) <= cfg.abs_tol or abs(fa - fb) / denom <= cfg.rel_tol
    sa = "" if a is None else str(a).strip().casefold()
    sb = "" if b is None else str(b).strip().casefold()
    return sa == sb and sa != ""


# ── 单类 evidence 校验 ───────────────────────────────────────────────────────

def _verify_result_table(
    ev: _fc.ResultTableEvidence,
    df: pd.DataFrame,
    cfg: GroundingConfig,
) -> Tuple[bool, str]:
    """直接引用类：df.iloc[row_index][col] 与 evidence.columns.value 容差对账。"""
    if df is None or df.empty:
        return False, "result_df 为空"
    if not (0 <= ev.row_index < len(df)):
        return False, f"row_index {ev.row_index} 越界 (df 行数 {len(df)})"
    for col, expected in (ev.columns or {}).items():
        if col not in df.columns:
            return False, f"列 {col!r} 不存在于 result_df"
        actual = df.iloc[ev.row_index][col]
        if not _values_match(actual, expected, cfg):
            return False, f"列 {col!r} 值不一致：df={actual!r} vs claim={expected!r}"
    return True, "ok"


# 受限算术表达式：只允许数字 + + - * / ( ) . , 空白
_FORMULA_SAFE = re.compile(r"^[\d\.\s+\-\*/\(\)]+$")


def _safe_eval_formula(formula: str, ref_values: List[float]) -> Optional[float]:
    """把 {ref0}/{ref1} 替换为真实值后做安全求值。

    - 受限字符集（无函数调用、无属性访问）
    - 编译模式 'eval'，作用域剥空
    """
    expr = formula
    for i, val in enumerate(ref_values):
        expr = expr.replace("{ref%d}" % i, repr(float(val)))
    if not _FORMULA_SAFE.match(expr):
        return None
    try:
        return float(eval(expr, {"__builtins__": {}}, {}))  # noqa: S307
    except Exception:  # noqa: BLE001
        return None


def _verify_computed(
    ev: _fc.ComputedEvidence,
    df: pd.DataFrame,
    cfg: GroundingConfig,
) -> Tuple[bool, str]:
    """计算类：解析所有 inputs 引用为真实值，按 formula 重算并与 expected_value 对账。"""
    if df is None or df.empty:
        return False, "result_df 为空"
    refs: List[float] = []
    for inp in ev.inputs or []:
        if not (0 <= inp.row_index < len(df)):
            return False, f"input row_index {inp.row_index} 越界"
        if inp.col not in df.columns:
            return False, f"input col {inp.col!r} 不存在"
        v = _to_float(df.iloc[inp.row_index][inp.col])
        if v is None:
            return False, f"input col {inp.col!r} 取不到数值（值={df.iloc[inp.row_index][inp.col]!r}）"
        refs.append(v)
    actual = _safe_eval_formula(ev.formula or "", refs)
    if actual is None:
        return False, f"formula 不安全或求值失败: {ev.formula!r}"
    if ev.expected_value is None:
        # 没给预期值就当作"重算成功"放行（弱校验）
        return True, f"formula 重算 ok ({actual:.6g})"
    if not _values_match(actual, ev.expected_value, cfg):
        return False, (
            f"重算={actual:.6g} vs expected={ev.expected_value!r} 容差不通过"
        )
    return True, "ok"


def _verify_kb_lookup(
    ev: _fc.KBLookupEvidence,
    semantic_store: Optional[Any],
) -> Tuple[bool, str]:
    """KB 引用类：实体（表/列/关系）必须在 SemanticStore 中存在。"""
    if semantic_store is None:
        return False, "无 SemanticStore，无法核实 KB 引用"
    name = (ev.entity or "").strip()
    if not name:
        return False, "entity 为空"
    try:
        if ev.entity_type == "table":
            tables = semantic_store.list_tables() or []
            if name in tables:
                return True, "ok"
            return False, f"表 {name!r} 不存在"
        if ev.entity_type == "column":
            tables = semantic_store.list_tables() or []
            for t in tables:
                ts = semantic_store.get_table(t)
                if not ts:
                    continue
                for col in getattr(ts, "columns", []) or []:
                    if getattr(col, "name", None) == name:
                        return True, "ok"
            return False, f"列 {name!r} 不存在"
    except Exception as exc:  # noqa: BLE001
        return False, f"KB 查询异常: {exc}"
    return False, f"未知 entity_type: {ev.entity_type}"


# ── LLM 兜底（第二段） ───────────────────────────────────────────────────────

def _llm_fallback_judge(
    *,
    claim_text: str,
    df: pd.DataFrame,
    rule_reason: str,
    client_factory: Optional[Callable[[], Any]] = None,
) -> Tuple[bool, str]:
    """让 cheap LLM 判断 claim 是否在语义上被 result_df 支持。

    输出：(supported, reason)。LLM 不可用 / 异常时返回 (False, "...")，
    维持原 unverified 判定，不放行幻觉。
    """
    try:
        if client_factory is None:
            from openai import OpenAI as _OpenAI
            api_key = os.getenv("DEEPSEEK_API_KEY")
            api_base = os.getenv("DEEPSEEK_API_BASE")
            if not api_key:
                return False, "no_llm_credentials"
            client = _OpenAI(api_key=api_key, base_url=api_base)
        else:
            client = client_factory()

        # 严格切片：只把 df 摘要 + claim 给 LLM
        preview_rows = min(20, len(df))
        df_preview = df.head(preview_rows).to_csv(index=True)
        prompt = (
            "你是数据事实校验员。给定一段 result_df 摘要与一条自然语言 claim，"
            "判断该 claim 是否在语义上被 result_df 支持。\n\n"
            f"【claim】{claim_text}\n"
            f"【规则校验失败原因】{rule_reason}\n"
            f"【result_df 前 {preview_rows} 行】\n{df_preview}\n\n"
            '只输出 JSON：{"verdict":"supported"|"unsupported","reason":"..."}'
        )
        try:
            from src.utils.model_config import ModelRole, get_model, get_timeout
            model = get_model(ModelRole.ROUTE)
            timeout = get_timeout(ModelRole.ROUTE)
        except Exception:  # noqa: BLE001
            from src.utils.model_config import ModelRole, get_role_config, ModelPreset
            _fallback_cfg = get_role_config(ModelRole.ROUTE, ModelPreset.FAST)
            model = _fallback_cfg.model
            timeout = _fallback_cfg.timeout
        resp = client.chat.completions.create(
            model=model,
            messages=[
                {"role": "system", "content": "你是严格的数据事实校验员。"},
                {"role": "user", "content": prompt},
            ],
            temperature=0,
            max_tokens=400,
            timeout=timeout,
            response_format={"type": "json_object"},
        )
        raw = resp.choices[0].message.content or ""
        m = re.search(r"\{[\s\S]*\}", raw)
        if not m:
            return False, f"LLM 返回未含 JSON: {raw[:120]}"
        data = json.loads(m.group(0))
        verdict = str(data.get("verdict", "")).lower()
        reason = str(data.get("reason", ""))[:300]
        if verdict == "supported":
            return True, reason or "supported_by_llm"
        return False, reason or "unsupported_by_llm"
    except Exception as exc:  # noqa: BLE001
        logger.warning("[GroundingVerifier] LLM 兜底失败: %s", exc)
        return False, f"llm_fallback_error: {exc}"


# ── 野生数字白名单扫描 ──────────────────────────────────────────────────────

_NUMBER_RE = re.compile(r"-?\d{1,3}(?:[,，]\d{3})+(?:\.\d+)?|-?\d+(?:\.\d+)?")


def _collect_known_numbers(dfs: Sequence[pd.DataFrame]) -> List[float]:
    """从一组 DataFrame 中收集所有数值（含整列 + 衍生总和），用于野生数字比对。"""
    out: List[float] = []
    for df in dfs:
        if df is None or not isinstance(df, pd.DataFrame) or df.empty:
            continue
        for col in df.columns:
            try:
                series = pd.to_numeric(df[col], errors="coerce").dropna()
            except Exception:  # noqa: BLE001
                continue
            for v in series.tolist():
                if isinstance(v, float) and (math.isnan(v) or math.isinf(v)):
                    continue
                out.append(float(v))
            # 同时把"列汇总"也加入白名单，避免把"前三名总和"误判为野生
            try:
                if len(series) > 0:
                    out.append(float(series.sum()))
                    out.append(float(series.mean()))
            except Exception:  # noqa: BLE001
                pass
    return out


def scan_wild_numbers(
    text: str,
    dfs: Sequence[pd.DataFrame],
    cfg: Optional[GroundingConfig] = None,
) -> Tuple[List[str], List[str]]:
    """扫描 text 中 4 位以上的"野生数字"，与 dfs 中已知数值容差比对。

    返回 (all_extracted, unverified)。unverified = 在 dfs 中找不到对应值的数字。
    """
    cfg = cfg or _DEFAULT_CONFIG
    if not text:
        return [], []
    extracted: List[str] = []
    unverified: List[str] = []
    known = _collect_known_numbers(dfs)
    for m in _NUMBER_RE.finditer(text):
        raw = m.group(0)
        # 数字位数（去掉千分位、负号、小数点）
        digits = re.sub(r"[^\d]", "", raw)
        if len(digits) < cfg.wild_number_min_digits:
            continue
        extracted.append(raw)
        f = _to_float(raw)
        if f is None:
            unverified.append(raw)
            continue
        ok = False
        for k in known:
            if k == 0 and f == 0:
                ok = True
                break
            denom = max(abs(k), abs(f), 1e-12)
            if abs(k - f) <= cfg.abs_tol or abs(k - f) / denom <= cfg.rel_tol:
                ok = True
                break
        if not ok:
            unverified.append(raw)
    return extracted, unverified


def _mark_text_with_unverified(
    text: str,
    wild_unverified: List[str],
    wild_mark: str,
    unverified_claim_ids: List[str],
    unverified_claim_mark: str,
    findings_by_id: Dict[str, _fc.KeyFinding],
) -> str:
    """对 text 中的野生数字 + 未验证 claim 文本做 mark（仅首次出现处追加）。"""
    out = text or ""
    seen: set = set()
    for num in wild_unverified:
        if num in seen:
            continue
        # 单独的数字精确匹配（避免误伤已 mark 的内容）
        idx = out.find(num)
        if idx < 0:
            continue
        end = idx + len(num)
        out = out[:end] + wild_mark + out[end:]
        seen.add(num)
    # claim_text 模糊命中：截取前若干字 search
    for cid in unverified_claim_ids:
        kf = findings_by_id.get(cid)
        if not kf or not kf.claim_text:
            continue
        head = kf.claim_text.strip()[:30]
        if not head:
            continue
        idx = out.find(head)
        if idx < 0:
            continue
        end = idx + len(head)
        out = out[:end] + unverified_claim_mark + out[end:]
    return out


# ── 主入口 ──────────────────────────────────────────────────────────────────

def verify(
    *,
    fact_card: Optional[_fc.FactCard],
    result_df: Optional[pd.DataFrame],
    rendered_text: str = "",
    extra_dfs: Optional[Sequence[pd.DataFrame]] = None,
    semantic_store: Optional[Any] = None,
    cfg: Optional[GroundingConfig] = None,
    client_factory: Optional[Callable[[], Any]] = None,
) -> GroundingResult:
    """对一张事实卡 + 渲染后的文本做完整对账。

    - fact_card 为 None 时只跑野生数字白名单扫描（B1/B3 兜底场景）
    - extra_dfs 提供额外的 result-side dataframe（如各张表格，扩大白名单覆盖）
    """
    cfg = cfg or _DEFAULT_CONFIG
    dfs_for_scan: List[pd.DataFrame] = []
    if isinstance(result_df, pd.DataFrame):
        dfs_for_scan.append(result_df)
    if extra_dfs:
        dfs_for_scan.extend([d for d in extra_dfs if isinstance(d, pd.DataFrame)])

    verdicts: List[ClaimVerdict] = []
    findings_by_id: Dict[str, _fc.KeyFinding] = {}
    fact_card_present = isinstance(fact_card, _fc.FactCard)

    if fact_card_present:
        for kf in fact_card.key_findings:
            findings_by_id[kf.claim_id] = kf
            ev = kf.evidence
            ok = False
            reason = ""
            if isinstance(ev, _fc.ResultTableEvidence):
                ok, reason = _verify_result_table(ev, result_df, cfg)
            elif isinstance(ev, _fc.ComputedEvidence):
                ok, reason = _verify_computed(ev, result_df, cfg)
            elif isinstance(ev, _fc.KBLookupEvidence):
                ok, reason = _verify_kb_lookup(ev, semantic_store)
            else:
                reason = f"未知 evidence 类型: {type(ev).__name__}"

            if ok:
                verdicts.append(ClaimVerdict(kf.claim_id, "verified", reason))
                continue

            # 第二段：LLM 兜底（仅当规则失败 + 启用 + result_df 可用）
            if (
                cfg.llm_fallback_enabled
                and isinstance(result_df, pd.DataFrame)
                and not result_df.empty
            ):
                supported, llm_reason = _llm_fallback_judge(
                    claim_text=kf.claim_text or "",
                    df=result_df,
                    rule_reason=reason,
                    client_factory=client_factory,
                )
                if supported:
                    verdicts.append(
                        ClaimVerdict(kf.claim_id, "verified_by_llm", llm_reason)
                    )
                    continue
                verdicts.append(
                    ClaimVerdict(
                        kf.claim_id,
                        "unverified",
                        f"rule_failed({reason}); llm_failed({llm_reason})",
                    )
                )
            else:
                verdicts.append(ClaimVerdict(kf.claim_id, "unverified", reason))

    # 野生数字扫描总是跑（独立兜底）
    extracted, wild_unverified = scan_wild_numbers(rendered_text, dfs_for_scan, cfg)

    total = len(verdicts)
    n_verified = sum(1 for v in verdicts if v.status == "verified")
    n_llm = sum(1 for v in verdicts if v.status == "verified_by_llm")
    n_unverified = sum(1 for v in verdicts if v.status == "unverified")
    miss_ratio = (
        (n_unverified / total) if total else (1.0 if wild_unverified else 0.0)
    )

    unverified_claim_ids = [v.claim_id for v in verdicts if v.status == "unverified"]
    marked_text = _mark_text_with_unverified(
        text=rendered_text,
        wild_unverified=wild_unverified,
        wild_mark=cfg.wild_number_mark,
        unverified_claim_ids=unverified_claim_ids,
        unverified_claim_mark=cfg.unverified_mark,
        findings_by_id=findings_by_id,
    )

    should_regen = miss_ratio > cfg.reject_ratio_threshold

    if not fact_card_present and not extracted:
        reason_summary = "no_fact_card_no_wild_numbers"
    elif not fact_card_present:
        reason_summary = (
            "no_fact_card; wild_numbers_unverified=%d/%d"
            % (len(wild_unverified), len(extracted))
        )
    else:
        reason_summary = (
            f"verified={n_verified}, llm={n_llm}, unverified={n_unverified}, "
            f"wild_unverified={len(wild_unverified)}/{len(extracted)}"
        )

    return GroundingResult(
        fact_card_present=fact_card_present,
        total_claims=total,
        verified=n_verified,
        verified_by_llm=n_llm,
        unverified=n_unverified,
        miss_ratio=miss_ratio,
        verdicts=verdicts,
        wild_numbers=extracted,
        wild_numbers_unverified=wild_unverified,
        marked_text=marked_text or rendered_text,
        should_regenerate=should_regen,
        reason=reason_summary,
    )


__all__ = [
    "GroundingConfig",
    "GroundingResult",
    "ClaimVerdict",
    "verify",
    "scan_wild_numbers",
]
