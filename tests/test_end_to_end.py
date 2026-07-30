from __future__ import annotations

from pathlib import Path

from fitment.contracts import read_queue_jsonl
from fitment.io_utils import read_tsv, write_jsonl
from fitment.settings import DIMENSION_COLUMNS, MAPPING_COLUMNS
from fitment.workflow import (
    build_batch,
    export_batch,
    prepare_batch,
    validate_built_batch,
    validate_research,
    verify_export,
)

FIXTURE = Path(__file__).parent / "fixtures" / "opel_sample.tsv"


def test_opel_sample_prepare_and_pending_export(isolated_batches: Path) -> None:
    batch_id = "opel_pending"
    prepared = prepare_batch(FIXTURE, batch_id)
    directory = isolated_batches / batch_id
    queue = read_queue_jsonl(directory / "research_queue.jsonl")
    pending = [
        {
            "schema_version": "1.0",
            "batch_id": batch_id,
            "cluster_id": item.cluster_id,
            "status": "PENDING",
            "failure_stage": "SOURCE_DISCOVERY",
            "reason": "No direct source was supplied to this offline Phase 1 test.",
            "candidate_urls": [],
            "retryable": True,
        }
        for item in queue
    ]
    write_jsonl(directory / "research_results.jsonl", pending)

    research_report = validate_research(batch_id)
    built = build_batch(batch_id)
    report = validate_built_batch(batch_id)
    complete_report = validate_built_batch(batch_id, complete=True)
    mapping_path, dimensions_path = export_batch(batch_id)
    verified = verify_export(batch_id)
    mapping_header, mappings = read_tsv(mapping_path)
    dimension_header, dimensions = read_tsv(dimensions_path)

    assert prepared["input_ktypes"] == 8
    assert prepared["candidate_clusters"] == 3
    assert research_report["valid"]
    assert built["pending_clusters"] == 3
    assert report["valid"] and not report["complete"]
    assert not complete_report["valid"]
    assert "PENDING" in complete_report["errors"][0]
    assert mapping_header == MAPPING_COLUMNS
    assert len(mappings) == 8
    assert all(not row["DIMENSION_GROUP_ID"] for row in mappings)
    assert dimension_header == DIMENSION_COLUMNS
    assert dimensions == []
    assert verified["valid"]
