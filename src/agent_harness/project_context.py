"""Bounded assembly of caller-authorized project metadata for Harness runs.

The assembler is deliberately disconnected from DataSpace discovery and process
configuration.  Callers must resolve authorization first and pass the metadata
that belongs to that project, either directly or through an injected provider.
"""

from __future__ import annotations

import hashlib
import json
import math
import re
from dataclasses import dataclass, field
from types import MappingProxyType
from typing import Mapping, Protocol, Sequence

from .context import ContextBlock, ContextLayer, ContextSnapshot


_CATEGORIES = (
    "catalog",
    "schema",
    "relations",
    "quality",
    "metrics",
    "business_instructions",
)
_DEFAULT_SOURCES = {
    "catalog": "caller:catalog",
    "schema": "caller:schema",
    "relations": "caller:relations",
    "quality": "caller:quality",
    "metrics": "caller:metrics",
    "business_instructions": "caller:business_instructions",
}
_SOURCE_LABEL = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.:-]{0,127}$")
_WORD = re.compile(r"[\w]+", re.UNICODE)
_PATH_OR_DSN = re.compile(
    r"(?:[A-Za-z]:[\\/]|\\\\[^\\\s]+\\|file://|"
    r"(?:^|\s)/(?:[^/\s]+/)+[^\s]*|"
    r"(?:postgres(?:ql)?|mysql|duckdb|sqlite)://[^\s]+)",
    re.IGNORECASE,
)
_SECRET_ASSIGNMENT = re.compile(
    r"(?:\b(?:api[_ -]?key|token|password|passwd|pwd|secret|authorization|credential)\b"
    r"\s*(?:=|:|\bis\b)\s*\S+|\bbearer\s+\S+)",
    re.IGNORECASE,
)
_DB_CONFIG_ASSIGNMENT = re.compile(
    r"\b(?:host|port|database|username|user|dsn|connection[_ ]?string)\b\s*(?:=|:)\s*\S+",
    re.IGNORECASE,
)
_SECRET_KEYS = {
    "access_token",
    "apikey",
    "api_key",
    "authorization",
    "client_secret",
    "connection_string",
    "credential",
    "credentials",
    "dsn",
    "password",
    "passwd",
    "private_key",
    "pwd",
    "refresh_token",
    "secret",
    "token",
}
_DB_CONFIG_KEYS = {
    "connection_url",
    "database",
    "db_config",
    "db_path",
    "file",
    "filepath",
    "host",
    "port",
    "username",
    "user",
}
_INPUT_SCAN_MULTIPLIER = 4


@dataclass(frozen=True, slots=True)
class ProjectContextInputs:
    """Explicit metadata payload returned by a provider boundary."""

    project_id: str
    catalog: tuple[str, ...] = ()
    schema: tuple[Mapping[str, object], ...] = ()
    relations: tuple[Mapping[str, object], ...] = ()
    quality: tuple[Mapping[str, object], ...] = ()
    metrics: tuple[Mapping[str, object], ...] = ()
    business_instructions: tuple[str | Mapping[str, object], ...] = ()
    source_provenance: Mapping[str, str] = field(default_factory=dict)

    def __post_init__(self) -> None:
        if not isinstance(self.project_id, str) or not self.project_id.strip():
            raise ValueError("project context provider project_id must be non-empty text")
        for name in _CATEGORIES:
            value = getattr(self, name)
            if type(value) is not tuple:
                raise TypeError(f"project context {name} must be a tuple")
        if not isinstance(self.source_provenance, Mapping):
            raise TypeError("project context source_provenance must be a mapping")
        object.__setattr__(
            self,
            "source_provenance",
            MappingProxyType(dict(self.source_provenance)),
        )


class ProjectContextProvider(Protocol):
    """Authorization-preserving boundary for loading already selected metadata."""

    def load(
        self,
        *,
        authorized_project_id: str,
        objective: str,
    ) -> ProjectContextInputs: ...


