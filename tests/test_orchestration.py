from __future__ import annotations

from pathlib import Path

import pytest

from fitment.contracts import read_queue_jsonl, read_results_jsonl
from fitment.database import connect_database
from fitment.io_utils import read_tsv, write_jsonl, write_tsv
from fitment.merge import MergeConflictError, merge_batch
from fitment.orchestrator import retry_pending, run_batch
from fitment.settings import INPUT_COLUMNS, MAPPING_COLUMNS


def _row(ktype: str = "R001") -> dict[str, str]:
    return {
        "Make": "Fixture Motors",
        "Model": "Runner Model",
        "VariantName": "Engine A",
        "BodyStyle": "Sedan",
        "DriveType": "Fixture",
        "Energy": "Fixture",
        "EngineOutputKW": "10",
        "EngineOutputHP": "14",
        "Product Start Month-Year": "Jan 2000",
        "Product End Month-Year": "Dec 2001",
        "LastProcessedDate": "2024-03-01",
        "Ktype": ktype,
    }


def _ready(batch_id: str, cluster_id: str) -> dict[str, object]:
    return {
        "schema_version": "1.0",
        "batch_id": batch_id,
        "cluster_id": cluster_id,
        "status": "READY",
        "canonical_make": "Fixture Motors",
        "canonical_model": "Runner Model",
        "generation": "Runner Fixture",
        "branches": [
            {
                "branch_key": "base",
                "normalized_body_style": "SEDAN",
                "doors": [4],
                "length_mm": 2100,
                "width_mm": 2200,
                "height_mm": 2300,
                "width_basis": "WITHOUT_MIRRORS",
                "dimension_source": "Synthetic orchestration contract page",
                "source_url": "https://example.test/runner-spec",
            }
        ],
    }


def _pending(batch_id: str, cluster_id: str) -> dict[str, object]:
    return {
        "schema_version": "1.0",
        "batch_id": batch_id,
        "cluster_id": cluster_id,
        "status": "PENDING",
        "failure_stage": "PAGE_ACCESS",
        "reason": "Synthetic transient page failure.",
        "candidate_urls": ["https://example.test/retry"],
        "retryable": True,
    }


def test_run_batch_resumes_idempotently_and_merges(isolated_batches: Path, tmp_path: Path) -> None:
    batch_id = "runner_complete"
    input_path = tmp_path / "runner.tsv"
    database = tmp_path / "data" / "fitment.sqlite"
    write_tsv(input_path, INPUT_COLUMNS, [_row()])

    waiting = run_batch(
        batch_id=batch_id,
        input_path=input_path,
        database_path=database,
    )
    directory = isolated_batches / batch_id
    queue = read_queue_jsonl(directory / "research_queue.jsonl")
    assert waiting["outcome"] == "WAITING_RESEARCH"
    assert len(queue) == 1
    assert not (directory / ".run.lock").exists()

    write_jsonl(
        directory / "research_results.jsonl",
        [_ready(batch_id, queue[0].cluster_id)],
    )
    interrupted = run_batch(
        batch_id=batch_id,
        database_path=database,
        stop_after="APPLIED",
    )
    assert interrupted["outcome"] == "INTERRUPTED_FOR_CHECKPOINT_TEST"
    assert interrupted["resume_from"] == "APPLIED"

    completed = run_batch(
        batch_id=batch_id,
        database_path=database,
        merge=True,
    )
    repeated = run_batch(
        batch_id=batch_id,
        database_path=database,
        merge=True,
    )
    assert completed["outcome"] == "COMPLETE"
    assert completed["merged"]
    assert repeated["outcome"] == "ALREADY_COMPLETE"
    assert not (directory / ".run.lock").exists()
    assert (directory / "metrics.json").exists()
    assert (directory / "audit_report.json").exists()
    assert (directory / "run.log").exists()

    connection = connect_database(database)
    try:
        group_count = connection.execute("SELECT COUNT(*) FROM dimension_groups").fetchone()[0]
        mapping_count = connection.execute(
            "SELECT COUNT(*) FROM ktype_mappings WHERE iteration_status = 'READY'"
        ).fetchone()[0]
        runs = connection.execute(
            "SELECT run_id, status FROM batch_runs WHERE batch_id = ?",
            (batch_id,),
        ).fetchall()
    finally:
        connection.close()
    assert group_count == 1
    assert mapping_count == 1
    assert len(runs) == 4
    assert len({row["run_id"] for row in runs}) == 4

    snapshot = tmp_path / "data" / "snapshots" / "ktype_mapping_all.tsv"
    header, rows = read_tsv(snapshot)
    rows[0]["Notes"] = "conflicting historical snapshot"
    write_tsv(snapshot, MAPPING_COLUMNS, rows)
    preserved = snapshot.read_bytes()
    with pytest.raises(MergeConflictError, match="old snapshot preserved"):
        merge_batch(batch_id, database)
    assert snapshot.read_bytes() == preserved


