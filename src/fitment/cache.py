from __future__ import annotations

import json
import sqlite3
from dataclasses import dataclass
from typing import Any

from fitment.database import transaction, utc_now
from fitment.id_allocator import boundary_id, mapping_id
from fitment.signatures import physical_signature


@dataclass(frozen=True)
class CacheResolution:
    status: str
    rows: tuple[dict[str, Any], ...] = ()

    @property
    def exact(self) -> bool:
        return self.status == "EXACT"


def record_boundary_candidate(
    connection: sqlite3.Connection,
    *,
    batch_id: str,
    family_key: str,
    branch_key: str,
    canonical_make: str,
    canonical_model: str,
    generation: str,
    normalized_body_style: str,
    doors: int | None,
    source_name: str = "",
    source_url: str = "",
) -> str:
    """Persist an auditable low-confidence boundary without enabling cache hits."""
    signature = physical_signature(family_key, doors=doors)
    candidate_id = boundary_id(signature)
    now = utc_now()
    with transaction(connection):
        cursor = connection.execute(
            """
            INSERT OR IGNORE INTO body_boundaries(
                boundary_id, family_key, branch_key, canonical_make,
                canonical_model, generation, normalized_body_style, doors,
                physical_difference, confidence, verified, coverage_complete,
                source_name, source_url, created_batch, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, 1, 'LOW', 0, 0, ?, ?, ?, ?)
            """,
            (
                candidate_id,
                family_key,
                branch_key,
                canonical_make,
                canonical_model,
                generation,
                normalized_body_style,
                doors,
                source_name,
                source_url,
                batch_id,
                now,
            ),
        )
        if cursor.rowcount:
            connection.execute(
                """
                INSERT INTO cache_audit_log(
                    batch_id, event_type, entity_type, entity_id, details_json, created_at
                ) VALUES (?, 'BOUNDARY_CANDIDATE', 'body_boundary', ?, '{}', ?)
                """,
                (batch_id, candidate_id, now),
            )
    return candidate_id


def _range_covered(rows: list[dict[str, Any]], production_start: str, production_end: str) -> bool:
    starts = [row["year_start"] for row in rows if row["year_start"]]
    ends = [row["year_end"] for row in rows if row["year_end"]]
    if production_start and starts and min(starts) > production_start:
        return False
    return not (production_end and ends and max(ends) < production_end)


def resolve_exact_cache(
    connection: sqlite3.Connection,
    family_key: str,
    production_start: str = "",
    production_end: str = "",
) -> CacheResolution:
    rows = [
        dict(row)
        for row in connection.execute(
            """
            SELECT
                b.boundary_id, b.family_key, b.branch_key, b.dimension_group_id,
                b.canonical_make, b.canonical_model, b.generation, b.body_code,
                b.normalized_body_style, b.doors, b.year_start, b.year_end,
                b.facelift_stage, b.wheelbase_class, b.roof_class, b.cab_class,
                b.bed_class, b.rear_wheel_class, b.widebody_class,
                b.external_package, b.confidence, b.verified, b.coverage_complete,
                d.physical_signature, d.length_mm, d.width_mm, d.height_mm,
                d.width_basis, d.dimension_source, d.source_url, d.locked
            FROM body_boundaries AS b
            LEFT JOIN dimension_groups AS d
              ON d.dimension_group_id = b.dimension_group_id
            WHERE b.family_key = ?
            ORDER BY b.branch_key, b.doors, b.boundary_id
            """,
            (family_key,),
        )
    ]
    if not rows:
        return CacheResolution("MISS")
    eligible = all(
        row["verified"] == 1
        and row["confidence"] == "HIGH"
        and row["coverage_complete"] == 1
        and row["locked"] == 1
        and row["dimension_group_id"]
        and row["width_basis"] == "WITHOUT_MIRRORS"
        for row in rows
    )
    if not eligible or not _range_covered(rows, production_start, production_end):
        return CacheResolution("BOUNDARY_CANDIDATE")
    return CacheResolution("EXACT", tuple(rows))


def materialize_cache_mappings(
    connection: sqlite3.Connection,
    *,
    batch_id: str,
    family_key: str,
    ktypes: list[str],
    cache_rows: tuple[dict[str, Any], ...],
) -> int:
    inserted = 0
    now = utc_now()
    details = json.dumps(
        {"ktype_count": len(ktypes), "branch_count": len(cache_rows)},
        sort_keys=True,
    )
    with transaction(connection):
        for ktype in ktypes:
            for row in cache_rows:
                cursor = connection.execute(
                    """
                    INSERT OR IGNORE INTO ktype_mappings(
                        mapping_id, ktype, family_key, physical_signature,
                        normalized_body_style, generation, body_code, doors,
                        dimension_group_id, match_confidence, notes,
                        iteration_status, created_batch, created_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 'HIGH', ?, 'READY', ?, ?)
                    """,
                    (
                        mapping_id(ktype, row["physical_signature"]),
                        ktype,
                        family_key,
                        row["physical_signature"],
                        row["normalized_body_style"],
                        row["generation"],
                        row["body_code"],
                        row["doors"],
                        row["dimension_group_id"],
                        "Exact locked cache hit",
                        batch_id,
                        now,
                    ),
                )
                inserted += cursor.rowcount
        exists = connection.execute(
            """
            SELECT 1 FROM cache_audit_log
            WHERE batch_id = ? AND event_type = 'EXACT_CACHE_HIT'
              AND entity_id = ? AND details_json = ?
            """,
            (batch_id, family_key, details),
        ).fetchone()
        if not exists:
            connection.execute(
                """
                INSERT INTO cache_audit_log(
                    batch_id, event_type, entity_type, entity_id, details_json, created_at
                ) VALUES (?, 'EXACT_CACHE_HIT', 'family', ?, ?, ?)
                """,
                (batch_id, family_key, details, now),
            )
    return inserted


def mappings_for_ktype(
    connection: sqlite3.Connection, ktype: str, family_key: str
) -> list[dict[str, Any]]:
    rows = [
        dict(row)
        for row in connection.execute(
            """
            SELECT *
            FROM ktype_mappings
            WHERE ktype = ? AND family_key = ?
            ORDER BY iteration_status, mapping_id
            """,
            (ktype, family_key),
        )
    ]
    ready = [row for row in rows if row["iteration_status"] == "READY"]
    return ready or [row for row in rows if row["iteration_status"] == "PENDING"]


def dimensions_by_ids(connection: sqlite3.Connection, group_ids: set[str]) -> list[dict[str, Any]]:
    if not group_ids:
        return []
    placeholders = ",".join("?" for _ in group_ids)
    return [
        dict(row)
        for row in connection.execute(
            f"""
            SELECT *
            FROM dimension_groups
            WHERE dimension_group_id IN ({placeholders})
            ORDER BY dimension_group_id
            """,
            tuple(sorted(group_ids)),
        )
    ]
