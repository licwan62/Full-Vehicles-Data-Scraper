from __future__ import annotations

import hashlib
import json
import re
from collections import defaultdict


def _slug(value: str, limit: int = 44) -> str:
    slug = re.sub(r"[^A-Za-z0-9]+", "-", value.upper()).strip("-")
    return (slug or "UNKNOWN")[:limit].rstrip("-")


def _cluster_id(family_key: str) -> str:
    digest = hashlib.sha256(family_key.encode("utf-8")).hexdigest()[:8].upper()
    return f"CL-{_slug(family_key)}-{digest}"


def cluster_rows(
    rows: list[dict[str, str]],
) -> tuple[list[dict[str, str]], list[dict[str, str]]]:
    grouped: dict[str, list[dict[str, str]]] = defaultdict(list)
    for row in rows:
        grouped[row["FamilyKey"]].append(row)

    plan: list[dict[str, str]] = []
    enriched: list[dict[str, str]] = []
    for family_key in sorted(grouped):
        members = grouped[family_key]
        cluster_id = _cluster_id(family_key)
        ktypes = sorted(member["Ktype"] for member in members)
        starts = [member["ProductionStart"] for member in members if member["ProductionStart"]]
        ends = [member["ProductionEnd"] for member in members if member["ProductionEnd"]]
        questions = [
            "Confirm generation and physical body boundaries",
            "Confirm door/facelift variants that change exterior dimensions",
            "Obtain length, width without mirrors, and height from one direct source",
        ]
        plan.append(
            {
                "cluster_id": cluster_id,
                "family_key": family_key,
                "physical_signature_candidate": family_key,
                "member_ktypes": json.dumps(ktypes, ensure_ascii=False),
                "production_start": min(starts) if starts else "",
                "production_end": max(ends) if ends else "",
                "cache_status": "NOT_IMPLEMENTED_PHASE_1",
                "cache_candidate": "",
                "research_status": "QUEUED",
                "research_questions": json.dumps(questions, ensure_ascii=False),
            }
        )
        for member in members:
            enriched.append({**member, "ClusterId": cluster_id})
    enriched.sort(key=lambda item: item["Ktype"])
    return enriched, plan