def test_retry_pending_only_requeues_retryable_results(
    isolated_batches: Path, tmp_path: Path
) -> None:
    batch_id = "runner_pending"
    input_path = tmp_path / "pending.tsv"
    database = tmp_path / "data" / "fitment.sqlite"
    write_tsv(input_path, INPUT_COLUMNS, [_row("P001")])
    run_batch(batch_id=batch_id, input_path=input_path, database_path=database)
    directory = isolated_batches / batch_id
    queue = read_queue_jsonl(directory / "research_queue.jsonl")
    pending = _pending(batch_id, queue[0].cluster_id)
    write_jsonl(directory / "research_results.jsonl", [pending])

    reviewed = run_batch(batch_id=batch_id, database_path=database)
    first_retry = retry_pending(batch_id=batch_id, max_attempts=1)
    assert reviewed["outcome"] == "PENDING_REVIEW"
    assert (directory / "audit_report.json").exists()
    assert first_retry["retry_requested"] == 1
    assert first_retry["next_retry_at"]
    assert read_results_jsonl(directory / "research_results.jsonl") == []

    write_jsonl(directory / "research_results.jsonl", [pending])
    exhausted = retry_pending(batch_id=batch_id, max_attempts=1)
    retained = read_results_jsonl(directory / "research_results.jsonl")
    assert exhausted["retry_exhausted"] == 1
    assert len(retained) == 1

    nonretryable = {
        **pending,
        "failure_stage": "WIDTH_BASIS",
        "reason": "Width basis is unresolved.",
        "retryable": True,
    }
    write_jsonl(directory / "research_results.jsonl", [nonretryable])
    blocked = retry_pending(batch_id=batch_id)
    assert blocked["retry_requested"] == 0
    assert len(read_results_jsonl(directory / "research_results.jsonl")) == 1


def test_one_ktype_can_expand_to_multiple_physical_branches(
    isolated_batches: Path, tmp_path: Path
) -> None:
    batch_id = "runner_multi_branch"
    input_path = tmp_path / "multi.tsv"
    database = tmp_path / "data" / "fitment.sqlite"
    write_tsv(input_path, INPUT_COLUMNS, [_row("F001")])

    waiting = run_batch(batch_id=batch_id, input_path=input_path, database_path=database)
    directory = isolated_batches / batch_id
    queue = read_queue_jsonl(directory / "research_queue.jsonl")
    assert waiting["outcome"] == "WAITING_RESEARCH"

    common = {
        "normalized_body_style": "SEDAN",
        "doors": [4],
        "member_ktypes": ["F001"],
        "width_basis": "WITHOUT_MIRRORS",
        "dimension_source": "Synthetic multi-branch contract page",
        "source_url": "https://example.test/multi-branch-spec",
    }
    result = {
        "schema_version": "1.0",
        "batch_id": batch_id,
        "cluster_id": queue[0].cluster_id,
        "status": "READY",
        "canonical_make": "Fixture Motors",
        "canonical_model": "Runner Model",
        "generation": "Runner Fixture",
        "branches": [
            {
                **common,
                "branch_key": "pre-facelift",
                "year_start": "2000-01",
                "year_end": "2000-12",
                "facelift_stage": "pre-facelift",
                "length_mm": 2100,
                "width_mm": 2200,
                "height_mm": 2300,
            },
            {
                **common,
                "branch_key": "facelift",
                "year_start": "2001-01",
                "year_end": "2001-12",
                "facelift_stage": "facelift",
                "length_mm": 2100,
                "width_mm": 2200,
                "height_mm": 2290,
            },
        ],
    }
    write_jsonl(directory / "research_results.jsonl", [result])

    completed = run_batch(batch_id=batch_id, database_path=database)
    header, mappings = read_tsv(directory / "ktype_mapping.tsv")
    assert completed["outcome"] == "COMPLETE"
    assert completed["new_dimension_groups"] == 2
    assert completed["new_mappings"] == 2
    assert completed["skipped_results"] == 0
    assert header == MAPPING_COLUMNS
    assert len(mappings) == 2
    assert {row["Ktype"] for row in mappings} == {"F001"}
    assert len({row["DIMENSION_GROUP_ID"] for row in mappings}) == 2
