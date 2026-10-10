"""Bridge a completed DatasetIngestor report into Warehouse Build metadata.

The bridge validates the report against the local DuckDB file instead of
silently inferring a replacement profile.  Only bounded structural metadata is
copied into ``SourceProfile``; CSV paths and sampled source values remain at the
ingestion boundary.
"""

from __future__ import annotations

import hashlib
import json
import math
from pathlib import Path
from typing import Any

from src.services.dataset_ingestor import ColumnProfile, FKCandidate, IngestReport, TableProfile

from .warehouse_build import PlanValidationError, SourceProfile


_FINGERPRINT_CHUNK_BYTES = 1024 * 1024
_MAX_TABLES = 256
_MAX_COLUMNS_PER_TABLE = 512
_MAX_RELATIONSHIPS = 2048
_MAX_SCHEMA_BYTES = 48 * 1024
_SCHEMA_VERSION = 1


class SourceProfileValidationError(PlanValidationError):
    """An ingest report cannot safely describe its claimed DuckDB source."""


def source_profile_from_ingest_report(
    source_id: str,
    report: IngestReport,
) -> SourceProfile:
    """Create a verified local-DuckDB source profile from an ingest report.

    The DuckDB file must remain unchanged while its catalog and bytes are read.
    Missing or stale report data is rejected so an approval cannot accidentally
    bind to a profile inferred from a different source revision.
    """

    if not isinstance(report, IngestReport):
        raise TypeError("report must be an IngestReport")

    source_path = _resolve_source_path(report.db_path)
    before = _file_stamp(source_path)
    catalog = _read_catalog(source_path)
    schema = _validated_schema(report, catalog, source_path)
    fingerprint = _stream_sha256(source_path)
    after = _file_stamp(source_path)
    if before != after:
        raise SourceProfileValidationError(
            "source DuckDB changed while its onboarding profile was created"
        )

    return SourceProfile(
        source_id=source_id,
        source_kind="local_duckdb",
        location=str(source_path),
        fingerprint=fingerprint,
        schema=schema,
    )


def _resolve_source_path(value: object) -> Path:
    if not isinstance(value, str) or not value.strip():
        raise SourceProfileValidationError("ingest report db_path must be non-empty text")
    raw_path = Path(value)
    if not raw_path.is_absolute():
        raise SourceProfileValidationError("ingest report db_path must be absolute")
    try:
        source_path = raw_path.resolve(strict=True)
    except (FileNotFoundError, OSError) as error:
        raise SourceProfileValidationError("source DuckDB file does not exist") from error
    if source_path.suffix.lower() != ".duckdb" or not source_path.is_file():
        raise SourceProfileValidationError("source must be an existing .duckdb file")
    return source_path


def _file_stamp(path: Path) -> tuple[int, int, int, int]:
    try:
        stat = path.stat()
    except OSError as error:
        raise SourceProfileValidationError("source DuckDB metadata could not be read") from error
    return (stat.st_dev, stat.st_ino, stat.st_size, stat.st_mtime_ns)


def _stream_sha256(path: Path) -> str:
    digest = hashlib.sha256()
    try:
        with path.open("rb") as handle:
            while chunk := handle.read(_FINGERPRINT_CHUNK_BYTES):
                digest.update(chunk)
    except OSError as error:
        raise SourceProfileValidationError("source DuckDB could not be fingerprinted") from error
    return digest.hexdigest()


def _read_catalog(path: Path) -> dict[str, tuple[tuple[str, str], ...]]:
    import duckdb

    try:
        connection = duckdb.connect(str(path), read_only=True)
        try:
            rows = connection.execute(
                """
                SELECT table_name, column_name, data_type
                FROM information_schema.columns
                WHERE table_schema = 'main'
                ORDER BY table_name, ordinal_position
                """
            ).fetchall()
        finally:
            connection.close()
    except Exception as error:
        raise SourceProfileValidationError(
            "source DuckDB catalog could not be read in read-only mode"
        ) from error

    catalog: dict[str, list[tuple[str, str]]] = {}
    for table_name, column_name, data_type in rows:
        catalog.setdefault(str(table_name), []).append((str(column_name), str(data_type)))
    return {name: tuple(columns) for name, columns in catalog.items()}


