from __future__ import annotations

import json
from collections.abc import Iterable
from pathlib import Path
from typing import Annotated, Literal

from pydantic import (
    AnyHttpUrl,
    BaseModel,
    ConfigDict,
    Field,
    TypeAdapter,
    ValidationError,
    field_validator,
    model_validator,
)

FailureStage = Literal[
    "ALIAS_RESOLUTION",
    "GENERATION_BOUNDARY",
    "BODY_BRANCH",
    "SOURCE_DISCOVERY",
    "PAGE_ACCESS",
    "PDF_ACCESS",
    "DIMENSION_EXTRACTION",
    "WIDTH_BASIS",
    "SOURCE_CONFLICT",
    "CACHE_CONFLICT",
    "CONTRACT_VALIDATION",
]


class StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class ResearchQueueItem(StrictModel):
    schema_version: Literal["1.0"] = "1.0"
    batch_id: str = Field(min_length=1)
    cluster_id: str = Field(min_length=1)
    canonical_make: str = Field(min_length=1)
    canonical_model: str = Field(min_length=1)
    generation_candidate: str = ""
    normalized_body_style: str = Field(min_length=1)
    member_ktypes: list[str] = Field(min_length=1)
    production_start: str = ""
    production_end: str = ""
    known_boundaries: list[dict[str, object]] = Field(default_factory=list)
    cache_candidates: list[dict[str, object]] = Field(default_factory=list)
    research_questions: list[str] = Field(min_length=1)
    preferred_sources: list[str] = Field(default_factory=list)
    status: Literal["QUEUED"] = "QUEUED"

    @field_validator("member_ktypes")
    @classmethod
    def validate_ktypes(cls, values: list[str]) -> list[str]:
        if any(not value for value in values):
            raise ValueError("Ktype values must be non-empty text")
        if len(set(values)) != len(values):
            raise ValueError("member_ktypes must be unique")
        return values


class ResearchBranch(StrictModel):
    branch_key: str = Field(min_length=1, pattern=r"^[A-Za-z0-9][A-Za-z0-9._-]*$")
    member_ktypes: list[str] = Field(default_factory=list)
    normalized_body_style: str = Field(min_length=1)
    doors: list[int] = Field(min_length=1)
    year_start: str = ""
    year_end: str = ""
    facelift_stage: str = ""
    body_code: str = ""
    wheelbase_class: str = ""
    roof_class: str = ""
    cab_class: str = ""
    bed_class: str = ""
    rear_wheel_class: str = ""
    widebody_class: str = ""
    external_package: str = ""
    length_mm: int = Field(gt=0)
    width_mm: int = Field(gt=0)
    height_mm: int = Field(gt=0)
    width_basis: Literal["WITHOUT_MIRRORS"]
    dimension_source: str = Field(min_length=3)
    source_url: AnyHttpUrl

    @field_validator("doors")
    @classmethod
    def validate_doors(cls, values: list[int]) -> list[int]:
        if len(set(values)) != len(values):
            raise ValueError("doors must be unique")
        if any(value < 1 or value > 6 for value in values):
            raise ValueError("doors must be between 1 and 6")
        return sorted(values)

    @field_validator("member_ktypes")
    @classmethod
    def validate_branch_ktypes(cls, values: list[str]) -> list[str]:
        if any(not value for value in values):
            raise ValueError("member_ktypes values must be non-empty")
        if len(set(values)) != len(values):
            raise ValueError("member_ktypes must be unique")
        return values


class ReadyResearchResult(StrictModel):
    schema_version: Literal["1.0"] = "1.0"
    batch_id: str = Field(min_length=1)
    cluster_id: str = Field(min_length=1)
    status: Literal["READY"]
    canonical_make: str = Field(min_length=1)
    canonical_model: str = Field(min_length=1)
    generation: str = ""
    body_code: str = ""
    branches: list[ResearchBranch] = Field(min_length=1)
    notes: str = ""

    @model_validator(mode="after")
    def unique_branch_keys(self) -> ReadyResearchResult:
        keys = [branch.branch_key for branch in self.branches]
        if len(keys) != len(set(keys)):
            raise ValueError("branch_key values must be unique")
        return self


class PendingResearchResult(StrictModel):
    schema_version: Literal["1.0"] = "1.0"
    batch_id: str = Field(min_length=1)
    cluster_id: str = Field(min_length=1)
    status: Literal["PENDING"]
    failure_stage: FailureStage
    reason: str = Field(min_length=1)
    candidate_urls: list[AnyHttpUrl] = Field(default_factory=list)
    retryable: bool


ResearchResult = Annotated[
    ReadyResearchResult | PendingResearchResult,
    Field(discriminator="status"),
]
RESEARCH_RESULT_ADAPTER = TypeAdapter(ResearchResult)


class JsonlContractError(ValueError):
    pass


def _validation_message(line_number: int, error: ValidationError) -> str:
    messages: list[str] = []
    for item in error.errors(include_url=False):
        location = ".".join(str(part) for part in item["loc"]) or "<root>"
        messages.append(f"line {line_number}, field {location}: {item['msg']}")
    return "; ".join(messages)


def read_queue_jsonl(path: Path) -> list[ResearchQueueItem]:
    return _read_jsonl(path, ResearchQueueItem.model_validate)


def read_results_jsonl(path: Path) -> list[ReadyResearchResult | PendingResearchResult]:
    return _read_jsonl(path, RESEARCH_RESULT_ADAPTER.validate_python)


def _read_jsonl(path: Path, validator: object) -> list[object]:
    if not path.exists():
        raise JsonlContractError(f"{path}: file does not exist")
    results: list[object] = []
    with path.open("r", encoding="utf-8") as handle:
        for line_number, raw_line in enumerate(handle, start=1):
            if not raw_line.strip():
                continue
            try:
                value = json.loads(raw_line)
            except json.JSONDecodeError as error:
                raise JsonlContractError(
                    f"line {line_number}: invalid JSON at column {error.colno}: {error.msg}"
                ) from error
            try:
                results.append(validator(value))  # type: ignore[operator]
            except ValidationError as error:
                raise JsonlContractError(_validation_message(line_number, error)) from error
    return results


def dump_json_schema(path: Path, schema: dict[str, object]) -> None:
    path.write_text(
        json.dumps(schema, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )


def iter_contract_schemas() -> Iterable[tuple[str, dict[str, object]]]:
    yield "research_queue.schema.json", ResearchQueueItem.model_json_schema()
    yield "research_result.schema.json", RESEARCH_RESULT_ADAPTER.json_schema()
