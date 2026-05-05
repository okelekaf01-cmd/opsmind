"""
GroundingMetricsStore — Grounding Rate / Sanity Coverage 持久化
（PRD 4.29 阶段 D · Sub-D1 + Sub-D3）

设计：
- SQLite 单库 `data/grounding_metrics.sqlite3`（与 ExperienceStore 同一持久化模式）
- 两张表：
    grounding_events   每次 GroundingVerifier 校验结果（claim 计数 + 野生数字）
    sanity_events      每次 ResultSanityChecker 触发的 issue（kind / severity）
- 跨 DataSpace / 跨 session 聚合，按天统计 Grounding Rate
- 阈值告警在 API 层处理：GR < 95% 黄；GR < 85% 红
"""

from __future__ import annotations

import contextlib
import logging
import os
import sqlite3
import threading
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Dict, Iterator, List, Optional

logger = logging.getLogger(__name__)


_DEFAULT_DB_PATH = Path("data") / "grounding_metrics.sqlite3"


_SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS grounding_events (
    id                INTEGER PRIMARY KEY AUTOINCREMENT,
    ts_utc            TEXT    NOT NULL,
    dataspace_id      TEXT,
    session_id        TEXT,
    intent            TEXT,
    has_fact_card     INTEGER NOT NULL DEFAULT 0,
    total_claims      INTEGER NOT NULL DEFAULT 0,
    verified          INTEGER NOT NULL DEFAULT 0,
    verified_by_llm   INTEGER NOT NULL DEFAULT 0,
    unverified        INTEGER NOT NULL DEFAULT 0,
    miss_ratio        REAL    NOT NULL DEFAULT 0.0,
    wild_extracted    INTEGER NOT NULL DEFAULT 0,
    wild_unverified   INTEGER NOT NULL DEFAULT 0,
    should_regenerate INTEGER NOT NULL DEFAULT 0,
    source            TEXT    NOT NULL DEFAULT 'live'  -- live | canary
);
CREATE INDEX IF NOT EXISTS idx_ge_ts ON grounding_events(ts_utc);
CREATE INDEX IF NOT EXISTS idx_ge_ds ON grounding_events(dataspace_id);

CREATE TABLE IF NOT EXISTS sanity_events (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    ts_utc       TEXT    NOT NULL,
    dataspace_id TEXT,
    session_id   TEXT,
    rule_kind    TEXT    NOT NULL,    -- result_empty / join_inflation_suspected / missing_filter_hint / grounding_unverified
    severity     TEXT    NOT NULL,
    description  TEXT,
    source       TEXT    NOT NULL DEFAULT 'live'
);
CREATE INDEX IF NOT EXISTS idx_se_ts ON sanity_events(ts_utc);
CREATE INDEX IF NOT EXISTS idx_se_kind ON sanity_events(rule_kind);
"""


_LOCK = threading.Lock()
_INITIALIZED_PATHS: set = set()


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _resolve_db_path(db_path: Optional[Path | str] = None) -> Path:
    if db_path:
        return Path(db_path)
    env = os.getenv("OPSMIND_GROUNDING_METRICS_DB")
    if env:
        return Path(env)
    return _DEFAULT_DB_PATH


def _ensure_schema(path: Path) -> None:
    if str(path) in _INITIALIZED_PATHS:
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    with _LOCK:
        if str(path) in _INITIALIZED_PATHS:
            return
        with sqlite3.connect(str(path)) as conn:
            conn.executescript(_SCHEMA_SQL)
        _INITIALIZED_PATHS.add(str(path))


@contextlib.contextmanager
def _conn(db_path: Optional[Path | str] = None) -> Iterator[sqlite3.Connection]:
    path = _resolve_db_path(db_path)
    _ensure_schema(path)
    c = sqlite3.connect(str(path), isolation_level=None)
    c.row_factory = sqlite3.Row
    try:
        yield c
    finally:
        c.close()


# ── 写侧 ────────────────────────────────────────────────────────────────────

def record_grounding_event(
    *,
    grounding: Dict[str, Any],
    dataspace_id: Optional[str] = None,
    session_id: Optional[str] = None,
    intent: Optional[str] = None,
    source: str = "live",
    db_path: Optional[Path | str] = None,
) -> None:
    """把一次 GroundingVerifier 结果写入 grounding_events。

    grounding 来自 GroundingResult.to_dict()。失败不抛，避免污染主流程。
    """
    if not isinstance(grounding, dict):
        return
    try:
        with _conn(db_path) as c:
            c.execute(
                """INSERT INTO grounding_events
                (ts_utc, dataspace_id, session_id, intent, has_fact_card,
                 total_claims, verified, verified_by_llm, unverified, miss_ratio,
                 wild_extracted, wild_unverified, should_regenerate, source)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (
                    _now_iso(),
                    dataspace_id or None,
                    session_id or None,
                    intent or None,
                    int(bool(grounding.get("fact_card_present"))),
                    int(grounding.get("total_claims") or 0),
                    int(grounding.get("verified") or 0),
                    int(grounding.get("verified_by_llm") or 0),
                    int(grounding.get("unverified") or 0),
                    float(grounding.get("miss_ratio") or 0.0),
                    len(grounding.get("wild_numbers") or []),
                    len(grounding.get("wild_numbers_unverified") or []),
                    int(bool(grounding.get("should_regenerate"))),
                    source,
                ),
            )
    except Exception as exc:  # noqa: BLE001
        logger.warning("[GroundingMetrics] 写 grounding_events 失败: %s", exc)


