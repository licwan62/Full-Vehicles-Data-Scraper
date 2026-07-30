from __future__ import annotations

import pytest

import fitment.workflow
from fitment.apply_results import CacheConflictError, apply_research_results
from fitment.contracts import ReadyResearchResult, ResearchQueueItem
from fitment.database import connect_database, migrate_database


def _queue(batch_id: str, cluster_id: str, ktype: str) -> ResearchQueueItem:
    return ResearchQueueItem(
        batch_id=batch_id,
        cluster_id=cluster_id,
        canonical_make="Fixture Motors",
        canonical_model="Conflict Model",
        generation_candidate="",
        normalized_body_style="SEDAN",
        member_ktypes=[ktype],
        production_start="2000-01",
        production_end="2001-12",
        research_questions=["Contract conflict test"],
    )


def _result(batch_id: str, cluster_id: str, length_mm: int) -> ReadyResearchResult:
    return ReadyResearchResult.model_validate(
        {
            "schema_version": "1.0",
            "batch_id": batch_id,
            "cluster_id": cluster_id,
            "status": "READY",
            "canonical_make": "Fixture Motors",
            "canonical_model": "Conflict Model",
            "generation": "Conflict Fixture",
            "branches": [
                {
                    "branch_key": "base",
                    "normalized_body_style": "SEDAN",
                    "doors": [4],
                    "length_mm": length_mm,
                    "width_mm": 1200,
                    "height_mm": 1300,
                    "width_basis": "WITHOUT_MIRRORS",
                    "dimension_source": "Synthetic conflict contract page",
                    "source_url": "https://example.test/conflict-spec",
                }
            ],
        }
    )


def test_locked_dimension_conflict_rolls_back_and_is_audited(
    isolated_batches,
) -> None:
    database = fitment.workflow.DEFAULT_DB_PATH
    migrate_database(database)
    connection = connect_database(database)
    try:
        seed_queue = _queue("seed", "CL-CONFLICT", "X001")
        apply_research_results(
            connection,
            batch_id="seed",
            queue=[seed_queue],
            results=[_result("seed", "CL-CONFLICT", 1100)],
        )
        group_before = connection.execute(
            "SELECT dimension_group_id, length_mm FROM dimension_groups"
        ).fetchone()

        conflict_queue = _queue("conflict", "CL-CONFLICT-NEW", "X002")
        with pytest.raises(CacheConflictError, match="CACHE_CONFLICT"):
            apply_research_results(
                connection,
                batch_id="conflict",
                queue=[conflict_queue],
                results=[_result("conflict", "CL-CONFLICT-NEW", 1199)],
            )

        group_after = connection.execute(
            "SELECT dimension_group_id, length_mm FROM dimension_groups"
        ).fetchone()
        new_mapping_count = connection.execute(
            "SELECT COUNT(*) FROM ktype_mappings WHERE ktype = 'X002'"
        ).fetchone()[0]
        conflict_count = connection.execute(
            """
            SELECT COUNT(*) FROM cache_audit_log
            WHERE batch_id = 'conflict' AND event_type = 'CACHE_CONFLICT'
            """
        ).fetchone()[0]
    finally:
        connection.close()

    assert tuple(group_after) == tuple(group_before)
    assert group_after["length_mm"] == 1100
    assert new_mapping_count == 0
    assert conflict_count == 1
