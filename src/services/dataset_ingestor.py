"""通用 CSV 数据集批量导入器 — 阶段零·周期 1 交付物。

设计原则（PRD 第 9 行 / 第 41 行 / 第 342 行 反过拟合约束）：
  - 本模块面向**任意未见过的数仓**，不假设具体数据集名称、表名、字段名、业务域
  - 所有针对数据集的知识必须通过"阶段零：知识库构建"动态获取，不能硬编码
  - 同一份代码在 CloudWork / 电商 / 金融 / 医疗等任意 CSV 数仓上都应正常工作

职责：
  1. 扫描 CSV 目录，逐表用 DuckDB `read_csv_auto` 做类型推断建表
  2. 逐列 profiling：null 占比、唯一值比率、类型、样本
  3. PK 候选识别：null=0 且 unique=1.0 的列
  4. FK 候选识别：基于命名约定 (xxx_id → xxx / dim_xxx / fact_xxx) + 值覆盖率抽样验证
  5. 生成 IngestReport，作为后续知识库四层构建（语义/关系/质量/经验）的输入

显式约束：
  - **严禁读取任何 DATA_DICTIONARY / ground truth 类文件** —— 那是测试 oracle，
    Agent 运行时读到等于"读答案"，丢失自动构建能力的考核意义。
    `DATA_DICTIONARY_FORBIDDEN` 文件名守卫即为此服务，对所有数据集生效。
  - 运行期只用 DuckDB，不走 pandas.read_csv（大表会炸内存）。
  - 不改动 data_engine / agent / router 等现有链路。
"""
from __future__ import annotations

import json
import logging
import re
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional

logger = logging.getLogger(__name__)


# ─────────────────────────────────────────────────────────────────────────────
# 数据结构
# ─────────────────────────────────────────────────────────────────────────────


@dataclass
class ColumnProfile:
    name: str
    dtype: str
    null_pct: float
    unique_pct: float
    distinct_count: int
    sample_values: List[Any] = field(default_factory=list)


@dataclass
class TableProfile:
    table: str
    csv_path: str
    row_count: int
    columns: List[ColumnProfile] = field(default_factory=list)
    pk_candidates: List[str] = field(default_factory=list)
    # 复合 PK 候选（周期 2 末新增）：每项是一组列名，例如
    # [["tenant_id", "snapshot_date"], ["tenant_id", "feature_key"]]
    # 当 pk_candidates 已有单列 PK 时，本字段通常为空（避免冗余）。
    composite_pk_candidates: List[List[str]] = field(default_factory=list)
    load_errors: List[str] = field(default_factory=list)


@dataclass
class FKCandidate:
    from_table: str
    from_col: str
    to_table: str
    to_col: str
    overlap_pct: Optional[float]
    reason: str


@dataclass
class IngestReport:
    db_path: str
    csv_dir: str
    tables: List[TableProfile] = field(default_factory=list)
    fk_candidates: List[FKCandidate] = field(default_factory=list)
    skipped_files: List[Dict[str, str]] = field(default_factory=list)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "db_path": self.db_path,
            "csv_dir": self.csv_dir,
            "table_count": len(self.tables),
            "fk_candidate_count": len(self.fk_candidates),
            "tables": [asdict(t) for t in self.tables],
            "fk_candidates": [asdict(fk) for fk in self.fk_candidates],
            "skipped_files": self.skipped_files,
        }


# ─────────────────────────────────────────────────────────────────────────────
# Ingestor
# ─────────────────────────────────────────────────────────────────────────────


_TABLE_NAME_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")