class ProjectContextAssembler:
    """Build a deterministic, bounded ``ContextSnapshot`` from safe metadata."""

    def __init__(
        self,
        *,
        max_tables: int = 24,
        max_columns_per_table: int = 48,
        max_relations: int = 48,
        max_quality_issues: int = 48,
        max_metrics: int = 32,
        max_business_instructions: int = 16,
        max_text_chars: int = 512,
        max_block_bytes: int = 12_288,
    ) -> None:
        limits = {
            "max_tables": max_tables,
            "max_columns_per_table": max_columns_per_table,
            "max_relations": max_relations,
            "max_quality_issues": max_quality_issues,
            "max_metrics": max_metrics,
            "max_business_instructions": max_business_instructions,
            "max_text_chars": max_text_chars,
            "max_block_bytes": max_block_bytes,
        }
        if any(type(value) is not int or value < 1 for value in limits.values()):
            raise ValueError("project context limits must be positive integers")
        self._limits = MappingProxyType(limits)

    def build(
        self,
        *,
        authorized_project_id: str,
        objective: str,
        catalog: Sequence[str] = (),
        schema: Sequence[Mapping[str, object]] = (),
        relations: Sequence[Mapping[str, object]] = (),
        quality: Sequence[Mapping[str, object]] = (),
        metrics: Sequence[Mapping[str, object]] = (),
        business_instructions: Sequence[str | Mapping[str, object]] = (),
        source_provenance: Mapping[str, str] | None = None,
        provider: ProjectContextProvider | None = None,
        policy_version: str = "read-only-v1",
        tool_manifest_version: str = "catalog-read-sql-v1",
    ) -> ContextSnapshot:
        """Assemble only the metadata explicitly supplied for an authorized project.

        ``provider`` is mutually exclusive with direct payloads.  The provider is
        injected by the caller; this module never reads environment variables,
        searches DataSpaces, or opens database/file paths.
        """

        project_id = self._required_text(authorized_project_id, "authorized_project_id", 200)
        self._reject_sensitive_text(project_id, "authorized_project_id")
        objective_text = self._required_text(objective, "objective", 4_096)
        policy = self._required_text(policy_version, "policy_version", 200)
        tool_manifest = self._required_text(
            tool_manifest_version,
            "tool_manifest_version",
            200,
        )
        direct_values = (
            catalog,
            schema,
            relations,
            quality,
            metrics,
            business_instructions,
        )
        if provider is not None:
            if any(len(value) for value in direct_values) or source_provenance:
                raise ValueError("provider cannot be combined with direct project context inputs")
            loaded = provider.load(
                authorized_project_id=project_id,
                objective=objective_text,
            )
            if not isinstance(loaded, ProjectContextInputs):
                raise TypeError("project context provider must return ProjectContextInputs")
            if loaded.project_id.strip() != project_id:
                raise PermissionError("project context provider returned a different project")
            catalog = loaded.catalog
            schema = loaded.schema
            relations = loaded.relations
            quality = loaded.quality
            metrics = loaded.metrics
            business_instructions = loaded.business_instructions
            source_provenance = loaded.source_provenance

        sources = self._sources(source_provenance)
        catalog_input, catalog_scan = self._bounded_input(
            catalog,
            "catalog",
            self._limits["max_tables"] * _INPUT_SCAN_MULTIPLIER,
        )
        schema_input, schema_scan = self._bounded_input(
            schema,
            "schema",
            self._limits["max_tables"] * _INPUT_SCAN_MULTIPLIER,
        )
        relation_input, relation_scan = self._bounded_input(
            relations,
            "relations",
            self._limits["max_relations"] * _INPUT_SCAN_MULTIPLIER,
        )
        quality_input, quality_scan = self._bounded_input(
            quality,
            "quality",
            self._limits["max_quality_issues"] * _INPUT_SCAN_MULTIPLIER,
        )
        metric_input, metric_scan = self._bounded_input(
            metrics,
            "metrics",
            self._limits["max_metrics"] * _INPUT_SCAN_MULTIPLIER,
        )
        instruction_input, instruction_scan = self._bounded_input(
            business_instructions,
            "business_instructions",
            self._limits["max_business_instructions"] * _INPUT_SCAN_MULTIPLIER,
        )

        catalog_names = self._catalog(catalog_input)
        schema_records = [self._schema_table(item, objective_text) for item in schema_input]
        schema_names = [str(item["table"]) for item in schema_records]
        if len(schema_names) != len(set(schema_names)):
            raise ValueError("schema table names must be unique")
        schema_by_name = {str(item["table"]): item for item in schema_records}
        all_table_names = sorted(set(catalog_names).union(schema_by_name), key=str.casefold)
        ranked_tables = self._ranked_table_names(
            all_table_names,
            schema_by_name,
            objective_text,
        )
        selected_names = ranked_tables[: self._limits["max_tables"]]
        selected_set = set(selected_names)

        blocks: list[ContextBlock] = []
        catalog_block_names = list(selected_names)
        catalog_payload = {
            "classification": "metadata_only",
            "tables": catalog_block_names,
            "table_count": len(all_table_names),
            "omitted_table_count": max(0, len(all_table_names) - len(selected_names)),
            "truncated": len(selected_names) < len(all_table_names),
        }
        while catalog_block_names and self._payload_size(catalog_payload) > self._limits["max_block_bytes"]:
            catalog_block_names.pop()
            catalog_payload["omitted_table_count"] = len(all_table_names) - len(catalog_block_names)
            catalog_payload["truncated"] = True
        if self._payload_size(catalog_payload) > self._limits["max_block_bytes"]:
            raise ValueError("catalog metadata cannot fit max_block_bytes")
        blocks.append(
            self._block(
                order="10",
                kind="catalog",
                payload=catalog_payload,
                source=sources["catalog"],
                reason="bounded catalog ordered by objective relevance and table name",
                trusted=False,
            )
        )

        described_count = 0
        omitted_columns = 0
        for rank, table_name in enumerate(selected_names):
            record = schema_by_name.get(table_name)
            if record is None:
                continue
            described_count += 1
            bounded_record, extra_omitted = self._bounded_schema_record(record)
            omitted_columns += extra_omitted
            blocks.append(
                self._block(
                    order=f"20-{rank:03d}",
                    kind="schema",
                    payload=bounded_record,
                    source=sources["schema"],
                    reason=(
                        f"schema for objective-ranked table {rank + 1}; "
                        "sample rows and non-allowlisted fields omitted"
                    ),
                    trusted=False,
                    tags=("table",),
                )
            )

        relation_records = [self._relation(item) for item in relation_input]
        relation_records.sort(
            key=lambda item: (
                -self._record_relevance(item, objective_text, selected_set),
                self._canonical(item),
            )
        )
        quality_records = [self._quality(item) for item in quality_input]
        quality_records.sort(
            key=lambda item: (
                -self._record_relevance(item, objective_text, selected_set),
                self._canonical(item),
            )
        )
        metric_records = [self._metric(item) for item in metric_input]
        metric_records.sort(
            key=lambda item: (
                -self._record_relevance(item, objective_text, selected_set),
                self._canonical(item),
            )
        )
        instruction_records = [self._instruction(item) for item in instruction_input]
        instruction_records.sort(
            key=lambda item: (-self._record_relevance(item, objective_text, selected_set), self._canonical(item))
        )

        category_specs = (
            ("relations", "30", relation_records, self._limits["max_relations"], relation_scan),
            ("quality", "40", quality_records, self._limits["max_quality_issues"], quality_scan),
            ("metrics", "50", metric_records, self._limits["max_metrics"], metric_scan),
            (
                "business_instructions",
                "60",
                instruction_records,
                self._limits["max_business_instructions"],
                instruction_scan,
            ),
        )
        category_counts: dict[str, Mapping[str, object]] = {}
        for kind, order, records, maximum, scan in category_specs:
            payload, counts = self._bounded_records(records, maximum, scan)
            category_counts[kind] = counts
            if records:
                blocks.append(
                    self._block(
                        order=order,
                        kind=kind,
                        payload=payload,
                        source=sources[kind],
                        reason=f"bounded {kind} metadata ordered by objective/table relevance",
                        trusted=False,
                    )
                )

        manifest_payload = {
            "classification": "metadata_only",
            "policy": {
                "allowlisted_fields_only": True,
                "raw_credentials": "rejected",
                "database_configuration": "forbidden_keys_and_assignments_rejected",
                "file_paths": "rejected",
                "row_samples": "known_sample_fields_omitted",
                "free_text_secrets": "obvious_assignments_rejected_only",
                "long_text": "truncated_with_inline_marker",
                "pii_scrub": "not_claimed",
            },
            "bounds": dict(self._limits),
            "selection": {
                "tables": {
                    "candidate_count_after_input_bound": len(all_table_names),
                    "included": len(selected_names),
                    "described": described_count,
                    "omitted": max(0, len(all_table_names) - len(selected_names)),
                    "omitted_columns": omitted_columns,
                    "catalog_scan": catalog_scan,
                    "schema_scan": schema_scan,
                },
                **category_counts,
            },
        }
        blocks.insert(
            0,
            self._block(
                order="00",
                kind="assembly_manifest",
                payload=manifest_payload,
                source="project_context_assembler",
                reason="records data classification, bounds, truncation, and omission",
                trusted=True,
            ),
        )

        revision_payload = {
            "project_id": project_id,
            "policy_version": policy,
            "tool_manifest_version": tool_manifest,
            "blocks": [
                {
                    "content": block.content,
                    "source": block.source,
                    "trusted": block.trusted,
                    "tags": block.tags,
                }
                for block in blocks
            ],
        }
        project_revision = self._digest(revision_payload)
        return ContextSnapshot(
            snapshot_id=f"project-context-{project_revision[:24]}",
            project_id=project_id,
            project_revision=f"sha256:{project_revision}",
            policy_version=policy,
            tool_manifest_version=tool_manifest,
            blocks=tuple(blocks),
        )

    def _sources(self, supplied: Mapping[str, str] | None) -> Mapping[str, str]:
        if supplied is not None and not isinstance(supplied, Mapping):
            raise TypeError("source_provenance must be a mapping")
        result = dict(_DEFAULT_SOURCES)
        for category, source in dict(supplied or {}).items():
            if category not in _CATEGORIES:
                raise ValueError(f"unknown project context provenance category: {category}")
            if not isinstance(source, str) or not _SOURCE_LABEL.fullmatch(source.strip()):
                raise ValueError(f"source provenance for {category} must be a non-path label")
            result[category] = source.strip()
        return MappingProxyType(result)

    def _bounded_input(
        self,
        value: object,
        label: str,
        maximum: int,
    ) -> tuple[list[object], dict[str, object]]:
        self._require_sequence(value, label)
        total = len(value)
        inspected = min(total, maximum)
        return list(value[:inspected]), {
            "input": total,
            "inspected": inspected,
            "input_omitted": total - inspected,
            "input_truncated": total > inspected,
        }

    def _catalog(self, value: Sequence[object]) -> list[str]:
        self._require_sequence(value, "catalog")
        names = {self._identifier(item, "catalog table") for item in value}
        return sorted(names, key=str.casefold)

    def _schema_table(
        self,
        raw: Mapping[str, object],
        objective: str,
    ) -> dict[str, object]:
        item = self._mapping(raw, "schema table")
        self._reject_forbidden_keys(item, "schema table")
        table = self._identifier(item.get("table", item.get("name")), "schema table name")
        raw_columns = item.get("columns", ())
        column_input, column_scan = self._bounded_input(
            raw_columns,
            f"schema columns for {table}",
            self._limits["max_columns_per_table"] * _INPUT_SCAN_MULTIPLIER,
        )
        columns = [self._schema_column(column, table) for column in column_input]
        column_names = [str(column["name"]) for column in columns]
        if len(column_names) != len(set(column_names)):
            raise ValueError(f"schema column names for {table} must be unique")
        columns.sort(
            key=lambda column: (
                -self._record_relevance(column, objective, {table}),
                str(column["name"]).casefold(),
                self._canonical(column),
            )
        )
        record: dict[str, object] = {
            "table": table,
            "columns": columns,
            "_column_scan": column_scan,
        }
        self._copy_text(item, record, "business_meaning")
        self._copy_text(item, record, "grain")
        self._copy_text(item, record, "update_frequency")
        self._copy_identifiers(item, record, "primary_keys")
        self._copy_identifiers(item, record, "business_keys")
        self._copy_number(item, record, "row_count")
        self._copy_number(item, record, "source_confidence")
        return record

    def _schema_column(self, raw: object, table: str) -> dict[str, object]:
        item = self._mapping(raw, f"column in {table}")
        self._reject_forbidden_keys(item, f"column in {table}")
        record: dict[str, object] = {
            "name": self._identifier(item.get("name"), f"column name in {table}"),
        }
        dtype = item.get("type", item.get("dtype"))
        if dtype is not None:
            record["type"] = self._safe_text(dtype, f"column type in {table}")
        self._copy_bool(item, record, "nullable")
        if "is_primary" in item:
            self._copy_bool(item, record, "is_primary")
        elif "is_primary_candidate" in item:
            record["is_primary"] = self._boolean(
                item["is_primary_candidate"],
                f"is_primary_candidate in {table}",
            )
        self._copy_bool(item, record, "is_foreign_key_candidate")
        self._copy_text(item, record, "business_meaning")
        return record

    def _relation(self, raw: Mapping[str, object]) -> dict[str, object]:
        item = self._mapping(raw, "relation")
        self._reject_forbidden_keys(item, "relation")
        record = {
            key: self._identifier(item.get(key), f"relation {key}")
            for key in ("from_table", "from_col", "to_table", "to_col")
        }
        for key in ("cardinality", "kind"):
            self._copy_text(item, record, key)
        self._copy_number(item, record, "confidence")
        return record

    def _quality(self, raw: Mapping[str, object]) -> dict[str, object]:
        item = self._mapping(raw, "quality issue")
        self._reject_forbidden_keys(item, "quality issue")
        record: dict[str, object] = {
            "table": self._identifier(item.get("table"), "quality table"),
            "kind": self._safe_text(item.get("kind"), "quality kind"),
            "severity": self._safe_text(item.get("severity"), "quality severity"),
        }
        if item.get("column") is not None:
            record["column"] = self._identifier(item["column"], "quality column")
        for key in ("description", "suggested_action"):
            self._copy_text(item, record, key)
        metric = item.get("metric")
        if metric is not None:
            metric_map = self._mapping(metric, "quality metric")
            self._reject_forbidden_keys(metric_map, "quality metric")
            record["metric"] = {
                self._identifier(key, "quality metric name"): value
                for key, value in sorted(metric_map.items(), key=lambda pair: str(pair[0]))
                if isinstance(value, (int, float, bool)) or value is None
            }
        return record

    def _metric(self, raw: Mapping[str, object]) -> dict[str, object]:
        item = self._mapping(raw, "metric definition")
        self._reject_forbidden_keys(item, "metric definition")
        record: dict[str, object] = {
            "name": self._identifier(item.get("name"), "metric name"),
        }
        for key in ("description", "expression", "formula", "grain", "unit"):
            self._copy_text(item, record, key)
        for key in ("dimensions", "source_tables"):
            self._copy_identifiers(item, record, key)
        filters = item.get("filters")
        if filters is not None:
            filter_map = self._mapping(filters, "metric filters")
            self._reject_forbidden_keys(filter_map, "metric filters")
            record["filters"] = {
                self._identifier(key, "metric filter name"): self._safe_text(
                    value,
                    "metric filter metadata",
                )
                for key, value in sorted(filter_map.items(), key=lambda pair: str(pair[0]))
            }
        return record

    def _instruction(self, raw: str | Mapping[str, object]) -> dict[str, object]:
        if isinstance(raw, str):
            return {"instruction": self._safe_text(raw, "business instruction")}
        item = self._mapping(raw, "business instruction")
        self._reject_forbidden_keys(item, "business instruction")
        instruction = item.get("instruction", item.get("text"))
        record: dict[str, object] = {
            "instruction": self._safe_text(instruction, "business instruction"),
        }
        for key in ("scope", "owner", "status"):
            self._copy_text(item, record, key)
        return record

    def _bounded_schema_record(
        self,
        record: Mapping[str, object],
    ) -> tuple[Mapping[str, object], int]:
        output = dict(record)
        column_scan = dict(output.pop("_column_scan"))
        columns = list(output.get("columns", ()))
        objective_columns = columns[: self._limits["max_columns_per_table"]]
        omitted = int(column_scan["input"]) - len(objective_columns)
        output["columns"] = objective_columns
        while objective_columns and self._payload_size(output) > self._limits["max_block_bytes"]:
            objective_columns.pop()
            omitted += 1
        output["column_count"] = column_scan["input"]
        output["inspected_column_count"] = column_scan["inspected"]
        output["input_omitted_column_count"] = column_scan["input_omitted"]
        output["omitted_column_count"] = omitted
        output["truncated"] = omitted > 0
        while objective_columns and self._payload_size(output) > self._limits["max_block_bytes"]:
            objective_columns.pop()
            omitted += 1
            output["omitted_column_count"] = omitted
            output["truncated"] = True
        if self._payload_size(output) > self._limits["max_block_bytes"]:
            raise ValueError("schema table metadata cannot fit max_block_bytes")
        return output, omitted

    def _bounded_records(
        self,
        records: Sequence[Mapping[str, object]],
        maximum: int,
        scan: Mapping[str, object],
    ) -> tuple[Mapping[str, object], Mapping[str, object]]:
        selected = list(records[:maximum])
        omitted = int(scan["input"]) - len(selected)
        payload: dict[str, object] = {"items": selected}
        payload.update(
            {
                "input_count": scan["input"],
                "inspected_count": scan["inspected"],
                "input_omitted_count": scan["input_omitted"],
                "included_count": len(selected),
                "omitted_count": omitted,
                "truncated": omitted > 0,
            }
        )
        while selected and self._payload_size(payload) > self._limits["max_block_bytes"]:
            selected.pop()
            omitted += 1
            payload["included_count"] = len(selected)
            payload["omitted_count"] = omitted
            payload["truncated"] = True
        if self._payload_size(payload) > self._limits["max_block_bytes"]:
            raise ValueError("project context metadata cannot fit max_block_bytes")
        counts = {
            "input": scan["input"],
            "inspected": scan["inspected"],
            "input_omitted": scan["input_omitted"],
            "included": len(selected),
            "omitted": omitted,
            "truncated": omitted > 0,
        }
        return payload, counts

    def _ranked_table_names(
        self,
        names: Sequence[str],
        schema_by_name: Mapping[str, Mapping[str, object]],
        objective: str,
    ) -> list[str]:
        return sorted(
            names,
            key=lambda name: (
                -self._table_relevance(name, schema_by_name.get(name), objective),
                name.casefold(),
                name,
            ),
        )

    def _table_relevance(
        self,
        name: str,
        schema: Mapping[str, object] | None,
        objective: str,
    ) -> int:
        objective_folded = objective.casefold()
        name_folded = name.casefold()
        score = 100 if name_folded in objective_folded else 0
        objective_tokens = set(_WORD.findall(objective_folded))
        score += 10 * len(set(_WORD.findall(name_folded.replace("_", " "))).intersection(objective_tokens))
        if schema:
            meaning = str(schema.get("business_meaning") or "").casefold()
            score += len(set(_WORD.findall(meaning)).intersection(objective_tokens))
            for column in schema.get("columns", ()):
                if isinstance(column, Mapping):
                    column_name = str(column.get("name") or "").casefold()
                    if column_name and column_name in objective_folded:
                        score += 2
        return score

    def _record_relevance(
        self,
        record: Mapping[str, object],
        objective: str,
        selected_tables: set[str],
    ) -> int:
        serialized = self._canonical(record).casefold()
        score = sum(10 for table in selected_tables if table.casefold() in serialized)
        tokens = set(_WORD.findall(objective.casefold()))
        return score + len(tokens.intersection(_WORD.findall(serialized)))

    def _block(
        self,
        *,
        order: str,
        kind: str,
        payload: Mapping[str, object],
        source: str,
        reason: str,
        trusted: bool,
        tags: tuple[str, ...] = (),
    ) -> ContextBlock:
        content = self._canonical(payload)
        if len(content.encode("utf-8")) > self._limits["max_block_bytes"]:
            raise ValueError(f"{kind} metadata cannot fit max_block_bytes")
        digest = self._digest(payload)
        return ContextBlock(
            block_id=f"project-{order}-{kind}-{digest[:16]}",
            layer=ContextLayer.PROJECT,
            content=content,
            source=source,
            version=f"sha256:{digest}",
            selection_reason=reason,
            trusted=trusted,
            tags=("project_context", "metadata_only", *tags),
        )

    def _reject_forbidden_keys(self, value: Mapping[str, object], label: str) -> None:
        # Inspect one consumed record at a time. Nested allowlisted records are
        # checked by their own readers after input bounding; unknown fields and
        # samples are dropped, so never traverse their arbitrary object graphs.
        if len(value) > 256:
            raise ValueError(f"{label} contains too many fields")
        for key in value:
            normalized = str(key).strip().casefold().replace("-", "_").replace(" ", "_")
            secret_suffix = normalized.endswith(("_password", "_secret", "_token", "_credential"))
            if normalized in _SECRET_KEYS or secret_suffix or normalized in _DB_CONFIG_KEYS:
                raise ValueError(f"{label} contains forbidden key: {key}")

    def _copy_text(
        self,
        source: Mapping[str, object],
        target: dict[str, object],
        key: str,
    ) -> None:
        if source.get(key) not in (None, ""):
            target[key] = self._safe_text(source[key], key)

    def _copy_identifiers(
        self,
        source: Mapping[str, object],
        target: dict[str, object],
        key: str,
    ) -> None:
        if key not in source:
            return
        value = source[key]
        self._require_sequence(value, key)
        if len(value) > self._limits["max_columns_per_table"]:
            raise ValueError(f"{key} contains too many identifiers")
        target[key] = [self._identifier(item, key) for item in value]

    @staticmethod
    def _copy_number(source: Mapping[str, object], target: dict[str, object], key: str) -> None:
        if key not in source:
            return
        value = source[key]
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            raise TypeError(f"{key} must be numeric")
        if not math.isfinite(value):
            raise ValueError(f"{key} must be finite")
        target[key] = value

    def _copy_bool(
        self,
        source: Mapping[str, object],
        target: dict[str, object],
        key: str,
    ) -> None:
        if key in source:
            target[key] = self._boolean(source[key], key)

    @staticmethod
    def _boolean(value: object, label: str) -> bool:
        if type(value) is not bool:
            raise TypeError(f"{label} must be bool")
        return value

    @staticmethod
    def _mapping(value: object, label: str) -> Mapping[str, object]:
        if not isinstance(value, Mapping):
            raise TypeError(f"{label} must be a mapping")
        if len(value) > 256:
            raise ValueError(f"{label} contains too many fields")
        if any(not isinstance(key, str) for key in value):
            raise TypeError(f"{label} keys must be strings")
        return value

    @staticmethod
    def _require_sequence(value: object, label: str) -> None:
        if not isinstance(value, Sequence) or isinstance(value, (str, bytes)):
            raise TypeError(f"{label} must be a sequence")

    def _identifier(self, value: object, label: str) -> str:
        text = self._required_text(value, label, 256)
        self._reject_sensitive_text(text, label)
        if any(ord(character) < 32 for character in text):
            raise ValueError(f"{label} contains control characters")
        return text

    def _safe_text(self, value: object, label: str) -> str:
        if not isinstance(value, str) or not value.strip():
            raise ValueError(f"{label} must be non-empty text")
        if len(value) > 32_768:
            raise ValueError(f"{label} exceeds the input text ceiling")
        text = value.strip()
        self._reject_sensitive_text(text, label)
        if any(ord(character) < 32 and character not in "\t\n" for character in text):
            raise ValueError(f"{label} contains control characters")
        if len(text) > self._limits["max_text_chars"]:
            text = text[: self._limits["max_text_chars"]].rstrip() + "...[truncated]"
        return text

    @staticmethod
    def _reject_sensitive_text(text: str, label: str) -> None:
        if _PATH_OR_DSN.search(text):
            raise ValueError(f"{label} must not contain file paths or database connection strings")
        if _SECRET_ASSIGNMENT.search(text):
            raise ValueError(f"{label} must not contain apparent credential assignments")
        if _DB_CONFIG_ASSIGNMENT.search(text):
            raise ValueError(f"{label} must not contain database configuration assignments")

    @staticmethod
    def _required_text(value: object, label: str, maximum: int) -> str:
        if not isinstance(value, str) or not value.strip():
            raise ValueError(f"{label} must be non-empty text")
        text = value.strip()
        if len(text) > maximum:
            raise ValueError(f"{label} exceeds {maximum} characters")
        return text

    @staticmethod
    def _canonical(value: object) -> str:
        return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False)

    @classmethod
    def _payload_size(cls, value: object) -> int:
        return len(cls._canonical(value).encode("utf-8"))

    @classmethod
    def _digest(cls, value: object) -> str:
        return hashlib.sha256(cls._canonical(value).encode("utf-8")).hexdigest()


__all__ = [
    "ProjectContextAssembler",
    "ProjectContextInputs",
    "ProjectContextProvider",
]
