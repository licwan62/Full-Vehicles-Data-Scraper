from __future__ import annotations

import json
from pathlib import Path

from fitment.cluster import cluster_rows
from fitment.ingest import read_input
from fitment.normalize import normalize_rows

FIXTURE = Path(__file__).parent / "fixtures" / "opel_sample.tsv"


def test_engine_variants_collapse_to_physical_body_candidates() -> None:
    _, clusters = cluster_rows(normalize_rows(read_input(FIXTURE)))
    members = [set(json.loads(cluster["member_ktypes"])) for cluster in clusters]

    assert len(clusters) == 3
    assert {"19113", "19116", "19117", "19119"} in members
    assert {"19115", "19118", "19120"} in members
    assert {"19111"} in members