class DatasetIngestor:
    """CSV → DuckDB 导入 + 全表 profiling + 关联候选识别（数据集无关）。

    典型用法：
        ing = DatasetIngestor(csv_dir="<any-csv-dir>",
                              db_path="data/dataspaces/<space_id>.duckdb")
        report = ing.ingest_all()
        # report.tables / report.fk_candidates 已可消费

    适用范围：CloudWork、电商订单、金融交易、医疗记录等任意 CSV 数仓。
    """

    DATA_DICTIONARY_FORBIDDEN = (
        "DATA_DICTIONARY",
        "data_dictionary",
        "oracle",
        "ground_truth",
        "groundtruth",
    )

    def __init__(
        self,
        csv_dir: str | Path,
        db_path: str | Path,
        *,
        sample_size_for_profile: int = 5,
        fk_overlap_sample: int = 500,
        overwrite_tables: bool = True,
        # 复合 PK 检测参数（周期 2 末新增）
        composite_pk_max_combos: int = 2,            # 默认 2 列；fact_ 表自动扩到 3
        composite_pk_max_combos_fact: int = 3,
        composite_pk_max_columns: int = 12,           # 候选列数上限，超出按 distinct_count 截断
        composite_pk_probe_limit: int = 200_000,      # 抽样行数；表小于此值时全表探测
    ) -> None:
        self.csv_dir = Path(csv_dir).resolve()
        self.db_path = Path(db_path).resolve()
        self.sample_size_for_profile = max(1, int(sample_size_for_profile))
        self.fk_overlap_sample = max(50, int(fk_overlap_sample))
        self.overwrite_tables = overwrite_tables
        self.composite_pk_max_combos = max(2, int(composite_pk_max_combos))
        self.composite_pk_max_combos_fact = max(
            self.composite_pk_max_combos, int(composite_pk_max_combos_fact),
        )
        self.composite_pk_max_columns = max(2, int(composite_pk_max_columns))
        self.composite_pk_probe_limit = max(1000, int(composite_pk_probe_limit))

    # ── 入口 ──────────────────────────────────────────────────────────────────

    def ingest_all(
        self,
        table_name_overrides: Optional[Dict[str, str]] = None,
    ) -> IngestReport:
        """扫描 csv_dir 批量导入 DuckDB。

        table_name_overrides: key 为文件 stem（无扩展名），value 为用户指定的表名。
        有 override 时直接用指定名，没有时走 _csv_to_table_name 默认逻辑。
        """
        if not self.csv_dir.exists() or not self.csv_dir.is_dir():
            raise FileNotFoundError(f"csv_dir 不存在或不是目录: {self.csv_dir}")

        self.db_path.parent.mkdir(parents=True, exist_ok=True)

        import duckdb  # 延迟导入，避免可选依赖缺失时整个模块 import 失败

        _overrides = table_name_overrides or {}
        report = IngestReport(db_path=str(self.db_path), csv_dir=str(self.csv_dir))
        # 支持 CSV / Excel（.xlsx / .xls），按扩展名分发到对应建表方法
        _SUPPORTED_EXTS = {".csv", ".xlsx", ".xls"}
        csv_files = sorted(
            p for p in self.csv_dir.iterdir()
            if p.is_file() and p.suffix.lower() in _SUPPORTED_EXTS
        )

        conn = duckdb.connect(str(self.db_path))
        try:
            # 阶段 1：批量建表 + 单表 profiling
            for csv_path in csv_files:
                self._guard_against_dictionary(csv_path, report)
                if report.skipped_files and report.skipped_files[-1]["path"] == str(csv_path):
                    continue

                table_name = _overrides.get(csv_path.stem) or self._csv_to_table_name(csv_path.stem)
                if not _TABLE_NAME_RE.match(table_name):
                    report.skipped_files.append({
                        "path": str(csv_path),
                        "reason": f"非法表名: {table_name}",
                    })
                    continue

                try:
                    if csv_path.suffix.lower() in (".xlsx", ".xls"):
                        self._create_table_from_excel(conn, table_name, csv_path)
                    else:
                        self._create_table_from_csv(conn, table_name, csv_path)
                except Exception as exc:  # noqa: BLE001
                    logger.warning("[Ingestor] %s 建表失败: %s", csv_path.name, exc)
                    report.skipped_files.append({
                        "path": str(csv_path),
                        "reason": f"建表失败: {exc}",
                    })
                    continue

                profile = self._profile_table(conn, table_name, csv_path)
                # 复合 PK 探测（仅当尚无单列 PK 时执行，避免冗余）
                if not profile.pk_candidates and profile.row_count > 0:
                    try:
                        profile.composite_pk_candidates = (
                            self._detect_composite_pk_candidates(conn, profile)
                        )
                    except Exception as exc:  # noqa: BLE001
                        logger.warning(
                            "[Ingestor] %s composite PK 检测异常: %s",
                            profile.table, exc,
                        )
                report.tables.append(profile)

            # 阶段 2：跨表 FK 候选识别
            report.fk_candidates = self._infer_fk_candidates(conn, report.tables)
        finally:
            conn.close()

        return report

    def ingest_dataframe(
        self,
        df: "pd.DataFrame",
        table_name: str,
        *,
        overwrite: bool = True,
    ) -> IngestReport:
        """把 DataFrame 直接写入 DuckDB 并做 profiling，返回 IngestReport。Sub-C2a。

        无需 csv_dir，直接用 DuckDB 的 Python API 写入。
        """
        import duckdb

        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        report = IngestReport(db_path=str(self.db_path), csv_dir="(dataframe)")

        conn = duckdb.connect(str(self.db_path))
        try:
            if overwrite:
                conn.execute(f'DROP TABLE IF EXISTS "{table_name}"')
            # duckdb 可以直接从 pandas DataFrame 注册
            conn.register("_tmp_df", df)
            conn.execute(f'CREATE TABLE "{table_name}" AS SELECT * FROM _tmp_df')
            conn.unregister("_tmp_df")

            profile = self._profile_table(conn, table_name, self.db_path)
            if not profile.pk_candidates and profile.row_count > 0:
                try:
                    profile.composite_pk_candidates = self._detect_composite_pk_candidates(
                        conn, profile
                    )
                except Exception:  # noqa: BLE001
                    pass
            report.tables.append(profile)
        finally:
            conn.close()

        return report

    # ── 工具函数 ──────────────────────────────────────────────────────────────

    def _guard_against_dictionary(self, csv_path: Path, report: IngestReport) -> None:
        lowered = csv_path.name.lower()
        for banned in self.DATA_DICTIONARY_FORBIDDEN:
            if banned.lower() in lowered:
                msg = f"跳过疑似 ground-truth 文件 (Agent 运行时不得读): {csv_path.name}"
                logger.warning("[Ingestor] %s", msg)
                report.skipped_files.append({"path": str(csv_path), "reason": msg})
                return

    # 自动剥离的临时文件前缀（按顺序尝试，首次命中即止）
    _TEMP_PREFIXES = ("tmp_", "temp_", "test_", "bak_", "backup_")

    @staticmethod
    def _csv_to_table_name(stem: str) -> str:
        """将 CSV 文件名转为合法 DuckDB 表名，自动剥离常见临时前缀。"""
        cleaned = re.sub(r"\W+", "_", stem).strip("_")
        for prefix in DatasetIngestor._TEMP_PREFIXES:
            if cleaned.lower().startswith(prefix) and len(cleaned) > len(prefix):
                cleaned = cleaned[len(prefix):]
                break
        if cleaned and cleaned[0].isdigit():
            cleaned = f"t_{cleaned}"
        return cleaned or "unnamed_table"

    def _create_table_from_csv(self, conn: Any, table_name: str, csv_path: Path) -> None:
        """DuckDB read_csv_auto 类型推断建表，采样取全表以保证类型稳定。"""
        if self.overwrite_tables:
            conn.execute(f'DROP TABLE IF EXISTS "{table_name}"')
        # SAMPLE_SIZE=-1 让 DuckDB 扫描全部行做类型推断 —— 更稳，大小适中时可接受
        conn.execute(
            f'CREATE TABLE "{table_name}" AS '
            "SELECT * FROM read_csv_auto(?, SAMPLE_SIZE=-1, ALL_VARCHAR=FALSE, HEADER=TRUE)",
            [str(csv_path)],
        )

    def _create_table_from_excel(self, conn: Any, table_name: str, xlsx_path: Path) -> None:
        """通过 pandas 读取 Excel（首个 sheet），注册为 DuckDB 表。

        多 sheet 文件目前仅取第一个，与 data_engine.load_data 行为一致。
        .xlsx 依赖 openpyxl，.xls 依赖 xlrd。
        """
        import pandas as pd  # 延迟导入

        if self.overwrite_tables:
            conn.execute(f'DROP TABLE IF EXISTS "{table_name}"')
        df = pd.read_excel(str(xlsx_path))
        conn.register("_tmp_xlsx_df", df)
        try:
            conn.execute(f'CREATE TABLE "{table_name}" AS SELECT * FROM _tmp_xlsx_df')
        finally:
            conn.unregister("_tmp_xlsx_df")

    def _profile_table(self, conn: Any, table: str, csv_path: Path) -> TableProfile:
        """逐列计算 null_pct / unique_pct / 样本值。"""
        row_count = conn.execute(f'SELECT COUNT(*) FROM "{table}"').fetchone()[0] or 0
        info_rows = conn.execute(f'PRAGMA table_info("{table}")').fetchall()

        columns: List[ColumnProfile] = []
        pk_candidates: List[str] = []

        for row in info_rows:
            col_name = row[1]
            col_type = str(row[2])

            if row_count == 0:
                null_pct = 0.0
                unique_pct = 0.0
                distinct_cnt = 0
                samples: List[Any] = []
            else:
                try:
                    stats_q = (
                        f'SELECT COUNT(*) FILTER (WHERE "{col_name}" IS NULL), '
                        f'COUNT(DISTINCT "{col_name}") FROM "{table}"'
                    )
                    null_cnt, distinct_cnt = conn.execute(stats_q).fetchone()
                    null_pct = round((null_cnt or 0) / row_count, 4)
                    unique_pct = round((distinct_cnt or 0) / row_count, 4)
                except Exception as exc:  # noqa: BLE001
                    logger.debug("[Ingestor] %s.%s profile 失败: %s", table, col_name, exc)
                    null_pct = 0.0
                    unique_pct = 0.0
                    distinct_cnt = 0

                try:
                    sample_rows = conn.execute(
                        f'SELECT DISTINCT "{col_name}" FROM "{table}" '
                        f'WHERE "{col_name}" IS NOT NULL LIMIT {self.sample_size_for_profile}'
                    ).fetchall()
                    samples = [r[0] for r in sample_rows]
                except Exception:  # noqa: BLE001
                    samples = []

            columns.append(ColumnProfile(
                name=col_name,
                dtype=col_type,
                null_pct=null_pct,
                unique_pct=unique_pct,
                distinct_count=int(distinct_cnt or 0),
                sample_values=self._safe_values(samples),
            ))

            # PK 候选：0% null + 100% unique + 非浮点型
            if (
                row_count > 0
                and null_pct == 0.0
                and unique_pct == 1.0
                and "DOUBLE" not in col_type.upper()
                and "FLOAT" not in col_type.upper()
            ):
                pk_candidates.append(col_name)

        return TableProfile(
            table=table,
            csv_path=str(csv_path),
            row_count=int(row_count),
            columns=columns,
            pk_candidates=pk_candidates,
        )

    @staticmethod
    def _safe_values(values: List[Any]) -> List[Any]:
        """把 Decimal / datetime / bytes 等转为 JSON 可序列化基础型。"""
        out: List[Any] = []
        for v in values:
            if v is None or isinstance(v, (str, int, float, bool)):
                out.append(v)
            else:
                out.append(str(v))
        return out

    # ── 复合 PK 检测（周期 2 末新增） ─────────────────────────────────────────

    def _detect_composite_pk_candidates(
        self,
        conn: Any,
        profile: TableProfile,
    ) -> List[List[str]]:
        """从 0%null + 非浮点列里枚举组合，COUNT(*)==COUNT(DISTINCT combo) 即为复合 PK。

        - 已是单列 PK 候选的列不参与（避免冗余）
        - max_combos：dim_/普通表 = 2，fact_ 表 = 3
        - 候选列数 > composite_pk_max_columns 时按 distinct_count 降序截断
        - 子集剪枝：发现 (a,b) 后跳过 (a,b,c)
        - 行数 > probe_limit 时对 SAMPLE 子集探测（标注为抽样）
        """
        from itertools import combinations

        cands = [
            c for c in profile.columns
            if c.null_pct == 0.0
            and c.unique_pct < 0.999  # 单列已 unique 不参与
            and "DOUBLE" not in (c.dtype or "").upper()
            and "FLOAT" not in (c.dtype or "").upper()
        ]
        if len(cands) < 2:
            return []

        if len(cands) > self.composite_pk_max_columns:
            cands = sorted(cands, key=lambda c: -c.distinct_count)[: self.composite_pk_max_columns]

        is_fact = profile.table.lower().startswith("fact_")
        max_combos = self.composite_pk_max_combos_fact if is_fact else self.composite_pk_max_combos
        max_combos = min(max_combos, len(cands))

        # 是否需要抽样：如果行数过大，构造 sample 子查询，否则全表探测
        probe_target: str
        if profile.row_count > self.composite_pk_probe_limit:
            probe_target = (
                f'(SELECT * FROM "{profile.table}" '
                f'USING SAMPLE {self.composite_pk_probe_limit} ROWS) sub'
            )
            sampled = True
        else:
            probe_target = f'"{profile.table}"'
            sampled = False

        composite_pks: List[List[str]] = []
        found_keys: List[set[str]] = []  # 已确认的复合 PK，作为子集剪枝依据

        for combo_size in range(2, max_combos + 1):
            for combo in combinations(cands, combo_size):
                col_set = set(c.name for c in combo)
                # 子集剪枝：若已发现的某个 PK 是当前组合子集，跳过
                if any(prev.issubset(col_set) for prev in found_keys):
                    continue
                col_names_sorted = sorted(col_set)
                cols_quoted = ", ".join(f'"{n}"' for n in col_names_sorted)
                # COUNT(*) == COUNT(DISTINCT (col_a, col_b, ...))
                # DuckDB 支持 ROW(...) / 元组语法
                q = (
                    f"SELECT COUNT(*) - COUNT(DISTINCT ({cols_quoted})) "
                    f"FROM {probe_target}"
                )
                try:
                    row = conn.execute(q).fetchone()
                    dup = int(row[0] or 0) if row else 1
                except Exception as exc:  # noqa: BLE001
                    logger.debug(
                        "[Ingestor] composite PK probe %s%s failed: %s",
                        profile.table, col_names_sorted, exc,
                    )
                    continue
                if dup == 0:
                    composite_pks.append(col_names_sorted)
                    found_keys.append(col_set)

        if sampled and composite_pks:
            logger.info(
                "[Ingestor] %s composite PK 走抽样 %d 行确认 %d 条候选",
                profile.table, self.composite_pk_probe_limit, len(composite_pks),
            )
        return composite_pks

    # ── FK 候选识别 ──────────────────────────────────────────────────────────

    def _infer_fk_candidates(
        self,
        conn: Any,
        tables: List[TableProfile],
    ) -> List[FKCandidate]:
        """命名约定优先，辅以值域重叠抽样验证。

        规则：
        - 子表列 xxx_id (非主键本身时) 尝试匹配父表 xxx / dim_xxx / fact_xxx
        - 命中后抽样 <=N 个非空子值，查子集是否出现在父表主键候选中
        - overlap_pct 记录在结果中，高置信度留给后续知识库层消费
        """
        # table → pk_candidates 映射（只用 distinct_count > 0 的 PK）
        pk_map: Dict[str, List[str]] = {t.table: list(t.pk_candidates) for t in tables}
        table_set = set(pk_map.keys())

        results: List[FKCandidate] = []
        for t in tables:
            for col in t.columns:
                cand_parents = self._guess_parent_tables(col.name, t.table, table_set)
                for parent in cand_parents:
                    parent_pks = pk_map.get(parent) or []
                    if not parent_pks:
                        continue
                    parent_pk = self._pick_parent_pk(col.name, parent_pks)
                    overlap = self._overlap_pct(conn, t.table, col.name, parent, parent_pk)
                    results.append(FKCandidate(
                        from_table=t.table,
                        from_col=col.name,
                        to_table=parent,
                        to_col=parent_pk,
                        overlap_pct=overlap,
                        reason="name_pattern_xxx_id",
                    ))
                    break  # 一个子列只匹配一个最可能的父表
        return results

    @staticmethod
    def _guess_parent_tables(col_name: str, self_table: str, universe: set[str]) -> List[str]:
        """从列名猜测可能的父表，不包含自己。"""
        lower = col_name.lower()
        if not lower.endswith("_id") or lower == "id":
            return []
        stem = lower[:-3]  # 去掉 _id 后缀
        if not stem:
            return []
        candidates: List[str] = []
        for pattern in (stem, f"dim_{stem}", f"fact_{stem}", f"{stem}s", f"dim_{stem}s"):
            if pattern in universe and pattern != self_table:
                candidates.append(pattern)
        # 还没命中时，做不区分大小写的宽松匹配
        if not candidates:
            lower_universe = {u.lower(): u for u in universe}
            for pattern in (stem, f"dim_{stem}", f"fact_{stem}"):
                if pattern in lower_universe and lower_universe[pattern] != self_table:
                    candidates.append(lower_universe[pattern])
        return candidates

    @staticmethod
    def _pick_parent_pk(child_col: str, parent_pks: List[str]) -> str:
        """优先选名字与子列相近的父列 PK；否则取第一个。"""
        lower = child_col.lower()
        for pk in parent_pks:
            if pk.lower() == lower:
                return pk
        for pk in parent_pks:
            if pk.lower() == "id":
                return pk
        return parent_pks[0]

    def _overlap_pct(
        self,
        conn: Any,
        child_table: str,
        child_col: str,
        parent_table: str,
        parent_col: str,
    ) -> Optional[float]:
        """子列抽样值中，有多少在父列出现。"""
        try:
            q = (
                'WITH child_sample AS ('
                f'  SELECT DISTINCT "{child_col}" AS val '
                f'  FROM "{child_table}" WHERE "{child_col}" IS NOT NULL '
                f'  LIMIT {self.fk_overlap_sample}'
                ') '
                'SELECT COUNT(*) AS total, '
                f'       COUNT(*) FILTER (WHERE val IN (SELECT "{parent_col}" FROM "{parent_table}")) AS matched '
                'FROM child_sample'
            )
            total, matched = conn.execute(q).fetchone()
            if total and total > 0:
                return round((matched or 0) / total, 4)
        except Exception as exc:  # noqa: BLE001
            logger.debug(
                "[Ingestor] overlap %s.%s → %s.%s 失败: %s",
                child_table, child_col, parent_table, parent_col, exc,
            )
        return None


# ─────────────────────────────────────────────────────────────────────────────
# 辅助：导出 JSON
# ─────────────────────────────────────────────────────────────────────────────


def write_report_json(report: IngestReport, out_path: str | Path) -> Path:
    out = Path(out_path)
    out.parent.mkdir(parents=True, exist_ok=True)
    with out.open("w", encoding="utf-8") as f:
        json.dump(report.to_dict(), f, ensure_ascii=False, indent=2, default=str)
    return out
