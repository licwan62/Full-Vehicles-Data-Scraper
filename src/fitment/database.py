from __future__ import annotations

import json
import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import yaml

from fitment.migrations import MIGRATIONS
from fitment.settings import CONFIG_DIR, PROJECT_ROOT

DEFAULT_DB_PATH = PROJECT_ROOT / "data" / "fitment.sqlite"


def utc_now() -> str:
    return datetime.now(UTC).replace(microsecond=0).isoformat()


def connect_database(path: Path = DEFAULT_DB_PATH) -> sqlite3.Connection:
    path.parent.mkdir(parents=True, exist_ok=True)
    connection = sqlite3.connect(path, timeout=30)
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA foreign_keys = ON")
    connection.execute("PRAGMA busy_timeout = 30000")
    connection.execute("PRAGMA journal_mode = WAL")
    return connection


@contextmanager
def transaction(connection: sqlite3.Connection) -> Iterator[sqlite3.Connection]:
    connection.execute("BEGIN IMMEDIATE")
    try:
        yield connection
    except BaseException:
        connection.rollback()
        raise
    else:
        connection.commit()


def _backup_before_migration(path: Path) -> Path:
    return backup_database(path, "pre-migration")


def backup_database(path: Path = DEFAULT_DB_PATH, label: str = "manual") -> Path:
    """Create a consistent SQLite backup using the online backup API."""
    if not path.exists():
        raise FileNotFoundError(f"database does not exist: {path}")
    backup_dir = PROJECT_ROOT / "data" / "backups"
    backup_dir.mkdir(parents=True, exist_ok=True)
    safe_label = "".join(
        character if character.isalnum() or character in "-_" else "-" for character in label
    ).strip("-")
    timestamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%S%fZ")
    backup = backup_dir / f"{path.stem}-{safe_label or 'backup'}-{timestamp}{path.suffix}"
    source = sqlite3.connect(path)
    destination = sqlite3.connect(backup)
    try:
        source.backup(destination)
    finally:
        destination.close()
        source.close()
    return backup


def migrate_database(path: Path = DEFAULT_DB_PATH) -> dict[str, Any]:
    existed_with_data = path.exists() and path.stat().st_size > 0
    applied: set[int] = set()
    if existed_with_data:
        inspection = sqlite3.connect(path)
        try:
            has_migration_table = inspection.execute(
                """
                SELECT 1 FROM sqlite_master
                WHERE type = 'table' AND name = 'schema_migrations'
                """
            ).fetchone()
            if has_migration_table:
                applied = {
                    row[0] for row in inspection.execute("SELECT version FROM schema_migrations")
                }
        finally:
            inspection.close()
    pending = [migration for migration in MIGRATIONS if migration[0] not in applied]
    backup = _backup_before_migration(path) if pending and existed_with_data else None

    connection = connect_database(path)
    try:
        connection.execute(
            """
            CREATE TABLE IF NOT EXISTS schema_migrations (
                version INTEGER PRIMARY KEY,
                name TEXT NOT NULL,
                applied_at TEXT NOT NULL
            )
            """
        )
        connection.commit()
        for version, name, sql in pending:
            with transaction(connection):
                for statement in sql.split(";"):
                    if statement.strip():
                        connection.execute(statement)
                connection.execute(
                    "INSERT INTO schema_migrations(version, name, applied_at) VALUES (?, ?, ?)",
                    (version, name, utc_now()),
                )
        seed_reference_data(connection)
        current = connection.execute(
            "SELECT COALESCE(MAX(version), 0) AS version FROM schema_migrations"
        ).fetchone()["version"]
        return {
            "database": str(path),
            "version": current,
            "migrations_applied": len(pending),
            "backup": str(backup) if backup else "",
        }
    finally:
        connection.close()


def seed_reference_data(connection: sqlite3.Connection) -> None:
    source_config = (
        yaml.safe_load((CONFIG_DIR / "source_registry.yaml").read_text(encoding="utf-8")) or {}
    )
    alias_config = yaml.safe_load((CONFIG_DIR / "aliases.yaml").read_text(encoding="utf-8")) or {}
    now = utc_now()
    with transaction(connection):
        for source in source_config.get("sources", []):
            connection.execute(
                """
                INSERT INTO source_registry(
                    source_id, source_name, domain, priority, preferred_for,
                    market_scope, year_strength, body_type_strength,
                    width_basis_reliability, requires_crosscheck, enabled
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(source_id) DO UPDATE SET
                    source_name=excluded.source_name,
                    domain=excluded.domain,
                    priority=excluded.priority,
                    preferred_for=excluded.preferred_for,
                    market_scope=excluded.market_scope,
                    year_strength=excluded.year_strength,
                    body_type_strength=excluded.body_type_strength,
                    width_basis_reliability=excluded.width_basis_reliability,
                    requires_crosscheck=excluded.requires_crosscheck,
                    enabled=excluded.enabled
                """,
                (
                    source["source_id"],
                    source["source_name"],
                    source.get("domain", ""),
                    int(source["priority"]),
                    json.dumps(source.get("preferred_for", []), ensure_ascii=False),
                    source.get("market_scope", ""),
                    source.get("year_strength", ""),
                    source.get("body_type_strength", ""),
                    source.get("width_basis_reliability", ""),
                    int(bool(source.get("requires_crosscheck", False))),
                    int(bool(source.get("enabled", True))),
                ),
            )
            connection.execute(
                "INSERT OR IGNORE INTO source_usage_stats(source_id) VALUES (?)",
                (source["source_id"],),
            )
        for alias_key, model in alias_config.get("model_aliases", {}).items():
            canonical_make = alias_key.split("|", maxsplit=1)[0].strip().title()
            connection.execute(
                """
                INSERT INTO model_aliases(
                    alias_key, canonical_make, canonical_model, generation, source, updated_at
                ) VALUES (?, ?, ?, ?, 'config', ?)
                ON CONFLICT(alias_key) DO UPDATE SET
                    canonical_make=excluded.canonical_make,
                    canonical_model=excluded.canonical_model,
                    generation=excluded.generation,
                    updated_at=excluded.updated_at
                """,
                (
                    alias_key.casefold(),
                    canonical_make,
                    model["canonical_model"],
                    model.get("generation", ""),
                    now,
                ),
            )


def table_counts(path: Path = DEFAULT_DB_PATH) -> dict[str, int]:
    connection = connect_database(path)
    tables = (
        "dimension_groups",
        "body_boundaries",
        "source_registry",
        "source_usage_stats",
        "model_aliases",
        "ktype_mappings",
        "batch_runs",
        "research_audit",
        "cache_audit_log",
        "schema_migrations",
    )
    try:
        return {
            table: connection.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]
            for table in tables
        }
    finally:
        connection.close()
