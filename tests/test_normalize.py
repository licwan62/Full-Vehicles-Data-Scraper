from __future__ import annotations

from pathlib import Path

from fitment.ingest import read_input
from fitment.normalize import normalize_rows

FIXTURE = Path(__file__).parent / "fixtures" / "opel_sample.tsv"


def test_aliases_and_dates_are_normalized() -> None:
    rows = normalize_rows(read_input(FIXTURE))
    astra_wagon = next(row for row in rows if row["Ktype"] == "19115")

    assert astra_wagon["CanonicalMake"] == "Opel"
    assert astra_wagon["CanonicalModel"] == "Astra"
    assert astra_wagon["GenerationCandidate"] == "H"
    assert astra_wagon["NormalizedBodyStyle"] == "WAGON"
    assert astra_wagon["ProductionStart"] == "2005-08"
    assert astra_wagon["ProductionEnd"] == "2010-10"
