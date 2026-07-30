from __future__ import annotations

import hashlib
import re


def _slug(value: str, limit: int) -> str:
    output = re.sub(r"[^A-Za-z0-9]+", "-", value.upper()).strip("-")
    return (output or "UNKNOWN")[:limit].rstrip("-")


def dimension_group_id(canonical_make: str, canonical_model: str, physical_signature: str) -> str:
    digest = hashlib.sha256(physical_signature.encode("utf-8")).hexdigest()[:12].upper()
    return f"DG-{_slug(canonical_make, 12)}-{_slug(canonical_model, 18)}-{digest}"


def boundary_id(physical_signature: str) -> str:
    digest = hashlib.sha256(physical_signature.encode("utf-8")).hexdigest()[:16].upper()
    return f"BD-{digest}"


def mapping_id(ktype: str, physical_signature: str) -> str:
    digest = hashlib.sha256(physical_signature.encode("utf-8")).hexdigest()[:12].upper()
    return f"{ktype}-{digest}"


def pending_mapping_id(ktype: str, family_key: str) -> str:
    digest = hashlib.sha256(family_key.encode("utf-8")).hexdigest()[:10].upper()
    return f"{ktype}-PENDING-{digest}"
