"""关系图谱 RelationGraph —— 周期 2 落地实现。

职责：
  - 存储表间 JOIN 边（主外键 / 业务键 / 时间窗口）
  - 关联类型标注：1:1 / 1:N / N:1 / N:N
  - 给定分析目标表集合，搜索覆盖路径，并附风险标注

实现：
  - 持久化：JSON 单文件 `data/dataspaces/{space_id}.relation_graph.json`
  - 构图：从 IngestReport.fk_candidates 中 overlap_pct >= 阈值的边导入；
    cardinality 由父子端 PK 候选 / unique_pct 推断
  - 路径搜索：BFS 在无向意义下找；2 表用最短路径，3+ 表用贪心增量；
    `max_hops` / `max_paths` 双重剪枝防爆
  - 风险标注：N:N / 低置信度 / 经过 hub 节点 都会写入 risk_notes

约束：
  - 算法基于图通用性，不假设具体表名 / 业务域
  - 不读 DATA_DICTIONARY 类资源
"""
from __future__ import annotations

import json
import logging
import threading
from collections import defaultdict, deque
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING, Any, Dict, Iterable, List, Optional, Tuple

if TYPE_CHECKING:
    from src.services.dataset_ingestor import IngestReport

logger = logging.getLogger(__name__)


JoinCardinality = str  # "1:1" | "1:N" | "N:1" | "N:N"
JoinKind = str         # "primary_foreign" | "business_key" | "time_window"


@dataclass
class JoinEdge:
    from_table: str
    from_col: str
    to_table: str
    to_col: str
    cardinality: JoinCardinality = "N:1"
    kind: JoinKind = "primary_foreign"
    confidence: float = 0.0
    notes: str = ""

    def key(self) -> Tuple[str, str, str, str]:
        return (self.from_table, self.from_col, self.to_table, self.to_col)


@dataclass
class JoinPath:
    edges: List[JoinEdge] = field(default_factory=list)
    expected_cardinality: JoinCardinality = "N:1"
    risk_notes: List[str] = field(default_factory=list)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "edges": [asdict(e) for e in self.edges],
            "expected_cardinality": self.expected_cardinality,
            "risk_notes": list(self.risk_notes),
        }


_DEFAULT_KB_ROOT = Path("data/dataspaces")
# 一个表参与的边数 >= 此阈值时，视为 hub 节点（路径经过它会触发风险提示）
_HUB_DEGREE_THRESHOLD = 6


