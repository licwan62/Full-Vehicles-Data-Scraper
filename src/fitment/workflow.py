from __future__ import annotations

import json
import re
from collections import Counter
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

from fitment.apply_results import apply_research_results
from fitment.cache import (
    dimensions_by_ids,
    mappings_for_ktype,
    materialize_cache_mappings,
    resolve_exact_cache,
)
from fitment.cluster import cluster_rows
from fitment.contracts import (
    JsonlContractError,
    PendingResearchResult,
    ReadyResearchResult,
    ResearchQueueItem,
    iter_contract_schemas,
    read_queue_jsonl,
    read_results_jsonl,
)
from fitment.database import DEFAULT_DB_PATH, connect_database, migrate_database
from fitment.ingest import read_input
from fitment.io_utils import (
    read_tsv,
    write_json,
    write_jsonl,
    write_text,
    write_tsv,
)
from fitment.normalize import normalize_rows
from fitment.research_queue import build_queue
from fitment.settings import (
    CLUSTER_COLUMNS,
    DIMENSION_COLUMNS,
    INPUT_COLUMNS,
    MAPPING_COLUMNS,
    NORMALIZED_COLUMNS,
    PROJECT_ROOT,
    batch_dir,
)

_BATCH_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,99}$")


class WorkflowError(ValueError):
    pass


def utc_now() -> str:
    return datetime.now(UTC).replace(microsecond=0).isoformat()


def validate_batch_id(batch_id: str) -> str:
    if not _BATCH_RE.fullmatch(batch_id):
        raise WorkflowError(
            "batch-id must be 1-100 ASCII letters, digits, dots, underscores, or hyphens"
        )
    return batch_id


def init_project() -> list[Path]:
    paths = [
        PROJECT_ROOT / "contracts",
        PROJECT_ROOT / "batches",
        PROJECT_ROOT / "data" / "input",
        PROJECT_ROOT / "data" / "snapshots",
        PROJECT_ROOT / "data" / "backups",
    ]
    for path in paths:
        path.mkdir(parents=True, exist_ok=True)

    written: list[Path] = []
    for filename, schema in iter_contract_schemas():
        output = PROJECT_ROOT / "contracts" / filename
        write_json(output, schema)
        written.append(output)

    mapping_schema = {
        "$schema": "https://json-schema.org/draft/2020-12/schema",
        "title": "Ktype mapping TSV row",
        "type": "object",
        "additionalProperties": False,
        "required": MAPPING_COLUMNS,
        "properties": {column: {"type": "string"} for column in MAPPING_COLUMNS},
    }
    dimension_schema = {
        "$schema": "https://json-schema.org/draft/2020-12/schema",
        "title": "Dimension group TSV row",
        "type": "object",
        "additionalProperties": False,
        "required": DIMENSION_COLUMNS,
        "properties": {
            "DIMENSION_GROUP_ID": {"type": "string", "minLength": 1},
            "LengthMM": {"type": "integer", "minimum": 1},
            "WidthMM": {"type": "integer", "minimum": 1},
            "HeightMM": {"type": "integer", "minimum": 1},
            "DimensionSource": {"type": "string", "minLength": 1},
            "SourceURL": {"type": "string", "format": "uri"},
        },
    }
    for filename, schema in [
        ("mapping.schema.json", mapping_schema),
        ("dimension_group.schema.json", dimension_schema),
    ]:
        output = PROJECT_ROOT / "contracts" / filename
        write_json(output, schema)
        written.append(output)
    return written


