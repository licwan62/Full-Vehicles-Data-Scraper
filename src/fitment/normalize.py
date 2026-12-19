from __future__ import annotations

import re
from datetime import datetime
from pathlib import Path
from typing import Any

import yaml

from fitment.settings import CONFIG_DIR
from fitment.signatures import family_key as build_family_key

_SPACE_RE = re.compile(r"\s+")


def compact(value: str) -> str:
    return _SPACE_RE.sub(" ", value.strip())


def _load_yaml(path: Path) -> dict[str, Any]:
    with path.open("r", encoding="utf-8") as handle:
        return yaml.safe_load(handle) or {}


def normalize_month_year(value: str) -> str:
    value = compact(value)
    if not value or value == "-":
        return ""
    try:
        return datetime.strptime(value, "%b %Y").strftime("%Y-%m")
    except ValueError as error:
        raise ValueError(f"invalid month-year {value!r}; expected e.g. 'Sep 2005'") from error


def normalize_rows(
    rows: list[dict[str, str]], config_dir: Path = CONFIG_DIR
) -> list[dict[str, str]]:
    aliases = _load_yaml(config_dir / "aliases.yaml")
    rules = _load_yaml(config_dir / "normalization_rules.yaml")
    make_aliases = {
        compact(str(key)).casefold(): compact(str(value))
        for key, value in aliases.get("make_aliases", {}).items()
    }
    model_aliases = {
        compact(str(key)).casefold(): value
        for key, value in aliases.get("model_aliases", {}).items()
    }
    body_aliases = {
        compact(str(key)).casefold(): compact(str(value)).upper()
        for key, value in rules.get("body_style_aliases", {}).items()
    }

    normalized: list[dict[str, str]] = []
    for row in rows:
        raw_make = compact(row["Make"])
        raw_model = compact(row["Model"])
        canonical_make = make_aliases.get(raw_make.casefold(), raw_make)
        model_rule = model_aliases.get(f"{canonical_make}|{raw_model}".casefold(), {})
        canonical_model = compact(str(model_rule.get("canonical_model", raw_model)))
        generation = compact(str(model_rule.get("generation", "")))
        body_key = compact(row["BodyStyle"]).casefold()
        body_style = body_aliases.get(body_key, compact(row["BodyStyle"]).upper())
        production_start = normalize_month_year(row["Product Start Month-Year"])
        production_end = normalize_month_year(row["Product End Month-Year"])
        if production_start and production_end and production_start > production_end:
            raise ValueError(f"Ktype {row['Ktype']}: production start is after production end")
        normalized_family_key = build_family_key(
            canonical_make, canonical_model, generation, body_style
        )
        normalized.append(
            {
                **row,
                "CanonicalMake": canonical_make,
                "CanonicalModel": canonical_model,
                "GenerationCandidate": generation,
                "NormalizedBodyStyle": body_style,
                "ProductionStart": production_start,
                "ProductionEnd": production_end,
                "FamilyKey": normalized_family_key,
            }
        )
    return normalized
