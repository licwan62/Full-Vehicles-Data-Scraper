from __future__ import annotations

from pathlib import Path

import pytest

from fitment.contracts import JsonlContractError, read_results_jsonl


def test_jsonl_error_contains_line_and_field(tmp_path: Path) -> None:
    path = tmp_path / "results.jsonl"
    path.write_text(
        '{"schema_version":"1.0","batch_id":"b","cluster_id":"c","status":"READY",'
        '"canonical_make":"Fixture Motors","canonical_model":"Mock 1","branches":['
        '{"branch_key":"base","normalized_body_style":"SEDAN","doors":[4],'
        '"length_mm":1,"width_mm":2,"height_mm":3,"width_basis":"UNKNOWN",'
        '"dimension_source":"Fixture contract source",'
        '"source_url":"https://example.test/spec"}]}\n',
        encoding="utf-8",
    )

    with pytest.raises(JsonlContractError) as captured:
        read_results_jsonl(path)

    assert "line 1" in str(captured.value)
    assert "width_basis" in str(captured.value)