def prepare_batch(
    input_path: Path,
    batch_id: str,
    start_row: int | None = None,
    end_row: int | None = None,
    database_path: Path | None = None,
) -> dict[str, Any]:
    validate_batch_id(batch_id)
    db_path = database_path or DEFAULT_DB_PATH
    migrate_database(db_path)
    rows = read_input(input_path, start_row=start_row, end_row=end_row)
    normalized = normalize_rows(rows)
    normalized, plan = cluster_rows(normalized)
    candidate_queue = build_queue(batch_id, normalized, plan)
    directory = batch_dir(batch_id)
    directory.mkdir(parents=True, exist_ok=True)

    raw_path = directory / "raw_input.tsv"
    if raw_path.exists():
        existing_header, existing_rows = read_tsv(raw_path)
        if existing_header != INPUT_COLUMNS or existing_rows != rows:
            raise WorkflowError(
                f"batch {batch_id!r} already exists with a different raw input snapshot"
            )
        results_path = directory / "research_results.jsonl"
        status_path = directory / "status.json"
        if results_path.exists() and results_path.stat().st_size and status_path.exists():
            return json.loads(status_path.read_text(encoding="utf-8"))

    queue: list[ResearchQueueItem] = []
    cache_hits: list[dict[str, Any]] = []
    connection = connect_database(db_path)
    try:
        for cluster, item in zip(plan, candidate_queue, strict=True):
            resolution = resolve_exact_cache(
                connection,
                cluster["family_key"],
                cluster["production_start"],
                cluster["production_end"],
            )
            cluster["cache_status"] = resolution.status
            if resolution.exact:
                group_ids = sorted({row["dimension_group_id"] for row in resolution.rows})
                cluster["cache_candidate"] = json.dumps(group_ids)
                cluster["research_status"] = "CACHED"
                cache_hits.append(
                    {
                        "schema_version": "1.0",
                        "batch_id": batch_id,
                        "cluster_id": item.cluster_id,
                        "family_key": cluster["family_key"],
                        "dimension_group_ids": group_ids,
                    }
                )
            else:
                cluster["research_status"] = "QUEUED"
                queue.append(item)
    finally:
        connection.close()

    write_tsv(raw_path, INPUT_COLUMNS, rows)
    write_tsv(directory / "normalized_rows.tsv", NORMALIZED_COLUMNS, normalized)
    write_tsv(directory / "cluster_plan.tsv", CLUSTER_COLUMNS, plan)
    write_jsonl(directory / "research_queue.jsonl", queue)
    write_jsonl(directory / "cache_hits.jsonl", cache_hits)
    results_path = directory / "research_results.jsonl"
    if not results_path.exists():
        write_text(results_path, "")
    events_path = directory / "research_events.jsonl"
    if not events_path.exists():
        write_text(events_path, "")

    status = {
        "schema_version": "1.0",
        "batch_id": batch_id,
        "phase": "PREPARED",
        "input_ktypes": len(rows),
        "candidate_clusters": len(plan),
        "exact_cache_hits": len(cache_hits),
        "boundary_candidates": sum(
            cluster["cache_status"] == "BOUNDARY_CANDIDATE" for cluster in plan
        ),
        "research_queued": len(queue),
        "research_results": 0,
        "ready_clusters": 0,
        "pending_clusters": 0,
        "updated_at": utc_now(),
    }
    if results_path.stat().st_size:
        report = validate_research(batch_id, write_report=False)
        status.update(
            {
                "research_results": report["result_count"],
                "ready_clusters": report["ready_count"],
                "pending_clusters": report["pending_count"],
            }
        )
    write_json(directory / "status.json", status)
    return status


def _partition_for_result(
    queue_item: ResearchQueueItem, result: ReadyResearchResult
) -> tuple[dict[str, list[str]], list[str]]:
    errors: list[str] = []
    members = set(queue_item.member_ktypes)
    assignment: dict[str, list[str]] = {}
    if len(result.branches) == 1 and not result.branches[0].member_ktypes:
        assignment[result.branches[0].branch_key] = sorted(members)
        return assignment, errors

    seen: list[str] = []
    for branch in result.branches:
        if not branch.member_ktypes:
            errors.append(
                f"cluster {result.cluster_id}: multi-branch READY requires member_ktypes "
                f"for branch {branch.branch_key}"
            )
        assignment[branch.branch_key] = list(branch.member_ktypes)
        seen.extend(branch.member_ktypes)
    unknown = sorted(set(seen) - members)
    missing = sorted(members - set(seen))
    if unknown:
        errors.append(f"cluster {result.cluster_id}: unknown Ktypes in branches: {unknown}")
    if missing:
        errors.append(f"cluster {result.cluster_id}: unassigned Ktypes: {missing}")
    return assignment, errors


