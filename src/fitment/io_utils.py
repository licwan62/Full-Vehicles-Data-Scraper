from __future__ import annotations

import csv
import json
import os
import tempfile
from collections.abc import Iterable, Sequence
from pathlib import Path
from typing import Any


def _atomic_replace(path: Path, content_writer: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    descriptor, temporary_name = tempfile.mkstemp(
        dir=path.parent, prefix=f".{path.name}.", suffix=".tmp"
    )
    temporary_path = Path(temporary_name)
    try:
        with os.fdopen(descriptor, "w", encoding="utf-8", newline="") as handle:
            content_writer(handle)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temporary_path, path)
    except BaseException:
        temporary_path.unlink(missing_ok=True)
        raise


def write_tsv(path: Path, columns: Sequence[str], rows: Iterable[dict[str, Any]]) -> None:
    materialized = list(rows)

    def writer(handle: Any) -> None:
        output = csv.DictWriter(
            handle,
            fieldnames=list(columns),
            delimiter="\t",
            lineterminator="\n",
            extrasaction="ignore",
        )
        output.writeheader()
        for row in materialized:
            output.writerow({column: row.get(column, "") for column in columns})

    _atomic_replace(path, writer)


def read_tsv(path: Path) -> tuple[list[str], list[dict[str, str]]]:
    with path.open("r", encoding="utf-8-sig", newline="") as handle:
        reader = csv.DictReader(handle, delimiter="\t")
        if reader.fieldnames is None:
            raise ValueError(f"{path}: missing TSV header")
        return list(reader.fieldnames), [dict(row) for row in reader]


def write_json(path: Path, value: Any) -> None:
    def writer(handle: Any) -> None:
        json.dump(value, handle, ensure_ascii=False, indent=2, sort_keys=True)
        handle.write("\n")

    _atomic_replace(path, writer)


def write_jsonl(path: Path, values: Iterable[Any]) -> None:
    materialized = list(values)

    def writer(handle: Any) -> None:
        for value in materialized:
            if hasattr(value, "model_dump"):
                value = value.model_dump(mode="json", exclude_none=True)
            handle.write(json.dumps(value, ensure_ascii=False, sort_keys=True))
            handle.write("\n")

    _atomic_replace(path, writer)


def write_text(path: Path, value: str) -> None:
    def writer(handle: Any) -> None:
        handle.write(value)

    _atomic_replace(path, writer)
