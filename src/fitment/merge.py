from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from fitment.database import backup_database, connect_database, transaction, utc_now
from fitment.io_utils import read_tsv, write_tsv
from fitment.settings import (
    DIMENSION_COLUMNS,
    MAPPING_COLUMNS,
    PROJECT_ROOT,
    batch_dir,
)
from fitment.workflow import validate_built_batch


class MergeConflictError(RuntimeError):
    pass


def _load_snapshot(path: Path, columns: list[str]) -> tuple[list[str], list[dict[str, str]]]:
    if not path.exists():
        return columns, []
    header, rows = read_tsv(path)
    if header != columns:
        raise MergeConflictError(f"snapshot header mismatch: {path}")
    return header, rows


def _merge_rows(
    old_rows: list[dict[str, str]],
    new_rows: list[dict[str, str]],
    key: str,
    label: str,
) -> list[dict[str, str]]:
    merged = {row[key]: row for row in old_rows}
    for row in new_rows:
        existing = merged.get(row[key])
        if existing is not None and existing != row:
            raise MergeConflictError(
                f"{label} conflict for {key}={row[key]!r}; old snapshot preserved"
            )
        merged[row[key]] = row
    return list(merged.values())


def _record_merge_event(
    database_path: Path,
    batch_id: str,
    event_type: str,
    details: dict[str, Any],
) -> None:
    connection = connect_database(database_path)
    try:
        with transaction(connection):
            connection.execute(
                """
                INSERT INTO cache_audit_log(
                    batch_id, event_type, entity_type, entity_id,
                    details_json, created_at
                ) VALUES (?, ?, 'snapshot', ?, ?, ?)
                """,
                (
                    batch_id,
                    event_type,
                    batch_id,
                    json.dumps(details, ensure_ascii=False, sort_keys=True),
                    utc_now(),
                ),
            )
    finally:
        connection.close()


def merge_batch(
    batch_id: str,
    database_path: Path,
) -> dict[str, Any]:
    report = validate_built_batch(batch_id, complete=True)
    if not report["valid"]:
        raise MergeConflictError(
            "only a complete valid batch can be merged: " + "; ".join(report["errors"][:5])
        )
    directory = batch_dir(batch_id)
    mapping_header, batch_mappings = read_tsv(directory / "ktype_mapping.tsv")
    dimension_header, batch_dimensions = read_tsv(directory / "dimension_groups.tsv")
    if mapping_header != MAPPING_COLUMNS or dimension_header != DIMENSION_COLUMNS:
        raise MergeConflictError("batch canonical headers are invalid")

    snapshot_dir = PROJECT_ROOT / "data" / "snapshots"
    snapshot_dir.mkdir(parents=True, exist_ok=True)
    mapping_path = snapshot_dir / "ktype_mapping_all.tsv"
    dimension_path = snapshot_dir / "dimension_groups_all.tsv"
    _, old_mappings = _load_snapshot(mapping_path, MAPPING_COLUMNS)
    _, old_dimensions = _load_snapshot(dimension_path, DIMENSION_COLUMNS)

    backup = backup_database(database_path, f"pre-merge-{batch_id}")
    try:
        merged_dimensions = _merge_rows(
            old_dimensions,
            batch_dimensions,
            "DIMENSION_GROUP_ID",
            "dimension group",
        )
        merged_mappings = _merge_rows(old_mappings, batch_mappings, "id", "mapping")
        all_group_ids = {row["DIMENSION_GROUP_ID"] for row in merged_dimensions}
        missing = sorted(
            {
                row["DIMENSION_GROUP_ID"]
                for row in merged_mappings
                if row["IterationStatus"] == "READY"
                and row["DIMENSION_GROUP_ID"] not in all_group_ids
            }
        )
        if missing:
            raise MergeConflictError(
                f"merged mappings reference missing dimension groups: {missing}"
            )
    except MergeConflictError as error:
        _record_merge_event(
            database_path,
            batch_id,
            "MERGE_CONFLICT",
            {"reason": str(error)},
        )
        raise

    merged_dimensions.sort(key=lambda row: row["DIMENSION_GROUP_ID"])
    merged_mappings.sort(key=lambda row: (row["Ktype"], row["id"]))
    write_tsv(dimension_path, DIMENSION_COLUMNS, merged_dimensions)
    write_tsv(mapping_path, MAPPING_COLUMNS, merged_mappings)
    result = {
        "batch_id": batch_id,
        "mapping_rows": len(merged_mappings),
        "dimension_groups": len(merged_dimensions),
        "database_backup": str(backup),
        "mapping_snapshot": str(mapping_path),
        "dimension_snapshot": str(dimension_path),
    }
    _record_merge_event(database_path, batch_id, "MERGED", result)
    return result
