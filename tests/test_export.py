from __future__ import annotations

from pathlib import Path

from fitment.contracts import read_queue_jsonl
from fitment.io_utils import read_tsv, write_jsonl, write_tsv
from fitment.settings import INPUT_COLUMNS
from fitment.workflow import (
    build_batch,
    export_batch,
    prepare_batch,
    validate_built_batch,
)


def test_ready_result_generates_referenced_dimension_group(
    isolated_batches: Path, tmp_path: Path
) -> None:
    input_path = tmp_path / "synthetic_contract_input.tsv"
    rows = [
        {
            "Make": "Fixture Motors",
            "Model": "Mock 1",
            "VariantName": "Engine A",
            "BodyStyle": "Sedan",
            "DriveType": "Fixture",
            "Energy": "Fixture",
            "EngineOutputKW": "10",
            "EngineOutputHP": "14",
            "Product Start Month-Year": "Jan 2000",
            "Product End Month-Year": "Dec 2001",
            "LastProcessedDate": "2024-03-01",
            "Ktype": "0001",
        },
        {
            "Make": "Fixture Motors",
            "Model": "Mock 1",
            "VariantName": "Engine B",
            "BodyStyle": "Sedan",
            "DriveType": "Fixture",
            "Energy": "Fixture",
            "EngineOutputKW": "20",
            "EngineOutputHP": "27",
            "Product Start Month-Year": "Jan 2000",
            "Product End Month-Year": "Dec 2001",
            "LastProcessedDate": "2024-03-01",
            "Ktype": "0002",
        },
    ]
    write_tsv(input_path, INPUT_COLUMNS, rows)
    batch_id = "synthetic_ready"
    prepare_batch(input_path, batch_id)
    directory = isolated_batches / batch_id
    queue = read_queue_jsonl(directory / "research_queue.jsonl")
    assert len(queue) == 1
    write_jsonl(
        directory / "research_results.jsonl",
        [
            {
                "schema_version": "1.0",
                "batch_id": batch_id,
                "cluster_id": queue[0].cluster_id,
                "status": "READY",
                "canonical_make": "Fixture Motors",
                "canonical_model": "Mock 1",
                "generation": "Contract Fixture",
                "body_code": "TEST",
                "branches": [
                    {
                        "branch_key": "base",
                        "normalized_body_style": "SEDAN",
                        "doors": [4],
                        "length_mm": 1000,
                        "width_mm": 1000,
                        "height_mm": 1000,
                        "width_basis": "WITHOUT_MIRRORS",
                        "dimension_source": "Synthetic contract test page",
                        "source_url": "https://example.test/direct-specification",
                    }
                ],
                "notes": "Synthetic values test contract mechanics only.",
            }
        ],
    )

    build_batch(batch_id)
    report = validate_built_batch(batch_id, complete=True)
    mapping_path, dimensions_path = export_batch(batch_id)
    _, mappings = read_tsv(mapping_path)
    _, dimensions = read_tsv(dimensions_path)

    assert report["valid"] and report["complete"]
    assert len(mappings) == 2
    assert {row["Ktype"] for row in mappings} == {"0001", "0002"}
    assert len(dimensions) == 1
    assert {row["DIMENSION_GROUP_ID"] for row in mappings} == {dimensions[0]["DIMENSION_GROUP_ID"]}