def validate_research(batch_id: str, *, write_report: bool = True) -> dict[str, Any]:
    validate_batch_id(batch_id)
    directory = batch_dir(batch_id)
    try:
        queue = read_queue_jsonl(directory / "research_queue.jsonl")
        results = read_results_jsonl(directory / "research_results.jsonl")
    except JsonlContractError as error:
        report = {
            "batch_id": batch_id,
            "valid": False,
            "queue_count": 0,
            "result_count": 0,
            "ready_count": 0,
            "pending_count": 0,
            "errors": [str(error)],
            "validated_at": utc_now(),
        }
        if write_report:
            directory.mkdir(parents=True, exist_ok=True)
            write_json(directory / "validation_report.json", report)
        return report

    errors: list[str] = []
    queue_by_id = {item.cluster_id: item for item in queue}
    if len(queue_by_id) != len(queue):
        errors.append("research queue contains duplicate cluster_id values")
    result_ids = [item.cluster_id for item in results]
    for duplicate in sorted(key for key, count in Counter(result_ids).items() if count > 1):
        errors.append(f"duplicate current result for cluster {duplicate}")
    result_by_id = {item.cluster_id: item for item in results}
    for cluster_id in sorted(set(result_by_id) - set(queue_by_id)):
        errors.append(f"result references unknown cluster {cluster_id}")
    for cluster_id in sorted(set(queue_by_id) - set(result_by_id)):
        errors.append(f"missing result for cluster {cluster_id}")

    for cluster_id in sorted(set(queue_by_id) & set(result_by_id)):
        queue_item = queue_by_id[cluster_id]
        result = result_by_id[cluster_id]
        if result.batch_id != batch_id:
            errors.append(
                f"cluster {cluster_id}: result batch_id {result.batch_id!r} "
                f"does not match {batch_id!r}"
            )
        if isinstance(result, ReadyResearchResult):
            if result.canonical_make.casefold() != queue_item.canonical_make.casefold():
                errors.append(f"cluster {cluster_id}: canonical_make does not match queue")
            if result.canonical_model.casefold() != queue_item.canonical_model.casefold():
                errors.append(f"cluster {cluster_id}: canonical_model does not match queue")
            _, partition_errors = _partition_for_result(queue_item, result)
            errors.extend(partition_errors)

    ready_count = sum(isinstance(item, ReadyResearchResult) for item in results)
    pending_count = sum(isinstance(item, PendingResearchResult) for item in results)
    report = {
        "batch_id": batch_id,
        "valid": not errors,
        "queue_count": len(queue),
        "result_count": len(results),
        "ready_count": ready_count,
        "pending_count": pending_count,
        "errors": errors,
        "validated_at": utc_now(),
    }
    if write_report:
        write_json(directory / "validation_report.json", report)
    return report


def apply_batch_results(batch_id: str, database_path: Path | None = None) -> dict[str, int]:
    report = validate_research(batch_id)
    if not report["valid"]:
        raise WorkflowError("research validation failed: " + "; ".join(report["errors"][:5]))
    directory = batch_dir(batch_id)
    queue = read_queue_jsonl(directory / "research_queue.jsonl")
    results = read_results_jsonl(directory / "research_results.jsonl")
    db_path = database_path or DEFAULT_DB_PATH
    migrate_database(db_path)
    connection = connect_database(db_path)
    try:
        return apply_research_results(connection, batch_id=batch_id, queue=queue, results=results)
    finally:
        connection.close()


