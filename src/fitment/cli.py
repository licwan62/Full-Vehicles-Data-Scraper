from __future__ import annotations

import json
import sqlite3
import subprocess
import sys
from pathlib import Path
from typing import Annotated

import typer

from fitment.apply_results import CacheConflictError
from fitment.contracts import (
    JsonlContractError,
    PendingResearchResult,
    read_queue_jsonl,
    read_results_jsonl,
)
from fitment.database import (
    DEFAULT_DB_PATH,
    backup_database,
    connect_database,
    migrate_database,
    table_counts,
)
from fitment.merge import MergeConflictError, merge_batch
from fitment.orchestrator import retry_pending, run_batch
from fitment.run_lock import RunLockError
from fitment.settings import PROJECT_ROOT, batch_dir
from fitment.workflow import (
    apply_batch_results,
    batch_summary,
    build_batch,
    export_batch,
    init_project,
    prepare_batch,
    validate_batch_id,
    validate_built_batch,
    validate_research,
    verify_export,
)

app = typer.Typer(
    name="fitment",
    help="EU Ktype physical-dimension resolver (Phase 3 resumable pipeline).",
    no_args_is_help=True,
    pretty_exceptions_enable=False,
)


def _echo_summary(summary: dict[str, object]) -> None:
    for key, value in summary.items():
        if key not in {"updated_at", "schema_version"}:
            typer.echo(f"{key}: {value}")


def _exit_error(message: str) -> None:
    typer.echo(f"ERROR: {message}", err=True)
    raise typer.Exit(code=1)


@app.command("init-project")
def init_project_command() -> None:
    """Create required directories and refresh committed JSON schemas."""
    written = init_project()
    typer.echo(f"Initialized Phase 3 project; refreshed {len(written)} contract schemas.")


@app.command()
def prepare(
    input: Annotated[Path, typer.Option("--input", exists=True, dir_okay=False)],
    batch_id: Annotated[str, typer.Option("--batch-id")],
    start_row: Annotated[int | None, typer.Option("--start-row", min=1)] = None,
    end_row: Annotated[int | None, typer.Option("--end-row", min=1)] = None,
    database: Annotated[Path, typer.Option("--database")] = DEFAULT_DB_PATH,
) -> None:
    """Normalize selected TSV rows, cluster them, and create a research queue."""
    try:
        summary = prepare_batch(input.resolve(), batch_id, start_row, end_row, database.resolve())
    except (ValueError, OSError, sqlite3.Error) as error:
        _exit_error(str(error))
    _echo_summary(summary)
    typer.echo(f"batch_path: {batch_dir(batch_id)}")


@app.command("queue-show")
def queue_show(
    batch_id: Annotated[str, typer.Option("--batch-id")],
    pending_only: Annotated[bool, typer.Option("--pending-only")] = False,
    max_items: Annotated[int, typer.Option("--max-items", min=1)] = 20,
) -> None:
    """Print a compact view of queued physical-body clusters."""
    try:
        validate_batch_id(batch_id)
    except ValueError as error:
        _exit_error(str(error))
    directory = batch_dir(batch_id)
    try:
        queue = read_queue_jsonl(directory / "research_queue.jsonl")
        results = read_results_jsonl(directory / "research_results.jsonl")
    except (JsonlContractError, OSError) as error:
        _exit_error(str(error))
    result_by_id = {item.cluster_id: item for item in results}
    selected = []
    for item in queue:
        current = result_by_id.get(item.cluster_id)
        if pending_only and current is not None and not isinstance(current, PendingResearchResult):
            continue
        selected.append((item, current))
    typer.echo(f"clusters: {len(selected)} (showing up to {max_items})")
    for item, current in selected[:max_items]:
        status = current.status if current is not None else item.status
        typer.echo(
            f"{item.cluster_id} | {status} | {item.canonical_make} "
            f"{item.canonical_model} | {item.normalized_body_style} | "
            f"ktypes={len(item.member_ktypes)}"
        )


@app.command("validate-research")
def validate_research_command(
    batch_id: Annotated[str, typer.Option("--batch-id")],
) -> None:
    """Validate every research-result JSONL line and cluster association."""
    try:
        report = validate_research(batch_id)
    except (ValueError, OSError) as error:
        _exit_error(str(error))
    _echo_summary(report)
    if not report["valid"]:
        for error in report["errors"][:10]:
            typer.echo(f"- {error}", err=True)
        raise typer.Exit(code=1)


