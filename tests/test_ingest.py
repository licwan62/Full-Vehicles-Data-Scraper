from __future__ import annotations

from pathlib import Path

import pytest

from fitment.ingest import InputError, read_input
from fitment.settings import INPUT_COLUMNS


def test_ktype_is_preserved_as_text(tmp_path: Path) -> None:
    path = tmp_path / "input.tsv"
    values = [
        "Opel",
        "Astra h",
        "fixture",
        "Schrägheck",
        "Frontantrieb",
        "Diesel",
        "66",
        "90",
        "Aug 2005",
        "Oct 2010",
        "2024-03-01",
        "0019113",
    ]
    path.write_text(
        "\t".join(INPUT_COLUMNS) + "\n" + "\t".join(values) + "\n",
        encoding="utf-8",
    )

    rows = read_input(path)

    assert rows[0]["Ktype"] == "0019113"


def test_rejects_non_tab_contract(tmp_path: Path) -> None:
    path = tmp_path / "input.csv"
    path.write_text(",".join(INPUT_COLUMNS) + "\n", encoding="utf-8")

    with pytest.raises(InputError, match="header mismatch"):
        read_input(path)