def build_batch(
    batch_id: str,
    database_path: Path | None = None,
    *,
    applied_summary: dict[str, int] | None = None,
) -> dict[str, Any]:
    apply_summary = (
        apply_batch_results(batch_id, database_path) if applied_summary is None else applied_summary
    )
    report = validate_research(batch_id)
    directory = batch_dir(batch_id)
    header, normalized_rows = read_tsv(directory / "normalized_rows.tsv")
    if header != NORMALIZED_COLUMNS:
        raise WorkflowError("normalized_rows.tsv has an unexpected header")
    plan_header, plan = read_tsv(directory / "cluster_plan.tsv")
    if plan_header != CLUSTER_COLUMNS:
        raise WorkflowError("cluster_plan.tsv has an unexpected header")
    db_path = database_path or DEFAULT_DB_PATH
    connection = connect_database(db_path)
    expansions: dict[str, list[dict[str, Any]]] = {}
    referenced_groups: set[str] = set()
    exact_cache_hits = 0
    try:
        rows_by_cluster: dict[str, list[dict[str, str]]] = {}
        for row in normalized_rows:
            rows_by_cluster.setdefault(row["ClusterId"], []).append(row)
        for cluster in plan:
            if cluster["cache_status"] != "EXACT":
                continue
            resolution = resolve_exact_cache(
                connection,
                cluster["family_key"],
                cluster["production_start"],
                cluster["production_end"],
            )
            if not resolution.exact:
                raise WorkflowError(
                    f"locked cache changed after prepare for {cluster['cluster_id']}"
                )
            materialize_cache_mappings(
                connection,
                batch_id=batch_id,
                family_key=cluster["family_key"],
                ktypes=[row["Ktype"] for row in rows_by_cluster[cluster["cluster_id"]]],
                cache_rows=resolution.rows,
            )
            exact_cache_hits += 1

        for source in normalized_rows:
            items = mappings_for_ktype(connection, source["Ktype"], source["FamilyKey"])
            if not items:
                raise WorkflowError(f"Ktype {source['Ktype']} has no applied or cached mapping")
            expansions[source["Ktype"]] = items
            referenced_groups.update(
                item["dimension_group_id"] for item in items if item["dimension_group_id"]
            )
        stored_dimensions = dimensions_by_ids(connection, referenced_groups)
    finally:
        connection.close()

    mapping_rows: list[dict[str, str]] = []
    for ktype in sorted(expansions):
        items = expansions[ktype]
        for item in items:
            mapping_rows.append(
                {
                    "id": ktype if len(items) == 1 else item["mapping_id"],
                    "Ktype": ktype,
                    "NormalizedBodyStyle": item["normalized_body_style"],
                    "Generation": item["generation"],
                    "BodyCode": item["body_code"],
                    "Doors": "" if item["doors"] is None else str(item["doors"]),
                    "DIMENSION_GROUP_ID": item["dimension_group_id"] or "",
                    "MatchConfidence": item["match_confidence"],
                    "Notes": " ".join(item["notes"].split()),
                    "IterationStatus": item["iteration_status"],
                }
            )

    if len({row["id"] for row in mapping_rows}) != len(mapping_rows):
        raise WorkflowError("generated mapping IDs are not unique")
    dimensions_sorted = [
        {
            "DIMENSION_GROUP_ID": row["dimension_group_id"],
            "LengthMM": row["length_mm"],
            "WidthMM": row["width_mm"],
            "HeightMM": row["height_mm"],
            "DimensionSource": row["dimension_source"],
            "SourceURL": row["source_url"],
        }
        for row in stored_dimensions
    ]
    write_tsv(directory / "ktype_mapping.tsv", MAPPING_COLUMNS, mapping_rows)
    write_tsv(directory / "dimension_groups.tsv", DIMENSION_COLUMNS, dimensions_sorted)
    status = {
        "schema_version": "1.0",
        "batch_id": batch_id,
        "phase": "BUILT",
        "input_ktypes": len(normalized_rows),
        "candidate_clusters": len(plan),
        "exact_cache_hits": exact_cache_hits,
        "research_queued": report["queue_count"],
        "research_results": report["result_count"],
        "ready_clusters": report["ready_count"],
        "pending_clusters": report["pending_count"],
        **apply_summary,
        "mapping_rows": len(mapping_rows),
        "dimension_groups": len(dimensions_sorted),
        "updated_at": utc_now(),
    }
    write_json(directory / "status.json", status)
    return status


def validate_built_batch(batch_id: str, *, complete: bool = False) -> dict[str, Any]:
    validate_batch_id(batch_id)
    directory = batch_dir(batch_id)
    errors: list[str] = []
    try:
        input_header, input_rows = read_tsv(directory / "raw_input.tsv")
        mapping_header, mappings = read_tsv(directory / "ktype_mapping.tsv")
        dimension_header, dimensions = read_tsv(directory / "dimension_groups.tsv")
    except (OSError, ValueError) as error:
        errors.append(str(error))
        input_header, input_rows = [], []
        mapping_header, mappings = [], []
        dimension_header, dimensions = [], []

    if input_header and input_header != INPUT_COLUMNS:
        errors.append("raw_input.tsv header mismatch")
    if mapping_header and mapping_header != MAPPING_COLUMNS:
        errors.append("mapping TSV must have exactly the 10 required columns")
    if dimension_header and dimension_header != DIMENSION_COLUMNS:
        errors.append("dimension TSV must have exactly the 6 required columns")

    input_ktypes = {row.get("Ktype", "") for row in input_rows} - {""}
    mapped_ktypes = {row.get("Ktype", "") for row in mappings} - {""}
    missing = sorted(input_ktypes - mapped_ktypes)
    unknown = sorted(mapped_ktypes - input_ktypes)
    if missing:
        errors.append(f"input Ktypes without mappings: {missing}")
    if unknown:
        errors.append(f"mappings contain unknown Ktypes: {unknown}")
    ids = [row.get("id", "") for row in mappings]
    if len(ids) != len(set(ids)):
        errors.append("mapping id values are not unique")
    if any(not value for value in ids):
        errors.append("mapping id values must be non-empty")

    group_ids = {row.get("DIMENSION_GROUP_ID", "") for row in dimensions} - {""}
    ready_refs: set[str] = set()
    allowed_confidence = {"HIGH", "MEDIUM", "LOW"}
    for row in mappings:
        row_id = row.get("id", "<unknown>")
        status = row.get("IterationStatus", "")
        if status not in {"READY", "PENDING"}:
            errors.append(f"{row_id}: invalid IterationStatus {status!r}")
        confidence = row.get("MatchConfidence", "")
        if confidence not in allowed_confidence:
            errors.append(f"{row_id}: invalid MatchConfidence {confidence!r}")
        if status == "READY":
            group_id = row.get("DIMENSION_GROUP_ID", "")
            if group_id:
                ready_refs.add(group_id)
            else:
                errors.append(f"{row_id}: READY mapping has no dimension group")
    pending_with_group = [
        row.get("id", "<unknown>")
        for row in mappings
        if row.get("IterationStatus") == "PENDING" and row.get("DIMENSION_GROUP_ID")
    ]
    if pending_with_group:
        errors.append(f"PENDING mappings have dimension groups: {pending_with_group}")
    if ready_refs - group_ids:
        errors.append(f"READY mappings reference missing groups: {sorted(ready_refs - group_ids)}")
    if group_ids - ready_refs:
        errors.append(f"orphan dimension groups: {sorted(group_ids - ready_refs)}")
    for row in dimensions:
        for column in ("LengthMM", "WidthMM", "HeightMM"):
            try:
                if int(row.get(column, "")) <= 0:
                    raise ValueError
            except ValueError:
                errors.append(
                    f"{row.get('DIMENSION_GROUP_ID', '<unknown>')}: {column} must be positive"
                )
        if not row.get("DimensionSource"):
            errors.append(f"{row.get('DIMENSION_GROUP_ID', '<unknown>')}: missing DimensionSource")
        parsed_url = urlparse(row.get("SourceURL", ""))
        if parsed_url.scheme not in {"http", "https"} or not parsed_url.netloc:
            errors.append(f"{row.get('DIMENSION_GROUP_ID', '<unknown>')}: invalid SourceURL")
    pending_count = sum(row.get("IterationStatus") == "PENDING" for row in mappings)
    if complete and pending_count:
        errors.append(f"complete validation requested but {pending_count} mappings are PENDING")

    report = {
        "batch_id": batch_id,
        "valid": not errors,
        "complete": pending_count == 0,
        "input_ktypes": len(input_ktypes),
        "mapping_rows": len(mappings),
        "dimension_groups": len(dimensions),
        "pending_mappings": pending_count,
        "errors": errors,
        "validated_at": utc_now(),
    }
    write_json(directory / "validation_report.json", report)
    return report