@app.command("build-batch")
def build_batch_command(
    batch_id: Annotated[str, typer.Option("--batch-id")],
    database: Annotated[Path, typer.Option("--database")] = DEFAULT_DB_PATH,
) -> None:
    """Expand validated READY/PENDING cluster results into canonical TSVs."""
    try:
        summary = build_batch(batch_id, database.resolve())
    except (ValueError, OSError, sqlite3.Error, CacheConflictError) as error:
        _exit_error(str(error))
    _echo_summary(summary)


@app.command("init-db")
def init_db_command(
    database: Annotated[Path, typer.Option("--database")] = DEFAULT_DB_PATH,
) -> None:
    """初始化 SQLite，并执行全部待处理迁移。"""
    try:
        summary = migrate_database(database.resolve())
    except (ValueError, OSError, sqlite3.Error) as error:
        _exit_error(str(error))
    _echo_summary(summary)


@app.command("migrate-db")
def migrate_db_command(
    database: Annotated[Path, typer.Option("--database")] = DEFAULT_DB_PATH,
) -> None:
    """幂等执行数据库迁移；已有数据库会先备份。"""
    try:
        summary = migrate_database(database.resolve())
    except (ValueError, OSError, sqlite3.Error) as error:
        _exit_error(str(error))
    _echo_summary(summary)


@app.command("apply-results")
def apply_results_command(
    batch_id: Annotated[str, typer.Option("--batch-id")],
    database: Annotated[Path, typer.Option("--database")] = DEFAULT_DB_PATH,
) -> None:
    """在单一事务中应用研究结果、缓存事实和审计记录。"""
    try:
        summary = apply_batch_results(batch_id, database.resolve())
    except (ValueError, OSError, sqlite3.Error, CacheConflictError) as error:
        _exit_error(str(error))
    _echo_summary(summary)


@app.command()
def metrics(
    database: Annotated[Path, typer.Option("--database")] = DEFAULT_DB_PATH,
) -> None:
    """显示缓存表计数与来源使用统计。"""
    try:
        migrate_database(database.resolve())
        counts = table_counts(database.resolve())
        connection = connect_database(database.resolve())
        try:
            source_rows = [
                dict(row)
                for row in connection.execute(
                    """
                    SELECT source_id, attempt_count, complete_dimensions_count,
                           conflict_count, average_duration_ms
                    FROM source_usage_stats ORDER BY source_id
                    """
                )
            ]
            failure_rows = [
                dict(row)
                for row in connection.execute(
                    """
                    SELECT failure_stage, COUNT(*) AS count
                    FROM research_audit
                    WHERE status = 'PENDING'
                    GROUP BY failure_stage
                    ORDER BY failure_stage
                    """
                )
            ]
        finally:
            connection.close()
    except (ValueError, OSError, sqlite3.Error) as error:
        _exit_error(str(error))
    _echo_summary(counts)
    typer.echo("source_usage:")
    for row in source_rows:
        typer.echo(
            f"- {row['source_id']}: attempts={row['attempt_count']}, "
            f"complete={row['complete_dimensions_count']}, "
            f"conflicts={row['conflict_count']}"
        )
    typer.echo("research_failures:")
    for row in failure_rows:
        typer.echo(f"- {row['failure_stage']}: {row['count']}")


@app.command("backup-db")
def backup_db_command(
    database: Annotated[Path, typer.Option("--database")] = DEFAULT_DB_PATH,
    label: Annotated[str, typer.Option("--label")] = "manual",
) -> None:
    """创建一致的 SQLite 在线备份。"""
    try:
        path = backup_database(database.resolve(), label)
    except (ValueError, OSError, sqlite3.Error) as error:
        _exit_error(str(error))
    typer.echo(f"backup: {path}")


@app.command("run-batch")
def run_batch_command(
    batch_id: Annotated[str, typer.Option("--batch-id")],
    input: Annotated[Path | None, typer.Option("--input", exists=True, dir_okay=False)] = None,
    start_row: Annotated[int | None, typer.Option("--start-row", min=1)] = None,
    end_row: Annotated[int | None, typer.Option("--end-row", min=1)] = None,
    database: Annotated[Path, typer.Option("--database")] = DEFAULT_DB_PATH,
    merge: Annotated[bool, typer.Option("--merge")] = False,
    stop_after: Annotated[str | None, typer.Option("--stop-after", hidden=True)] = None,
) -> None:
    """运行或恢复一个持久化批次；研究未完成时安全暂停。"""
    try:
        summary = run_batch(
            batch_id=batch_id,
            input_path=input.resolve() if input else None,
            start_row=start_row,
            end_row=end_row,
            database_path=database.resolve(),
            merge=merge,
            stop_after=stop_after,
        )
    except (
        ValueError,
        OSError,
        sqlite3.Error,
        CacheConflictError,
        MergeConflictError,
        RunLockError,
    ) as error:
        _exit_error(str(error))
    _echo_summary(summary)


