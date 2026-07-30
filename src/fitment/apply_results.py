from __future__ import annotations

import json
import sqlite3
from dataclasses import dataclass
from typing import Any
from urllib.parse import urlparse

from fitment.contracts import (
    PendingResearchResult,
    ReadyResearchResult,
    ResearchQueueItem,
)
from fitment.database import transaction, utc_now
from fitment.id_allocator import (
    boundary_id,
    dimension_group_id,
    mapping_id,
    pending_mapping_id,
)
from fitment.signatures import family_key as build_family_key
from fitment.signatures import physical_signature


@dataclass
class CacheConflictError(RuntimeError):
    entity_id: str
    old_dimensions: tuple[int, int, int]
    new_dimensions: tuple[int, int, int]

    def __str__(self) -> str:
        return (
            f"CACHE_CONFLICT for {self.entity_id}: locked dimensions "
            f"{self.old_dimensions} != {self.new_dimensions}"
        )


def _partition(queue_item: ResearchQueueItem, result: ReadyResearchResult) -> dict[str, list[str]]:
    members = set(queue_item.member_ktypes)
    if len(result.branches) == 1 and not result.branches[0].member_ktypes:
        return {result.branches[0].branch_key: sorted(members)}
    return {branch.branch_key: list(branch.member_ktypes) for branch in result.branches}


def _source_id(connection: sqlite3.Connection, source_url: str) -> str:
    domain = (urlparse(source_url).hostname or "").casefold()
    sources = connection.execute(
        "SELECT source_id, domain FROM source_registry WHERE enabled = 1 ORDER BY priority"
    ).fetchall()
    for source in sources:
        configured = source["domain"].casefold()
        if configured and (domain == configured or domain.endswith(f".{configured}")):
            return source["source_id"]
    return "official"


def _update_source_success(connection: sqlite3.Connection, source_url: str, now: str) -> None:
    source_id = _source_id(connection, source_url)
    connection.execute(
        """
        UPDATE source_usage_stats
        SET attempt_count = attempt_count + 1,
            access_success_count = access_success_count + 1,
            direct_page_count = direct_page_count + 1,
            complete_dimensions_count = complete_dimensions_count + 1,
            width_basis_confirmed_count = width_basis_confirmed_count + 1,
            last_success_at = ?
        WHERE source_id = ?
        """,
        (now, source_id),
    )


def _already_applied(
    connection: sqlite3.Connection,
    batch_id: str,
    cluster_id: str,
    result_json: str,
) -> bool:
    return (
        connection.execute(
            """
            SELECT 1 FROM research_audit
            WHERE batch_id = ? AND cluster_id = ? AND result_json = ?
            LIMIT 1
            """,
            (batch_id, cluster_id, result_json),
        ).fetchone()
        is not None
    )


def _insert_dimension(
    connection: sqlite3.Connection,
    *,
    batch_id: str,
    queue_item: ResearchQueueItem,
    result: ReadyResearchResult,
    branch: Any,
    door: int,
    now: str,
) -> tuple[str, str, bool]:
    family = build_family_key(
        queue_item.canonical_make,
        queue_item.canonical_model,
        queue_item.generation_candidate,
        queue_item.normalized_body_style,
    )
    signature = physical_signature(
        family,
        body_code=branch.body_code or result.body_code,
        doors=door,
        facelift_stage=branch.facelift_stage,
        wheelbase_class=branch.wheelbase_class,
        roof_class=branch.roof_class,
        cab_class=branch.cab_class,
        bed_class=branch.bed_class,
        rear_wheel_class=branch.rear_wheel_class,
        widebody_class=branch.widebody_class,
        external_package=branch.external_package,
    )
    group_id = dimension_group_id(result.canonical_make, result.canonical_model, signature)
    existing = connection.execute(
        """
        SELECT dimension_group_id, length_mm, width_mm, height_mm, locked
        FROM dimension_groups WHERE physical_signature = ?
        """,
        (signature,),
    ).fetchone()
    new_dimensions = (branch.length_mm, branch.width_mm, branch.height_mm)
    if existing:
        old_dimensions = (
            existing["length_mm"],
            existing["width_mm"],
            existing["height_mm"],
        )
        if old_dimensions != new_dimensions:
            raise CacheConflictError(existing["dimension_group_id"], old_dimensions, new_dimensions)
        return existing["dimension_group_id"], signature, False

    connection.execute(
        """
        INSERT INTO dimension_groups(
            dimension_group_id, physical_signature, canonical_make, canonical_model,
            generation, body_code, normalized_body_style, doors, facelift_stage,
            wheelbase_class, roof_class, cab_class, bed_class, rear_wheel_class,
            widebody_class, external_package, year_start, year_end, length_mm,
            width_mm, height_mm, width_basis, dimension_source, source_url,
            locked, created_batch, created_at
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?,
                  'WITHOUT_MIRRORS', ?, ?, 1, ?, ?)
        """,
        (
            group_id,
            signature,
            result.canonical_make,
            result.canonical_model,
            result.generation,
            branch.body_code or result.body_code,
            branch.normalized_body_style,
            door,
            branch.facelift_stage,
            branch.wheelbase_class,
            branch.roof_class,
            branch.cab_class,
            branch.bed_class,
            branch.rear_wheel_class,
            branch.widebody_class,
            branch.external_package,
            branch.year_start or queue_item.production_start,
            branch.year_end or queue_item.production_end,
            branch.length_mm,
            branch.width_mm,
            branch.height_mm,
            branch.dimension_source,
            str(branch.source_url),
            batch_id,
            now,
        ),
    )
    return group_id, signature, True