def record_sanity_event(
    *,
    rule_kind: str,
    severity: str,
    description: str = "",
    dataspace_id: Optional[str] = None,
    session_id: Optional[str] = None,
    source: str = "live",
    db_path: Optional[Path | str] = None,
) -> None:
    """记录一次 Sanity rule 触发事件。"""
    if not rule_kind:
        return
    try:
        with _conn(db_path) as c:
            c.execute(
                """INSERT INTO sanity_events
                (ts_utc, dataspace_id, session_id, rule_kind, severity, description, source)
                VALUES (?, ?, ?, ?, ?, ?, ?)""",
                (
                    _now_iso(),
                    dataspace_id or None,
                    session_id or None,
                    str(rule_kind),
                    str(severity or "info"),
                    str(description or "")[:1000],
                    source,
                ),
            )
    except Exception as exc:  # noqa: BLE001
        logger.warning("[GroundingMetrics] 写 sanity_events 失败: %s", exc)


# ── 读侧 ────────────────────────────────────────────────────────────────────

@dataclass
class GroundingSummary:
    window_days: int
    total_events: int
    total_claims: int
    verified: int
    verified_by_llm: int
    unverified: int
    grounding_rate: float            # (verified + verified_by_llm) / total_claims
    wild_unverified: int
    wild_extracted: int
    should_regenerate_count: int
    by_day: List[Dict[str, Any]]
    by_dataspace: List[Dict[str, Any]]
    alert_level: str                 # "ok" | "warn" | "critical"

    def to_dict(self) -> Dict[str, Any]:
        return {
            "window_days": self.window_days,
            "total_events": self.total_events,
            "total_claims": self.total_claims,
            "verified": self.verified,
            "verified_by_llm": self.verified_by_llm,
            "unverified": self.unverified,
            "grounding_rate": round(self.grounding_rate, 4),
            "wild_extracted": self.wild_extracted,
            "wild_unverified": self.wild_unverified,
            "should_regenerate_count": self.should_regenerate_count,
            "by_day": self.by_day,
            "by_dataspace": self.by_dataspace,
            "alert_level": self.alert_level,
        }