@app.command("retry-pending")
def retry_pending_command(
    batch_id: Annotated[str, typer.Option("--batch-id")],
    max_attempts: Annotated[int, typer.Option("--max-attempts", min=1)] = 3,
    base_delay_seconds: Annotated[int, typer.Option("--base-delay-seconds", min=1)] = 60,
) -> None:
    """仅重新排队允许重试且未达到次数上限的 PENDING 簇。"""
    try:
        summary = retry_pending(
            batch_id=batch_id,
            max_attempts=max_attempts,
            base_delay_seconds=base_delay_seconds,
        )
    except (ValueError, OSError) as error:
        _exit_error(str(error))
    _echo_summary(summary)


@app.command("merge")
def merge_command(
    batch_id: Annotated[str, typer.Option("--batch-id")],
    database: Annotated[Path, typer.Option("--database")] = DEFAULT_DB_PATH,
) -> None:
    """将完整批次安全合并到累计 TSV 快照。"""
    try:
        summary = merge_batch(batch_id, database.resolve())
    except (ValueError, OSError, sqlite3.Error, MergeConflictError) as error:
        _exit_error(str(error))
    _echo_summary(summary)


@app.command("validate-batch")
def validate_batch_command(
    batch_id: Annotated[str, typer.Option("--batch-id")],
    complete: Annotated[bool, typer.Option("--complete")] = False,
) -> None:
    """Mechanically validate coverage, headers, and dimension references."""
    try:
        report = validate_built_batch(batch_id, complete=complete)
    except (ValueError, OSError) as error:
        _exit_error(str(error))
    _echo_summary(report)
    if not report["valid"]:
        for error in report["errors"][:10]:
            typer.echo(f"- {error}", err=True)
        raise typer.Exit(code=1)


@app.command()
def export(
    batch_id: Annotated[str, typer.Option("--batch-id")],
    mapping_name: Annotated[str | None, typer.Option("--mapping-name")] = None,
    dimensions_name: Annotated[str | None, typer.Option("--dimensions-name")] = None,
) -> None:
    """Write strict final-name TSV exports from a validated canonical build."""
    try:
        mapping_path, dimensions_path = export_batch(batch_id, mapping_name, dimensions_name)
    except (ValueError, OSError) as error:
        _exit_error(str(error))
    typer.echo(f"mapping: {mapping_path}")
    typer.echo(f"dimensions: {dimensions_path}")


@app.command("verify-export")
def verify_export_command(
    batch_id: Annotated[str, typer.Option("--batch-id")],
    mapping_name: Annotated[str | None, typer.Option("--mapping-name")] = None,
    dimensions_name: Annotated[str | None, typer.Option("--dimensions-name")] = None,
) -> None:
    """Verify that final exports exactly match the canonical build."""
    try:
        report = verify_export(batch_id, mapping_name, dimensions_name)
    except (ValueError, OSError) as error:
        _exit_error(str(error))
    _echo_summary(report)
    if not report["valid"]:
        raise typer.Exit(code=1)


@app.command()
def status(batch_id: Annotated[str, typer.Option("--batch-id")]) -> None:
    """Show the persisted compact status of a batch."""
    try:
        summary = batch_summary(batch_id)
    except (ValueError, OSError, json.JSONDecodeError) as error:
        _exit_error(str(error))
    _echo_summary(summary)


def _run_tool(arguments: list[str], missing_hint: str) -> None:
    process = subprocess.run(arguments, cwd=PROJECT_ROOT, check=False)
    if process.returncode:
        if process.returncode == 1:
            raise typer.Exit(code=process.returncode)
        _exit_error(missing_hint)


@app.command()
def lint() -> None:
    """Run Ruff static checks and formatting verification."""
    try:
        _run_tool(
            [sys.executable, "-m", "ruff", "check", "."],
            'Ruff is unavailable; install development dependencies with pip install -e ".[dev]"',
        )
        _run_tool(
            [sys.executable, "-m", "ruff", "format", "--check", "."],
            'Ruff is unavailable; install development dependencies with pip install -e ".[dev]"',
        )
    except OSError as error:
        _exit_error(str(error))


@app.command()
def test() -> None:
    """Run the project test suite."""
    try:
        _run_tool(
            [sys.executable, "-m", "pytest"],
            'pytest is unavailable; install development dependencies with pip install -e ".[dev]"',
        )
    except OSError as error:
        _exit_error(str(error))


if __name__ == "__main__":
    app()