class RelationGraph:
    """关系图谱存储 + 路径推荐。

    线程安全：写边和加载图均加锁。
    """

    def __init__(
        self,
        space_id: str,
        *,
        kb_root: Optional[Path | str] = None,
    ) -> None:
        if not space_id or not str(space_id).strip():
            raise ValueError("RelationGraph 需要 space_id")
        self.space_id = str(space_id).strip()
        root = Path(kb_root) if kb_root else _DEFAULT_KB_ROOT
        root.mkdir(parents=True, exist_ok=True)
        self.kb_root = root
        self.json_path = root / f"{self.space_id}.relation_graph.json"
        self._lock = threading.Lock()
        self._edges: List[JoinEdge] = []
        self._load()

    # ── 持久化 ──────────────────────────────────────────────────────────────

    def _load(self) -> None:
        if not self.json_path.exists():
            return
        try:
            with self.json_path.open("r", encoding="utf-8") as f:
                data = json.load(f)
            edges = data.get("edges") or []
            self._edges = [JoinEdge(**e) for e in edges if isinstance(e, dict)]
        except Exception as exc:  # noqa: BLE001
            logger.warning(
                "[RelationGraph:%s] load %s failed: %s — start empty",
                self.space_id, self.json_path, exc,
            )
            self._edges = []

    def _persist(self) -> None:
        payload = {"space_id": self.space_id, "edges": [asdict(e) for e in self._edges]}
        tmp = self.json_path.with_suffix(self.json_path.suffix + ".tmp")
        with tmp.open("w", encoding="utf-8") as f:
            json.dump(payload, f, ensure_ascii=False, indent=2)
        tmp.replace(self.json_path)

    # ── 写入 ────────────────────────────────────────────────────────────────

    def add_edge(self, edge: JoinEdge) -> None:
        if not edge or not edge.from_table or not edge.to_table:
            raise ValueError("JoinEdge 必须有 from_table 和 to_table")
        with self._lock:
            # 同 key 替换，避免重复
            existing_idx = next(
                (i for i, e in enumerate(self._edges) if e.key() == edge.key()), None,
            )
            if existing_idx is not None:
                self._edges[existing_idx] = edge
            else:
                self._edges.append(edge)
            self._persist()

    def remove_edge(
        self, from_table: str, from_col: str, to_table: str, to_col: str,
    ) -> None:
        with self._lock:
            before = len(self._edges)
            self._edges = [
                e for e in self._edges
                if e.key() != (from_table, from_col, to_table, to_col)
            ]
            if len(self._edges) != before:
                self._persist()

    def clear(self) -> None:
        with self._lock:
            self._edges = []
            self._persist()

    # ── 查询 ────────────────────────────────────────────────────────────────

    def edges_of(self, table: str) -> List[JoinEdge]:
        return [
            e for e in self._edges
            if e.from_table == table or e.to_table == table
        ]

    def neighbors(self, table: str) -> List[str]:
        out: set[str] = set()
        for e in self._edges:
            if e.from_table == table:
                out.add(e.to_table)
            elif e.to_table == table:
                out.add(e.from_table)
        return sorted(out)

    def all_edges(self) -> List[JoinEdge]:
        return list(self._edges)

    def all_tables(self) -> List[str]:
        ts: set[str] = set()
        for e in self._edges:
            ts.add(e.from_table)
            ts.add(e.to_table)
        return sorted(ts)

    # ── 构图入口 ────────────────────────────────────────────────────────────

    def build_from_ingest_report(
        self,
        report: "IngestReport",
        *,
        overlap_threshold: float = 0.8,
        replace: bool = True,
    ) -> Dict[str, Any]:
        """从 IngestReport.fk_candidates 构建图。

        Args:
          overlap_threshold: 子集值在父表覆盖率阈值，低于此值的 FK 候选忽略
          replace: True 时清空已有边再导入；False 则增量追加

        Returns:
          {"edges_added": N, "edges_skipped_low_overlap": M, "edges_skipped_self_loop": K}
        """
        if report is None:
            raise ValueError("report 不能为空")
        col_unique: Dict[Tuple[str, str], float] = {}
        pk_set: set[Tuple[str, str]] = set()
        for t in report.tables or []:
            for c in t.columns or []:
                col_unique[(t.table, c.name)] = float(c.unique_pct or 0.0)
            for pk in t.pk_candidates or []:
                pk_set.add((t.table, pk))

        new_edges: List[JoinEdge] = []
        skipped_low = 0
        skipped_self = 0
        for fk in report.fk_candidates or []:
            if fk.overlap_pct is None or float(fk.overlap_pct) < float(overlap_threshold):
                skipped_low += 1
                continue
            if fk.from_table == fk.to_table:
                skipped_self += 1
                continue
            cardinality = self._infer_edge_cardinality(
                fk.from_table, fk.from_col, fk.to_table, fk.to_col,
                col_unique=col_unique, pk_set=pk_set,
            )
            new_edges.append(JoinEdge(
                from_table=fk.from_table,
                from_col=fk.from_col,
                to_table=fk.to_table,
                to_col=fk.to_col,
                cardinality=cardinality,
                kind="primary_foreign",
                confidence=float(fk.overlap_pct),
                notes=fk.reason or "",
            ))

        with self._lock:
            if replace:
                self._edges = list(new_edges)
            else:
                # 增量去重
                existing_keys = {e.key() for e in self._edges}
                for e in new_edges:
                    if e.key() not in existing_keys:
                        self._edges.append(e)
                        existing_keys.add(e.key())
            self._persist()

        return {
            "edges_added": len(new_edges),
            "edges_skipped_low_overlap": skipped_low,
            "edges_skipped_self_loop": skipped_self,
            "total_edges_after": len(self._edges),
        }

    @staticmethod
    def _infer_edge_cardinality(
        from_table: str, from_col: str,
        to_table: str, to_col: str,
        *,
        col_unique: Dict[Tuple[str, str], float],
        pk_set: set[Tuple[str, str]],
    ) -> JoinCardinality:
        """父子端唯一性判断 cardinality。

        - 父子都是 PK → 1:1
        - 仅父端是 PK / unique=1 → N:1（子表多行指向父表一行）
        - 仅子端是 PK → 1:N
        - 都不唯一 → N:N
        """
        from_is_unique = (
            (from_table, from_col) in pk_set
            or col_unique.get((from_table, from_col), 0.0) >= 0.999
        )
        to_is_unique = (
            (to_table, to_col) in pk_set
            or col_unique.get((to_table, to_col), 0.0) >= 0.999
        )
        if from_is_unique and to_is_unique:
            return "1:1"
        if to_is_unique and not from_is_unique:
            return "N:1"
        if from_is_unique and not to_is_unique:
            return "1:N"
        return "N:N"

    # ── 路径搜索 ────────────────────────────────────────────────────────────

    def find_join_paths(
        self,
        tables: List[str],
        *,
        max_hops: int = 3,
        max_paths: int = 5,
    ) -> List[JoinPath]:
        """给定必须覆盖的表集合，返回若干候选 JOIN 路径，按置信度降序。

        - 1 张表 → 返回空路径占位（无需 JOIN）
        - 2 张表 → BFS 找若干最短路径
        - 3+ 张表 → 贪心增量：先找前两张的路径，再依次扩展到剩余表
                     （多表覆盖问题是 NP-hard，本实现取近似解）
        """
        if not tables:
            return []
        # 去重保持顺序
        seen: set[str] = set()
        targets: List[str] = []
        for t in tables:
            if t and t not in seen:
                seen.add(t)
                targets.append(t)

        if len(targets) == 1:
            return [JoinPath(edges=[], expected_cardinality="1:1", risk_notes=[])]

        max_hops = max(1, int(max_hops))
        max_paths = max(1, int(max_paths))

        # 预计算邻接 + degree（用于 hub 风险标注）
        adj = self._build_adjacency()
        degree = self._table_degree()

        if len(targets) == 2:
            return self._bfs_paths_pair(
                targets[0], targets[1],
                adj=adj, degree=degree,
                max_hops=max_hops, max_paths=max_paths,
            )

        # 3+ 表：贪心，从前两张开始
        seed_paths = self._bfs_paths_pair(
            targets[0], targets[1],
            adj=adj, degree=degree,
            max_hops=max_hops, max_paths=max_paths,
        )
        if not seed_paths:
            return []

        extended: List[JoinPath] = []
        for seed in seed_paths:
            covered = self._covered_tables(seed, start=targets[0])
            ok = True
            current_path = JoinPath(
                edges=list(seed.edges),
                expected_cardinality=seed.expected_cardinality,
                risk_notes=list(seed.risk_notes),
            )
            for next_t in targets[2:]:
                if next_t in covered:
                    continue
                # 从已覆盖集中任意一表扩展（取边数最少的来源以减少噪声）
                best_sub: Optional[JoinPath] = None
                for src in sorted(covered, key=lambda x: degree.get(x, 0)):
                    sub_paths = self._bfs_paths_pair(
                        src, next_t,
                        adj=adj, degree=degree,
                        max_hops=max_hops, max_paths=1,
                    )
                    if sub_paths and sub_paths[0].edges:
                        best_sub = sub_paths[0]
                        break
                if best_sub is None:
                    ok = False
                    break
                current_path.edges.extend(best_sub.edges)
                current_path.risk_notes.extend(best_sub.risk_notes)
                covered |= self._covered_tables(best_sub, start=next_t)

            if ok:
                current_path.expected_cardinality = self._summarize_cardinality(current_path.edges)
                # 去重 risk_notes 并补充覆盖集说明
                current_path.risk_notes = self._dedup(current_path.risk_notes)
                extended.append(current_path)

        extended.sort(key=lambda p: -self._path_confidence(p))
        return extended[:max_paths]

    # ── 路径搜索内部工具 ────────────────────────────────────────────────────

    def _build_adjacency(self) -> Dict[str, List[Tuple[JoinEdge, str]]]:
        """无向邻接表：每个 table → [(edge, other_table), ...]"""
        adj: Dict[str, List[Tuple[JoinEdge, str]]] = defaultdict(list)
        for e in self._edges:
            adj[e.from_table].append((e, e.to_table))
            adj[e.to_table].append((e, e.from_table))
        return adj

    def _table_degree(self) -> Dict[str, int]:
        d: Dict[str, int] = defaultdict(int)
        for e in self._edges:
            d[e.from_table] += 1
            d[e.to_table] += 1
        return d

    def _bfs_paths_pair(
        self,
        src: str, dst: str,
        *,
        adj: Dict[str, List[Tuple[JoinEdge, str]]],
        degree: Dict[str, int],
        max_hops: int,
        max_paths: int,
    ) -> List[JoinPath]:
        if src == dst:
            return [JoinPath(edges=[], expected_cardinality="1:1", risk_notes=[])]
        if src not in adj or dst not in adj:
            return []

        results: List[JoinPath] = []
        # BFS 队列：(当前表, 已走边列表, 已访问表集)
        queue: deque[Tuple[str, List[JoinEdge], frozenset[str]]] = deque()
        queue.append((src, [], frozenset([src])))

        while queue and len(results) < max_paths * 3:  # 多搜一些再排序截取
            cur, path_edges, visited = queue.popleft()
            if len(path_edges) >= max_hops:
                continue
            for edge, neighbor in adj.get(cur, []):
                if neighbor in visited:
                    continue
                new_edges = path_edges + [edge]
                if neighbor == dst:
                    results.append(JoinPath(
                        edges=new_edges,
                        expected_cardinality=self._summarize_cardinality(new_edges),
                        risk_notes=self._risk_notes(new_edges, degree=degree),
                    ))
                    continue
                if len(new_edges) < max_hops:
                    queue.append((neighbor, new_edges, visited | {neighbor}))

        results.sort(key=lambda p: (-self._path_confidence(p), len(p.edges)))
        return results[:max_paths]

    @staticmethod
    def _summarize_cardinality(edges: List[JoinEdge]) -> JoinCardinality:
        """整条路径的"等效" cardinality（粗略）：
          - 含 N:N → N:N（最危险）
          - 含 1:N 或 N:N 中和 N:1 不一致 → 退化为 N:N
          - 全为 1:1 → 1:1
          - 全为 N:1 → N:1
          - 否则 → 1:N（粗略保守）
        """
        if not edges:
            return "1:1"
        cards = [e.cardinality for e in edges]
        if "N:N" in cards:
            return "N:N"
        unique_cards = set(cards)
        if unique_cards == {"1:1"}:
            return "1:1"
        if unique_cards == {"N:1"}:
            return "N:1"
        if unique_cards == {"1:N"}:
            return "1:N"
        # 1:N 与 N:1 混合 → 视作 N:N（潜在膨胀）
        if "1:N" in unique_cards and "N:1" in unique_cards:
            return "N:N"
        return "N:1" if "N:1" in unique_cards else "1:N"

    @staticmethod
    def _risk_notes(
        edges: List[JoinEdge],
        *,
        degree: Dict[str, int],
    ) -> List[str]:
        notes: List[str] = []
        for e in edges:
            if e.cardinality in ("N:N", "1:N"):
                notes.append(
                    f"{e.from_table}.{e.from_col} -> {e.to_table}.{e.to_col} "
                    f"为 {e.cardinality}，JOIN 后做 SUM/COUNT 可能膨胀，需去重或预聚合"
                )
            if e.confidence < 0.9:
                notes.append(
                    f"{e.from_table}.{e.from_col} -> {e.to_table}.{e.to_col} "
                    f"FK 置信度 {e.confidence:.2f}，建议执行后核验行数"
                )
        # 路径经过 hub
        path_tables = {e.from_table for e in edges} | {e.to_table for e in edges}
        for t in path_tables:
            if degree.get(t, 0) >= _HUB_DEGREE_THRESHOLD:
                notes.append(
                    f"路径经过 hub 表 {t}（关联边数={degree[t]}），跨域时建议先按维度过滤再 JOIN"
                )
        return notes

    @staticmethod
    def _path_confidence(path: JoinPath) -> float:
        """路径整体置信度：连乘各边 confidence；空路径 1.0。"""
        if not path.edges:
            return 1.0
        score = 1.0
        for e in path.edges:
            c = e.confidence if e.confidence > 0 else 0.5
            score *= c
        return score

    @staticmethod
    def _covered_tables(path: JoinPath, *, start: str) -> set[str]:
        out: set[str] = {start}
        for e in path.edges:
            out.add(e.from_table)
            out.add(e.to_table)
        return out

    @staticmethod
    def _dedup(items: Iterable[str]) -> List[str]:
        seen: set[str] = set()
        out: List[str] = []
        for it in items:
            if it not in seen:
                seen.add(it)
                out.append(it)
        return out
