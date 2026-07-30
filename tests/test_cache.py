from __future__ import annotations

import sqlite3
from pathlib import Path

import fitment.database
import fitment.workflow
from fitment.cache import record_boundary_candidate, resolve_exact_cache
from fitment.contracts import read_queue_jsonl
from fitment.database import connect_database, migrate_database, table_counts
from fitment.io_utils import read_tsv, write_jsonl, write_tsv
from fitment.settings import INPUT_COLUMNS
from fitment.workflow import build_batch, prepare_batch


def _input_row(ktype: str, variant: str) -> dict[str, str]:
    return {
        "Make": "Fixture Motors",
        "Model": "Cache Model",
        "VariantName": variant,
        "BodyStyle": "Sedan",
        "DriveType": "Fixture",
        "Energy": "Fixture",
        "EngineOutputKW": "10",
        "EngineOutputHP": "14",
        "Product Start Month-Year": "Jan 2000",
        "Product End Month-Year": "Dec 2001",
        "LastProcessedDate": "2024-03-01",
        "Ktype": ktype,
    }


def test_migrations_are_idempotent(isolated_batches: Path) -> None:
    database = fitment.workflow.DEFAULT_DB_PATH

    first = migrate_database(database)
    second = migrate_database(database)
    counts = table_counts(database)

    assert first["migrations_applied"] == 3
    assert first["version"] == 3
    assert second["migrations_applied"] == 0
    assert counts["schema_migrations"] == 3
    assert counts["source_registry"] == 3
    assert counts["model_aliases"] == 3


def test_existing_database_is_backed_up_before_first_migration(
    isolated_batches: Path, tmp_path: Path, monkeypatch
) -> None:
    database = fitment.workflow.DEFAULT_DB_PATH
    database.parent.mkdir(parents=True, exist_ok=True)
    legacy = sqlite3.connect(database)
    try:
        legacy.execute("CREATE TABLE legacy_marker(value TEXT)")
        legacy.execute("INSERT INTO legacy_marker VALUES ('before-migration')")
        legacy.commit()
    finally:
        legacy.close()
    monkeypatch.setattr(fitment.database, "PROJECT_ROOT", tmp_path)

    result = migrate_database(database)
    backup = Path(result["backup"])
    backup_connection = sqlite3.connect(backup)
    try:
        marker = backup_connection.execute("SELECT value FROM legacy_marker").fetchone()[0]
        migration_table = backup_connection.execute(
            """
            SELECT COUNT(*) FROM sqlite_master
            WHERE type = 'table' AND name = 'schema_migrations'
            """
        ).fetchone()[0]
    finally:
        backup_connection.close()

    assert backup.exists()
    assert marker == "before-migration"
    assert migration_table == 0


def test_exact_locked_cache_hit_skips_research_queue(
    isolated_batches: Path, tmp_path: Path
) -> None:
    first_input = tmp_path / "first.tsv"
    write_tsv(
        first_input,
        INPUT_COLUMNS,
        [_input_row("C001", "Engine A"), _input_row("C002", "Engine B")],
    )
    prepare_batch(first_input, "cache_seed")
    first_directory = isolated_batches / "cache_seed"
    queue = read_queue_jsonl(first_directory / "research_queue.jsonl")
    assert len(queue) == 1
    write_jsonl(
        first_directory / "research_results.jsonl",
        [
            {
                "schema_version": "1.0",
                "batch_id": "cache_seed",
                "cluster_id": queue[0].cluster_id,
                "status": "READY",
                "canonical_make": "Fixture Motors",
                "canonical_model": "Cache Model",
                "generation": "Cache Fixture",
                "branches": [
                    {
                        "branch_key": "base",
                        "normalized_body_style": "SEDAN",
                        "doors": [4],
                        "length_mm": 1100,
                        "width_mm": 1200,
                        "height_mm": 1300,
                        "width_basis": "WITHOUT_MIRRORS",
                        "dimension_source": "Synthetic cache contract page",
                        "source_url": "https://example.test/cache-spec",
                    }
                ],
            }
        ],
    )
    first_build = build_batch("cache_seed")
    _, first_dimensions = read_tsv(first_directory / "dimension_groups.tsv")

    second_input = tmp_path / "second.tsv"
    write_tsv(second_input, INPUT_COLUMNS, [_input_row("C003", "Engine C")])
    prepared = prepare_batch(second_input, "cache_hit")
    second_directory = isolated_batches / "cache_hit"
    second_queue = read_queue_jsonl(second_directory / "research_queue.jsonl")
    _, plan = read_tsv(second_directory / "cluster_plan.tsv")
    second_build = build_batch("cache_hit")
    repeated_build = build_batch("cache_hit")
    _, mappings = read_tsv(second_directory / "ktype_mapping.tsv")

    database = fitment.workflow.DEFAULT_DB_PATH
    connection = connect_database(database)
    try:
        audit_count = connection.execute(
            """
            SELECT COUNT(*) FROM cache_audit_log
            WHERE batch_id = 'cache_hit' AND event_type = 'EXACT_CACHE_HIT'
            """
        ).fetchone()[0]
        source_attempts = connection.execute(
            "SELECT SUM(attempt_count) FROM source_usage_stats"
        ).fetchone()[0]
    finally:
        connection.close()

    assert first_build["new_dimension_groups"] == 1
    assert len(first_dimensions) == 1
    assert prepared["exact_cache_hits"] == 1
    assert prepared["research_queued"] == 0
    assert second_queue == []
    assert plan[0]["cache_status"] == "EXACT"
    assert second_build["exact_cache_hits"] == 1
    assert repeated_build["mapping_rows"] == 1
    assert mappings[0]["IterationStatus"] == "READY"
    assert mappings[0]["DIMENSION_GROUP_ID"] == first_dimensions[0]["DIMENSION_GROUP_ID"]
    assert audit_count == 1
    assert source_attempts == 1


def test_low_confidence_boundary_never_becomes_exact_cache(
    isolated_batches: Path,
) -> None:
    database = fitment.workflow.DEFAULT_DB_PATH
    migrate_database(database)
    connection = connect_database(database)
    family_key = "fixture motors|candidate model||sedan"
    try:
        record_boundary_candidate(
            connection,
            batch_id="candidate",
            family_key=family_key,
            branch_key="possible-4d",
            canonical_make="Fixture Motors",
            canonical_model="Candidate Model",
            generation="",
            normalized_body_style="SEDAN",
            doors=4,
            source_name="Unverified candidate",
            source_url="https://example.test/candidate",
        )

        resolution = resolve_exact_cache(connection, family_key, "2000-01", "2001-12")
    finally:
        connection.close()

    assert resolution.status == "BOUNDARY_CANDIDATE"
    assert not resolution.exact