def get_grounding_summary(
    *,
    window_days: int = 7,
    dataspace_id: Optional[str] = None,
    source: str = "live",
    db_path: Optional[Path | str] = None,
) -> GroundingSummary:
    """聚合最近 N 天的 Grounding Rate 概览（PRD Sub-D1）。"""
    window_days = max(1, int(window_days))
    cutoff = (datetime.now(timezone.utc) - timedelta(days=window_days)).isoformat()

    base_filter = "ts_utc >= ? AND source = ?"
    params: List[Any] = [cutoff, source]
    if dataspace_id:
        base_filter += " AND dataspace_id = ?"
        params.append(dataspace_id)

    with _conn(db_path) as c:
        agg = c.execute(
            f"""SELECT
                COUNT(*) AS n,
                COALESCE(SUM(total_claims), 0) AS tc,
                COALESCE(SUM(verified), 0) AS v,
                COALESCE(SUM(verified_by_llm), 0) AS vl,
                COALESCE(SUM(unverified), 0) AS u,
                COALESCE(SUM(wild_extracted), 0) AS we,
                COALESCE(SUM(wild_unverified), 0) AS wu,
                COALESCE(SUM(should_regenerate), 0) AS sr
            FROM grounding_events WHERE {base_filter}""",
            params,
        ).fetchone()

        by_day_rows = c.execute(
            f"""SELECT
                substr(ts_utc, 1, 10) AS day,
                COUNT(*) AS n,
                COALESCE(SUM(total_claims), 0) AS tc,
                COALESCE(SUM(verified), 0) AS v,
                COALESCE(SUM(verified_by_llm), 0) AS vl,
                COALESCE(SUM(unverified), 0) AS u,
                COALESCE(SUM(wild_unverified), 0) AS wu
            FROM grounding_events WHERE {base_filter}
            GROUP BY day ORDER BY day""",
            params,
        ).fetchall()

        by_ds_rows = c.execute(
            f"""SELECT
                COALESCE(dataspace_id, '_unbound') AS dataspace_id,
                COUNT(*) AS n,
                COALESCE(SUM(total_claims), 0) AS tc,
                COALESCE(SUM(verified), 0) AS v,
                COALESCE(SUM(verified_by_llm), 0) AS vl,
                COALESCE(SUM(unverified), 0) AS u,
                COALESCE(SUM(wild_unverified), 0) AS wu
            FROM grounding_events WHERE {base_filter}
            GROUP BY dataspace_id ORDER BY n DESC""",
            params,
        ).fetchall()

    n = int(agg["n"] or 0)
    tc = int(agg["tc"] or 0)
    v = int(agg["v"] or 0)
    vl = int(agg["vl"] or 0)
    u = int(agg["u"] or 0)
    wu = int(agg["wu"] or 0)
    we = int(agg["we"] or 0)
    sr = int(agg["sr"] or 0)

    if tc > 0:
        gr = (v + vl) / tc
    else:
        # 无事实卡时退化用野生数字命中率（we 中不在 wu 的比例）
        gr = ((we - wu) / we) if we > 0 else 1.0

    if gr < 0.85:
        alert = "critical"
    elif gr < 0.95:
        alert = "warn"
    else:
        alert = "ok"

    def _row_dict(row: sqlite3.Row) -> Dict[str, Any]:
        d = dict(row)
        d_tc = int(d.get("tc") or 0)
        d_v = int(d.get("v") or 0)
        d_vl = int(d.get("vl") or 0)
        d_we = int(d.get("we") or 0) if "we" in d else 0
        d_wu = int(d.get("wu") or 0)
        if d_tc > 0:
            d["grounding_rate"] = round((d_v + d_vl) / d_tc, 4)
        elif d_we > 0:
            d["grounding_rate"] = round((d_we - d_wu) / d_we, 4)
        else:
            d["grounding_rate"] = 1.0
        return d

    return GroundingSummary(
        window_days=window_days,
        total_events=n,
        total_claims=tc,
        verified=v,
        verified_by_llm=vl,
        unverified=u,
        grounding_rate=gr,
        wild_extracted=we,
        wild_unverified=wu,
        should_regenerate_count=sr,
        by_day=[_row_dict(r) for r in by_day_rows],
        by_dataspace=[_row_dict(r) for r in by_ds_rows],
        alert_level=alert,
    )


@dataclass
class SanityCoverageRow:
    rule_kind: str
    triggers_live: int
    triggers_canary: int
    last_triggered_at: Optional[str]
    suspected_dead: bool

    def to_dict(self) -> Dict[str, Any]:
        return {
            "rule_kind": self.rule_kind,
            "triggers_live": self.triggers_live,
            "triggers_canary": self.triggers_canary,
            "last_triggered_at": self.last_triggered_at,
            "suspected_dead": self.suspected_dead,
        }


def get_sanity_coverage(
    *,
    window_days: int = 7,
    db_path: Optional[Path | str] = None,
) -> List[SanityCoverageRow]:
    """聚合最近 N 天每条 sanity rule 的触发情况（PRD Sub-D3）。

    suspected_dead = 7 天内真实流量 + 金丝雀都 0 触发 → 该 rule 可能已死代码化。
    """
    window_days = max(1, int(window_days))
    cutoff = (datetime.now(timezone.utc) - timedelta(days=window_days)).isoformat()

    # 起步覆盖：明确列出需要监控的 rule。新增 rule 时显式补充，避免 silent miss。
    monitored_rules = [
        "result_empty",
        "join_inflation_suspected",
        "missing_filter_hint",
        "grounding_unverified",
    ]

    out: List[SanityCoverageRow] = []
    with _conn(db_path) as c:
        for rule in monitored_rules:
            row_live = c.execute(
                """SELECT COUNT(*) AS n, MAX(ts_utc) AS last_ts
                FROM sanity_events
                WHERE rule_kind = ? AND source = 'live' AND ts_utc >= ?""",
                (rule, cutoff),
            ).fetchone()
            row_canary = c.execute(
                """SELECT COUNT(*) AS n, MAX(ts_utc) AS last_ts
                FROM sanity_events
                WHERE rule_kind = ? AND source = 'canary' AND ts_utc >= ?""",
                (rule, cutoff),
            ).fetchone()
            n_live = int(row_live["n"] or 0)
            n_canary = int(row_canary["n"] or 0)
            last_ts = max(
                (row_live["last_ts"] or ""),
                (row_canary["last_ts"] or ""),
            ) or None
            out.append(SanityCoverageRow(
                rule_kind=rule,
                triggers_live=n_live,
                triggers_canary=n_canary,
                last_triggered_at=last_ts,
                suspected_dead=(n_live == 0 and n_canary == 0),
            ))
    return out


__all__ = [
    "record_grounding_event",
    "record_sanity_event",
    "get_grounding_summary",
    "get_sanity_coverage",
    "GroundingSummary",
    "SanityCoverageRow",
]
