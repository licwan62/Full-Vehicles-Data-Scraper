from __future__ import annotations

from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[2]
CONFIG_DIR = PROJECT_ROOT / "config"
BATCHES_DIR = PROJECT_ROOT / "batches"

INPUT_COLUMNS = [
    "Make",
    "Model",
    "VariantName",
    "BodyStyle",
    "DriveType",
    "Energy",
    "EngineOutputKW",
    "EngineOutputHP",
    "Product Start Month-Year",
    "Product End Month-Year",
    "LastProcessedDate",
    "Ktype",
]

NORMALIZED_COLUMNS = [
    *INPUT_COLUMNS,
    "CanonicalMake",
    "CanonicalModel",
    "GenerationCandidate",
    "NormalizedBodyStyle",
    "ProductionStart",
    "ProductionEnd",
    "FamilyKey",
    "ClusterId",
]

CLUSTER_COLUMNS = [
    "cluster_id",
    "family_key",
    "physical_signature_candidate",
    "member_ktypes",
    "production_start",
    "production_end",
    "cache_status",
    "cache_candidate",
    "research_status",
    "research_questions",
]

MAPPING_COLUMNS = [
    "id",
    "Ktype",
    "NormalizedBodyStyle",
    "Generation",
    "BodyCode",
    "Doors",
    "DIMENSION_GROUP_ID",
    "MatchConfidence",
    "Notes",
    "IterationStatus",
]

DIMENSION_COLUMNS = [
    "DIMENSION_GROUP_ID",
    "LengthMM",
    "WidthMM",
    "HeightMM",
    "DimensionSource",
    "SourceURL",
]


def batch_dir(batch_id: str) -> Path:
    return BATCHES_DIR / batch_id
