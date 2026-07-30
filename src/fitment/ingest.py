from __future__ import annotations

import csv
from pathlib import Path

from fitment.settings import INPUT_COLUMNS


class InputError(ValueError):
    pass


def read_input(
    path: Path, start_row: int | None = None, end_row: int | None = None
) -> list[dict[str, str]]:
    if start_row is not None and start_row < 1:
        raise InputError("start-row must be at least 1")
    if end_row is not None and end_row < 1:
        raise InputError("end-row must be at least 1")
    if start_row is not None and end_row is not None and start_row > end_row:
        raise InputError("start-row cannot be greater than end-row")

    try:
        handle = path.open("r", encoding="utf-8-sig", newline="")
    except OSError as error:
        raise InputError(f"cannot read input {path}: {error}") from error

    with handle:
        reader = csv.DictReader(handle, delimiter="\t")
        actual = list(reader.fieldnames or [])
        if actual != INPUT_COLUMNS:
            raise InputError(
                "input header mismatch; expected exactly: " + " | ".join(INPUT_COLUMNS)
            )
        rows: list[dict[str, str]] = []
        seen_ktypes: set[str] = set()
        for data_row_number, raw in enumerate(reader, start=1):
            if start_row is not None and data_row_number < start_row:
                continue
            if end_row is not None and data_row_number > end_row:
                continue
            row = {column: raw.get(column, "") for column in INPUT_COLUMNS}
            ktype = row["Ktype"]
            if not ktype:
                raise InputError(f"data row {data_row_number}: Ktype must be non-empty")
            if ktype in seen_ktypes:
                raise InputError(f"data row {data_row_number}: duplicate Ktype {ktype!r}")
            seen_ktypes.add(ktype)
            if not row["Make"] or not row["Model"] or not row["BodyStyle"]:
                raise InputError(
                    f"data row {data_row_number}: Make, Model, and BodyStyle are required"
                )
            rows.append(row)
    if not rows:
        raise InputError("selected input range contains no rows")
    return rows
