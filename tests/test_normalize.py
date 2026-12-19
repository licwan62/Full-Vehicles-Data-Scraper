from __future__ import annotations

from pathlib import Path

import pytest

from fitment.ingest import read_input
from fitment.normalize import normalize_month_year, normalize_rows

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


def test_dash_month_year_is_normalized_as_unknown() -> None:
    assert normalize_month_year("-") == ""
    assert normalize_month_year("  -  ") == ""


def test_other_invalid_month_year_is_rejected() -> None:
    with pytest.raises(ValueError, match="invalid month-year"):
        normalize_month_year("unknown")