def _record_conflict(
    connection: sqlite3.Connection,
    batch_id: str,
    conflict: CacheConflictError,
) -> None:
    details = json.dumps(
        {
            "old_dimensions": conflict.old_dimensions,
            "new_dimensions": conflict.new_dimensions,
        },
        sort_keys=True,
    )
    with transaction(connection):
        exists = connection.execute(
            """
            SELECT 1 FROM cache_audit_log
            WHERE batch_id = ? AND event_type = 'CACHE_CONFLICT'
              AND entity_id = ? AND details_json = ?
            """,
            (batch_id, conflict.entity_id, details),
        ).fetchone()
        if not exists:
            connection.execute(
                """
                INSERT INTO cache_audit_log(
                    batch_id, event_type, entity_type, entity_id, details_json, created_at
                ) VALUES (?, 'CACHE_CONFLICT', 'dimension_group', ?, ?, ?)
                """,
                (batch_id, conflict.entity_id, details, utc_now()),
            )
            connection.execute(
                """
                UPDATE source_usage_stats
                SET conflict_count = conflict_count + 1
                WHERE source_id = 'official'
                """
            )


def apply_research_results(
    connection: sqlite3.Connection,
    *,
    batch_id: str,
    queue: list[ResearchQueueItem],
    results: list[ReadyResearchResult | PendingResearchResult],
) -> dict[str, int]:
    queue_by_id = {item.cluster_id: item for item in queue}
    counts = {
        "new_dimension_groups": 0,
        "reused_dimension_groups": 0,
        "new_mappings": 0,
        "skipped_results": 0,
    }
    try:
        with transaction(connection):
            for result in results:
                queue_item = queue_by_id[result.cluster_id]
                result_json = json.dumps(
                    result.model_dump(mode="json", exclude_none=True),
                    ensure_ascii=False,
                    sort_keys=True,
                )
                if _already_applied(connection, batch_id, result.cluster_id, result_json):
                    counts["skipped_results"] += 1
                    continue
                now = utc_now()
                if isinstance(result, PendingResearchResult):
                    family = build_family_key(
                        queue_item.canonical_make,
                        queue_item.canonical_model,
                        queue_item.generation_candidate,
                        queue_item.normalized_body_style,
                    )
                    for ktype in queue_item.member_ktypes:
                        cursor = connection.execute(
                            """
                            INSERT OR IGNORE INTO ktype_mappings(
                                mapping_id, ktype, family_key, normalized_body_style,
                                match_confidence, notes, iteration_status,
                                created_batch, created_at
                            ) VALUES (?, ?, ?, ?, 'LOW', ?, 'PENDING', ?, ?)
                            """,
                            (
                                pending_mapping_id(ktype, family),
                                ktype,
                                family,
                                queue_item.normalized_body_style,
                                f"{result.failure_stage}: {result.reason}",
                                batch_id,
                                now,
                            ),
                        )
                        counts["new_mappings"] += cursor.rowcount
                else:
                    assignments = _partition(queue_item, result)
                    family_key = build_family_key(
                        queue_item.canonical_make,
                        queue_item.canonical_model,
                        queue_item.generation_candidate,
                        queue_item.normalized_body_style,
                    )
                    for branch in result.branches:
                        for door in branch.doors:
                            group_id, signature, created = _insert_dimension(
                                connection,
                                batch_id=batch_id,
                                queue_item=queue_item,
                                result=result,
                                branch=branch,
                                door=door,
                                now=now,
                            )
                            key = "new_dimension_groups" if created else "reused_dimension_groups"
                            counts[key] += 1
                            connection.execute(
                                """
                                INSERT OR IGNORE INTO body_boundaries(
                                    boundary_id, family_key, branch_key,
                                    dimension_group_id, canonical_make, canonical_model,
                                    generation, body_code, normalized_body_style, doors,
                                    year_start, year_end, facelift_stage, wheelbase_class,
                                    roof_class, cab_class, bed_class, rear_wheel_class,
                                    widebody_class, external_package, physical_difference,
                                    confidence, verified, coverage_complete, source_name,
                                    source_url, created_batch, updated_at
                                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?,
                                          ?, ?, ?, ?, 1, 'HIGH', 1, 1, ?, ?, ?, ?)
                                ON CONFLICT(boundary_id) DO UPDATE SET
                                    branch_key=excluded.branch_key,
                                    dimension_group_id=excluded.dimension_group_id,
                                    generation=excluded.generation,
                                    body_code=excluded.body_code,
                                    normalized_body_style=excluded.normalized_body_style,
                                    doors=excluded.doors,
                                    year_start=excluded.year_start,
                                    year_end=excluded.year_end,
                                    facelift_stage=excluded.facelift_stage,
                                    wheelbase_class=excluded.wheelbase_class,
                                    roof_class=excluded.roof_class,
                                    cab_class=excluded.cab_class,
                                    bed_class=excluded.bed_class,
                                    rear_wheel_class=excluded.rear_wheel_class,
                                    widebody_class=excluded.widebody_class,
                                    external_package=excluded.external_package,
                                    physical_difference=excluded.physical_difference,
                                    confidence='HIGH',
                                    verified=1,
                                    coverage_complete=1,
                                    source_name=excluded.source_name,
                                    source_url=excluded.source_url,
                                    updated_at=excluded.updated_at
                                """,
                                (
                                    boundary_id(signature),
                                    family_key,
                                    branch.branch_key,
                                    group_id,
                                    result.canonical_make,
                                    result.canonical_model,
                                    result.generation,
                                    branch.body_code or result.body_code,
                                    branch.normalized_body_style,
                                    door,
                                    branch.year_start or queue_item.production_start,
                                    branch.year_end or queue_item.production_end,
                                    branch.facelift_stage,
                                    branch.wheelbase_class,
                                    branch.roof_class,
                                    branch.cab_class,
                                    branch.bed_class,
                                    branch.rear_wheel_class,
                                    branch.widebody_class,
                                    branch.external_package,
                                    branch.dimension_source,
                                    str(branch.source_url),
                                    batch_id,
                                    now,
                                ),
                            )
                            for ktype in assignments[branch.branch_key]:
                                connection.execute(
                                    """
                                    DELETE FROM ktype_mappings
                                    WHERE ktype = ? AND family_key = ?
                                      AND iteration_status = 'PENDING'
                                    """,
                                    (ktype, family_key),
                                )
                                cursor = connection.execute(
                                    """
                                    INSERT OR IGNORE INTO ktype_mappings(
                                        mapping_id, ktype, family_key,
                                        physical_signature, normalized_body_style,
                                        generation, body_code, doors, dimension_group_id,
                                        match_confidence, notes, iteration_status,
                                        created_batch, created_at
                                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 'HIGH', ?,
                                              'READY', ?, ?)
                                    """,
                                    (
                                        mapping_id(ktype, signature),
                                        ktype,
                                        family_key,
                                        signature,
                                        branch.normalized_body_style,
                                        result.generation,
                                        branch.body_code or result.body_code,
                                        door,
                                        group_id,
                                        result.notes,
                                        batch_id,
                                        now,
                                    ),
                                )
                                counts["new_mappings"] += cursor.rowcount
                            _update_source_success(connection, str(branch.source_url), now)
                connection.execute(
                    """
                    INSERT INTO research_audit(
                        batch_id, cluster_id, status, failure_stage,
                        failure_reason, result_json, applied_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        batch_id,
                        result.cluster_id,
                        result.status,
                        (result.failure_stage if isinstance(result, PendingResearchResult) else ""),
                        (result.reason if isinstance(result, PendingResearchResult) else ""),
                        result_json,
                        now,
                    ),
                )
    except CacheConflictError as conflict:
        _record_conflict(connection, batch_id, conflict)
        raise
    return counts
