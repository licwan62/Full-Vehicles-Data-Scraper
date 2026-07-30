from __future__ import annotations

PHYSICAL_FIELDS = (
    "body_code",
    "doors",
    "facelift_stage",
    "wheelbase_class",
    "roof_class",
    "cab_class",
    "bed_class",
    "rear_wheel_class",
    "widebody_class",
    "external_package",
)


def family_key(
    canonical_make: str,
    canonical_model: str,
    generation: str,
    normalized_body_style: str,
) -> str:
    """Build the engine-independent family key."""
    return "|".join(
        (
            canonical_make.strip(),
            canonical_model.strip(),
            generation.strip(),
            normalized_body_style.strip().upper(),
        )
    ).casefold()


def physical_signature(
    family: str,
    *,
    body_code: str = "",
    doors: int | str | None = None,
    facelift_stage: str = "",
    wheelbase_class: str = "",
    roof_class: str = "",
    cab_class: str = "",
    bed_class: str = "",
    rear_wheel_class: str = "",
    widebody_class: str = "",
    external_package: str = "",
) -> str:
    """Build a stable physical signature without drivetrain attributes."""
    values = (
        body_code,
        "" if doors is None else str(doors),
        facelift_stage,
        wheelbase_class,
        roof_class,
        cab_class,
        bed_class,
        rear_wheel_class,
        widebody_class,
        external_package,
    )
    return "|".join((family, *(value.strip().casefold() for value in values)))
