"""
NER Guard — 命名实体强校验（PRD 4.29 阶段 A · Sub-A2）

任何 LLM 生成的回答（CHAT / RAG / DATA / SCHEMA）发送给用户前，先过一道
schema 标识符校验：抽取看起来像表名/字段名的 token，在当前 DataSpace 的
SemanticStore 中查实是否存在；不存在的标记为「未命中」。

设计要点：
- 配置化：前缀/正则/阈值集中在 NERGuardConfig，便于扩展（不绑定 fact_*/dim_*）
- 无 DataSpace 时直接 pass（不影响纯聊天/无知识库会话）
- 起步阶段：未命中只 mark + 日志，不阻断；reject 接口预留以备阶段 B 接通"回炉重生成"
- 误伤控制：默认仅校验"前缀白名单 + 反引号/中括号包裹"标识符；普通 snake_case
  在 strict 模式下才纳入校验，避免把 monthly_summary 这类自然短语误标
"""

from __future__ import annotations

import logging
import re
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Set, Tuple

logger = logging.getLogger(__name__)


# ── 配置 ─────────────────────────────────────────────────────────────────────

@dataclass
class NERGuardConfig:
    """NER Guard 行为配置。所有阈值/正则集中在这里，避免散落到代码里。"""

    # 数仓常见前缀。命中 ^(prefix)_\w+ 形式的 token 一定纳入校验。
    schema_prefixes: Tuple[str, ...] = (
        "fact", "dim", "stg", "tmp", "raw", "ods", "dws", "ads", "mid", "app",
    )
    # 严格模式：是否把"含至少一个下划线的 snake_case 多段词"也纳入校验
    # 默认 False —— 避免把 monthly_summary / business_meaning 这种普通名词误伤
    strict_snake_case: bool = False
    # 未命中阈值：超过此比例触发 reject 行为
    reject_ratio_threshold: float = 0.5
    # 起步阶段是否启用 reject。False = 仅 mark + 日志（PRD 起步策略）
    reject_enabled: bool = False
    # 标记文案：插入到未命中 token 的尾部
    mark_template: str = " ⚠️[此名称在当前数据空间未找到]"
    # token 抽取的最大处理长度，避免在超长回答上做正则爆栈
    max_text_chars: int = 200_000


_DEFAULT_CONFIG = NERGuardConfig()


# ── 结果对象 ─────────────────────────────────────────────────────────────────

@dataclass
class NERGuardResult:
    """NER Guard 校验结果。"""

    action: str                      # "pass" | "mark" | "reject" | "skipped"
    marked_text: str                 # 处理后的回答（pass/skipped 时与原文一致）
    extracted_tokens: List[str] = field(default_factory=list)
    unverified_tokens: List[str] = field(default_factory=list)
    verified_tokens: List[str] = field(default_factory=list)
    hit_ratio: float = 1.0           # 命中率（verified / extracted）
    reason: str = ""

    def to_dict(self) -> Dict[str, Any]:
        return {
            "action": self.action,
            "extracted_tokens": list(self.extracted_tokens),
            "unverified_tokens": list(self.unverified_tokens),
            "verified_tokens": list(self.verified_tokens),
            "hit_ratio": self.hit_ratio,
            "reason": self.reason,
        }


# ── token 抽取 ────────────────────────────────────────────────────────────────

def _build_prefix_pattern(prefixes: Tuple[str, ...]) -> re.Pattern:
    """构造 ^(prefix1|prefix2|...)_\\w+ 不区分大小写的正则。"""
    if not prefixes:
        return re.compile(r"(?!)")  # 永不匹配
    alt = "|".join(re.escape(p) for p in prefixes)
    # 前面加 \b 避免匹配到 super_fact_orders 这类拼接词中的子串
    return re.compile(rf"\b(?:{alt})_[A-Za-z0-9_]+", re.IGNORECASE)


# 反引号 / 中括号 / 双引号包裹的标识符（数据库标识符的常见包裹形式）
_BACKQUOTED = re.compile(r"`([A-Za-z_][A-Za-z0-9_]*)`")
_BRACKETED = re.compile(r"\[([A-Za-z_][A-Za-z0-9_]*)\]")
_DQUOTED = re.compile(r'"([A-Za-z_][A-Za-z0-9_]*)"')

# 严格模式下的 snake_case：至少 2 段、字母开头、不全为小写英语自然词
_SNAKE_CASE = re.compile(r"\b[a-z][a-z0-9]*(?:_[a-z0-9]+){1,}\b")

# 严格模式下需排除的"自然短语 snake_case"（业务术语白名单），避免误伤
_NATURAL_PHRASE_DENYLIST: Set[str] = {
    "business_meaning", "primary_key", "foreign_key", "data_quality",
    "data_space", "knowledge_base", "row_count", "column_name",
    "session_id", "user_id", "file_path", "max_tokens", "system_prompt",
    "mix_mode", "needs_data", "needs_kb",
}