def _validated_schema(
    report: IngestReport,
    catalog: dict[str, tuple[tuple[str, str], ...]],
    source_path: Path,
) -> dict[str, Any]:
    if not isinstance(report.tables, list) or not report.tables:
        raise SourceProfileValidationError("ingest report must contain at least one profiled table")
    if len(report.tables) > _MAX_TABLES:
        raise SourceProfileValidationError("ingest report contains too many tables")
    if not all(isinstance(table, TableProfile) for table in report.tables):
        raise SourceProfileValidationError("ingest report tables must be TableProfile values")

    report_names = [table.table for table in report.tables]
    if len(report_names) != len(set(report_names)):
        raise SourceProfileValidationError("ingest report contains duplicate table names")
    if set(report_names) != set(catalog):
        raise SourceProfileValidationError("ingest report tables do not match the DuckDB catalog")

    tables = [
        _validated_table(table, catalog[table.table], source_path)
        for table in sorted(report.tables, key=lambda item: item.table)
    ]
    relationships = _validated_relationships(report.fk_candidates, report.tables)
    if not isinstance(report.skipped_files, list):
        raise SourceProfileValidationError("ingest report skipped_files must be a list")

    schema: dict[str, Any] = {
        "schema_version": _SCHEMA_VERSION,
        "table_count": len(tables),
        "skipped_file_count": len(report.skipped_files),
        "tables": tables,
        "relationships": relationships,
    }
    try:
        encoded = json.dumps(
            schema,
            sort_keys=True,
            separators=(",", ":"),
            ensure_ascii=True,
            allow_nan=False,
        ).encode("utf-8")
    except (TypeError, ValueError) as error:
        raise SourceProfileValidationError("ingest report contains invalid profile values") from error
    if len(encoded) > _MAX_SCHEMA_BYTES:
        raise SourceProfileValidationError("ingest report schema exceeds the onboarding metadata limit")
    return schema


def _validated_table(
    table: TableProfile,
    catalog_columns: tuple[tuple[str, str], ...],
    source_path: Path,
) -> dict[str, Any]:
    if not isinstance(table.table, str) or not table.table:
        raise SourceProfileValidationError("profiled table name must be non-empty text")
    if not isinstance(table.columns, list) or not table.columns:
        raise SourceProfileValidationError(f"table {table.table} has no profiled columns")
    if len(table.columns) > _MAX_COLUMNS_PER_TABLE:
        raise SourceProfileValidationError(f"table {table.table} contains too many columns")
    if not all(isinstance(column, ColumnProfile) for column in table.columns):
        raise SourceProfileValidationError(f"table {table.table} has invalid column profiles")

    report_columns = tuple((column.name, column.dtype) for column in table.columns)
    if report_columns != catalog_columns:
        raise SourceProfileValidationError(
            f"table {table.table} columns do not match the DuckDB catalog"
        )
    if type(table.row_count) is not int or table.row_count < 0:
        raise SourceProfileValidationError(f"table {table.table} has an invalid row count")
    actual_row_count = _read_row_count(source_path, table.table)
    if actual_row_count != table.row_count:
        raise SourceProfileValidationError(
            f"table {table.table} row count does not match the DuckDB source"
        )

    known_columns = {column.name for column in table.columns}
    _validate_key_candidates(table, known_columns)
    columns = []
    for column in table.columns:
        if not isinstance(column.name, str) or not column.name:
            raise SourceProfileValidationError(f"table {table.table} has an invalid column name")
        if not isinstance(column.dtype, str) or not column.dtype:
            raise SourceProfileValidationError(f"column {table.table}.{column.name} has no type")
        if not _finite_fraction(column.null_pct) or not _finite_fraction(column.unique_pct):
            raise SourceProfileValidationError(
                f"column {table.table}.{column.name} has an invalid profile ratio"
            )
        if type(column.distinct_count) is not int or column.distinct_count < 0:
            raise SourceProfileValidationError(
                f"column {table.table}.{column.name} has an invalid distinct count"
            )
        columns.append(
            {
                "name": column.name,
                "type": column.dtype,
                "null_pct": column.null_pct,
                "unique_pct": column.unique_pct,
                "distinct_count": column.distinct_count,
            }
        )

    return {
        "name": table.table,
        "row_count": table.row_count,
        "columns": columns,
        "primary_key_candidates": list(table.pk_candidates),
        "composite_primary_key_candidates": [
            list(candidate) for candidate in table.composite_pk_candidates
        ],
        "load_error_count": len(table.load_errors),
    }