def export_batch(
    batch_id: str,
    mapping_name: str | None = None,
    dimensions_name: str | None = None,
) -> tuple[Path, Path]:
    report = validate_built_batch(batch_id)
    if not report["valid"]:
        raise WorkflowError("batch validation failed: " + "; ".join(report["errors"][:5]))
    directory = batch_dir(batch_id)
    mapping_name = mapping_name or f"{batch_id}_ktype_dimension_mapping_final.tsv"
    dimensions_name = dimensions_name or f"{batch_id}_dimension_groups_final.tsv"
    for filename in (mapping_name, dimensions_name):
        if Path(filename).name != filename or not filename.lower().endswith(".tsv"):
            raise WorkflowError("export names must be plain .tsv filenames")
    mapping_header, mapping_rows = read_tsv(directory / "ktype_mapping.tsv")
    dimension_header, dimension_rows = read_tsv(directory / "dimension_groups.tsv")
    mapping_path = directory / mapping_name
    dimensions_path = directory / dimensions_name
    write_tsv(mapping_path, mapping_header, mapping_rows)
    write_tsv(dimensions_path, dimension_header, dimension_rows)
    return mapping_path, dimensions_path


def verify_export(
    batch_id: str,
    mapping_name: str | None = None,
    dimensions_name: str | None = None,
) -> dict[str, Any]:
    validate_batch_id(batch_id)
    directory = batch_dir(batch_id)
    mapping_name = mapping_name or f"{batch_id}_ktype_dimension_mapping_final.tsv"
    dimensions_name = dimensions_name or f"{batch_id}_dimension_groups_final.tsv"
    pairs = [
        (directory / "ktype_mapping.tsv", directory / mapping_name),
        (directory / "dimension_groups.tsv", directory / dimensions_name),
    ]
    errors: list[str] = []
    for canonical, exported in pairs:
        if not exported.exists():
            errors.append(f"missing export {exported.name}")
            continue
        if canonical.read_bytes() != exported.read_bytes():
            errors.append(f"export differs from canonical build: {exported.name}")
    return {"batch_id": batch_id, "valid": not errors, "errors": errors}


def batch_summary(batch_id: str) -> dict[str, Any]:
    validate_batch_id(batch_id)
    path = batch_dir(batch_id) / "status.json"
    if not path.exists():
        raise WorkflowError(f"unknown batch {batch_id!r}")
    return json.loads(path.read_text(encoding="utf-8"))