def extract_schema_tokens(text: str, cfg: Optional[NERGuardConfig] = None) -> List[str]:
    """从文本中抽取看起来像 schema 标识符的 token。

    返回去重后保持首次出现顺序的列表（保留原大小写）。
    """
    cfg = cfg or _DEFAULT_CONFIG
    if not text or not isinstance(text, str):
        return []
    text = text[: cfg.max_text_chars]

    seen: Set[str] = set()
    out: List[str] = []

    def _add(tok: str) -> None:
        t = tok.strip()
        if not t:
            return
        key = t.lower()
        if key in seen:
            return
        seen.add(key)
        out.append(t)

    prefix_pat = _build_prefix_pattern(cfg.schema_prefixes)
    for m in prefix_pat.finditer(text):
        _add(m.group(0))

    for pat in (_BACKQUOTED, _BRACKETED, _DQUOTED):
        for m in pat.finditer(text):
            _add(m.group(1))

    if cfg.strict_snake_case:
        for m in _SNAKE_CASE.finditer(text):
            tok = m.group(0)
            if tok.lower() in _NATURAL_PHRASE_DENYLIST:
                continue
            _add(tok)

    return out


# ── 真实性校验 ────────────────────────────────────────────────────────────────

def _build_known_identifier_set(semantic_store: Any) -> Set[str]:
    """从 SemanticStore 拉取所有合法标识符（表名 + 列名），lower-case 集合。

    semantic_store 必须实现 list_tables() 与 get_table(name)。
    异常情况下返回空集合，由调用方判定为 skipped。
    """
    known: Set[str] = set()
    try:
        tables = semantic_store.list_tables() or []
    except Exception as exc:  # noqa: BLE001
        logger.warning("[NERGuard] semantic_store.list_tables 失败: %s", exc)
        return known

    for name in tables:
        if not isinstance(name, str):
            continue
        known.add(name.lower())
        # 同步兜底取列名（失败不阻塞）
        try:
            ts = semantic_store.get_table(name)
        except Exception:  # noqa: BLE001
            ts = None
        if ts and getattr(ts, "columns", None):
            for col in ts.columns:
                col_name = getattr(col, "name", None)
                if isinstance(col_name, str) and col_name:
                    known.add(col_name.lower())
    return known


def _mark_unverified(text: str, unverified: List[str], template: str) -> str:
    """在文本中给 unverified token 末尾追加警示 marker（仅首次出现处追加，避免重复轰炸）。"""
    if not unverified:
        return text
    out = text
    inserted: Set[str] = set()
    for tok in unverified:
        if tok in inserted:
            continue
        # 用单词边界匹配，避免在已经追加的 marker 内重复插入
        pat = re.compile(rf"(?<![A-Za-z0-9_]){re.escape(tok)}(?![A-Za-z0-9_])")
        m = pat.search(out)
        if not m:
            continue
        end = m.end()
        out = out[:end] + template + out[end:]
        inserted.add(tok)
    return out


def validate(
    text: str,
    semantic_store: Optional[Any],
    cfg: Optional[NERGuardConfig] = None,
) -> NERGuardResult:
    """对一段 LLM 回答执行 NER Guard 校验。

    Args:
        text:           待校验回答（markdown / 纯文本均可）
        semantic_store: 当前 DataSpace 的 SemanticStore；为 None 时直接 skip
        cfg:            可选的 NERGuardConfig 覆盖

    Returns:
        NERGuardResult 含 action / marked_text / 命中明细
    """
    cfg = cfg or _DEFAULT_CONFIG

    if not text or not isinstance(text, str):
        return NERGuardResult(action="skipped", marked_text=text or "", reason="empty_text")

    if semantic_store is None:
        return NERGuardResult(action="skipped", marked_text=text, reason="no_semantic_store")

    tokens = extract_schema_tokens(text, cfg)
    if not tokens:
        return NERGuardResult(action="pass", marked_text=text, reason="no_schema_token")

    known = _build_known_identifier_set(semantic_store)
    if not known:
        # KB 暂时空 / 加载失败：保守跳过（避免对全新 DataSpace 把所有合法 token 全标红）
        return NERGuardResult(
            action="skipped",
            marked_text=text,
            extracted_tokens=tokens,
            reason="known_identifier_set_empty",
        )

    verified: List[str] = []
    unverified: List[str] = []
    for tok in tokens:
        if tok.lower() in known:
            verified.append(tok)
        else:
            unverified.append(tok)

    total = len(tokens)
    hit_ratio = (len(verified) / total) if total else 1.0

    if not unverified:
        return NERGuardResult(
            action="pass",
            marked_text=text,
            extracted_tokens=tokens,
            verified_tokens=verified,
            hit_ratio=hit_ratio,
            reason="all_verified",
        )

    miss_ratio = 1.0 - hit_ratio
    if cfg.reject_enabled and miss_ratio > cfg.reject_ratio_threshold:
        # 起步默认 reject_enabled=False；此分支为阶段 B 接通"回炉重生成"预留
        return NERGuardResult(
            action="reject",
            marked_text=text,
            extracted_tokens=tokens,
            verified_tokens=verified,
            unverified_tokens=unverified,
            hit_ratio=hit_ratio,
            reason=f"miss_ratio_{miss_ratio:.2f}_above_threshold",
        )

    marked = _mark_unverified(text, unverified, cfg.mark_template)
    logger.info(
        "[NERGuard] 命中率 %.2f，标记 %d 个未验证 token: %s",
        hit_ratio, len(unverified), unverified,
    )
    return NERGuardResult(
        action="mark",
        marked_text=marked,
        extracted_tokens=tokens,
        verified_tokens=verified,
        unverified_tokens=unverified,
        hit_ratio=hit_ratio,
        reason="partial_unverified",
    )


__all__ = [
    "NERGuardConfig",
    "NERGuardResult",
    "extract_schema_tokens",
    "validate",
]