def _read_row_count(path: Path, table_name: str) -> int:
    import duckdb

    escaped_name = table_name.replace('"', '""')
    try:
        connection = duckdb.connect(str(path), read_only=True)
        try:
            row = connection.execute(f'SELECT COUNT(*) FROM "{escaped_name}"').fetchone()
        finally:
            connection.close()
    except Exception as error:
        raise SourceProfileValidationError(
            f"table {table_name} row count could not be verified"
        ) from error
    if row is None:
        raise SourceProfileValidationError(f"table {table_name} row count is unavailable")
    return int(row[0])


def _validate_key_candidates(table: TableProfile, known_columns: set[str]) -> None:
    if not isinstance(table.pk_candidates, list) or any(
        not isinstance(column, str) or column not in known_columns
        for column in table.pk_candidates
    ):
        raise SourceProfileValidationError(f"table {table.table} has invalid primary key candidates")
    if not isinstance(table.composite_pk_candidates, list) or any(
        not isinstance(candidate, list)
        or not candidate
        or any(not isinstance(column, str) or column not in known_columns for column in candidate)
        for candidate in table.composite_pk_candidates
    ):
        raise SourceProfileValidationError(
            f"table {table.table} has invalid composite primary key candidates"
        )


def _validated_relationships(
    relationships: object,
    tables: list[TableProfile],
) -> list[dict[str, Any]]:
    if not isinstance(relationships, list) or not all(
        isinstance(item, FKCandidate) for item in relationships
    ):
        raise SourceProfileValidationError("ingest report relationships must be FKCandidate values")
    if len(relationships) > _MAX_RELATIONSHIPS:
        raise SourceProfileValidationError("ingest report contains too many relationships")

    columns_by_table = {
        table.table: {column.name for column in table.columns}
        for table in tables
    }
    result = []
    for relationship in relationships:
        if (
            relationship.from_table not in columns_by_table
            or relationship.to_table not in columns_by_table
            or relationship.from_col not in columns_by_table[relationship.from_table]
            or relationship.to_col not in columns_by_table[relationship.to_table]
        ):
            raise SourceProfileValidationError("ingest report contains an invalid relationship")
        if relationship.overlap_pct is not None and not _finite_fraction(
            relationship.overlap_pct
        ):
            raise SourceProfileValidationError("relationship overlap_pct must be between zero and one")
        if not isinstance(relationship.reason, str) or not relationship.reason:
            raise SourceProfileValidationError("relationship reason must be non-empty text")
        result.append(
            {
                "from_table": relationship.from_table,
                "from_column": relationship.from_col,
                "to_table": relationship.to_table,
                "to_column": relationship.to_col,
                "overlap_pct": relationship.overlap_pct,
                "reason": relationship.reason,
            }
        )
    return sorted(
        result,
        key=lambda item: (
            item["from_table"],
            item["from_column"],
            item["to_table"],
            item["to_column"],
        ),
    )


def _finite_fraction(value: object) -> bool:
    return (
        type(value) in {int, float}
        and math.isfinite(float(value))
        and 0.0 <= float(value) <= 1.0
    )


__all__ = ["SourceProfileValidationError", "source_profile_from_ingest_report"]
