from __future__ import annotations

import json
import socket
import uuid
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from fitment.contracts import PendingResearchResult, read_results_jsonl
from fitment.database import (
    DEFAULT_DB_PATH,
    backup_database,
    connect_database,
    migrate_database,
    transaction,
    utc_now,
)
from fitment.io_utils import write_json, write_jsonl, write_text
from fitment.merge import merge_batch
from fitment.metrics import collect_batch_metrics
from fitment.run_lock import BatchRunLock
from fitment.settings import batch_dir
from fitment.workflow import (
    WorkflowError,
    apply_batch_results,
    build_batch,
    export_batch,
    prepare_batch,
    validate_batch_id,
    validate_built_batch,
    validate_research,
    verify_export,
)

CHECKPOINTS = {"PREPARED", "APPLIED", "BUILT", "VALIDATED", "EXPORTED"}
RETRYABLE_FAILURE_STAGES = {
    "SOURCE_DISCOVERY",
    "PAGE_ACCESS",
    "PDF_ACCESS",
    "DIMENSION_EXTRACTION",
}


def _read_json(path: Path) -> dict[str, Any]:
    if not path.exists():
        return {}
    return json.loads(path.read_text(encoding="utf-8"))


def _read_event_dicts(path: Path) -> list[dict[str, Any]]:
    if not path.exists():
        return []
    events: list[dict[str, Any]] = []
    with path.open("r", encoding="utf-8") as handle:
        for line in handle:
            if line.strip():
                events.append(json.loads(line))
    return events


def _record_event(
    batch_id: str,
    run_id: str,
    event_type: str,
    details: dict[str, Any] | None = None,
) -> None:
    path = batch_dir(batch_id) / "research_events.jsonl"
    events = _read_event_dicts(path)
    events.append(
        {
            "schema_version": "1.0",
            "batch_id": batch_id,
            "run_id": run_id,
            "event_type": event_type,
            "details": details or {},
            "created_at": utc_now(),
        }
    )
    write_jsonl(path, events)


def _append_log(batch_id: str, run_id: str, message: str) -> None:
    path = batch_dir(batch_id) / "run.log"
    existing = path.read_text(encoding="utf-8") if path.exists() else ""
    timestamp = datetime.now(UTC).replace(microsecond=0).isoformat()
    write_text(path, f"{existing}{timestamp} [{run_id}] {message}\n")


def _start_run(database_path: Path, batch_id: str, run_id: str) -> None:
    connection = connect_database(database_path)
    try:
        with transaction(connection):
            connection.execute(
                """
                INSERT INTO batch_runs(
                    run_id, batch_id, phase, status, started_at, summary_json
                ) VALUES (?, ?, 'STARTING', 'RUNNING', ?, '{}')
                """,
                (run_id, batch_id, utc_now()),
            )
    finally:
        connection.close()


def _mark_recovered_run(database_path: Path, recovered: dict[str, object]) -> None:
    old_run_id = str(recovered.get("run_id", ""))
    if not old_run_id:
        return
    connection = connect_database(database_path)
    try:
        with transaction(connection):
            connection.execute(
                """
                UPDATE batch_runs
                SET status = 'ABANDONED', completed_at = ?,
                    summary_json = ?
                WHERE run_id = ? AND status = 'RUNNING'
                """,
                (
                    utc_now(),
                    json.dumps(
                        {"reason": "stale lock recovered"},
                        ensure_ascii=False,
                        sort_keys=True,
                    ),
                    old_run_id,
                ),
            )
    finally:
        connection.close()


def _finish_run(
    database_path: Path,
    run_id: str,
    phase: str,
    status: str,
    summary: dict[str, Any],
) -> None:
    connection = connect_database(database_path)
    try:
        with transaction(connection):
            connection.execute(
                """
                UPDATE batch_runs
                SET phase = ?, status = ?, completed_at = ?, summary_json = ?
                WHERE run_id = ?
                """,
                (
                    phase,
                    status,
                    utc_now(),
                    json.dumps(summary, ensure_ascii=False, sort_keys=True),
                    run_id,
                ),
            )
    finally:
        connection.close()


def _checkpoint(
    _batch_id: str,
    _run_id: str,
    _phase: str,
    lock: BatchRunLock,
    **values: Any,
) -> dict[str, Any]:
    path = batch_dir(_batch_id) / "status.json"
    status = _read_json(path)
    status.update(
        {
            **values,
            "schema_version": "1.0",
            "batch_id": _batch_id,
            "run_id": _run_id,
            "phase": _phase,
            "last_checkpoint": _phase,
            "host": socket.gethostname(),
            "pid": lock._payload()["pid"],
            "updated_at": utc_now(),
        }
    )
    write_json(path, status)
    lock.heartbeat()
    _record_event(_batch_id, _run_id, f"CHECKPOINT_{_phase}", values)
    _append_log(_batch_id, _run_id, f"checkpoint={_phase}")
    return status


def _write_metrics(database_path: Path, batch_id: str, status: dict[str, Any]) -> dict[str, Any]:
    connection = connect_database(database_path)
    try:
        return collect_batch_metrics(connection, batch_id, status)
    finally:
        connection.close()


def _write_audit_report(
    batch_id: str,
    run_id: str,
    outcome: str,
    status: dict[str, Any],
    **sections: Any,
) -> dict[str, Any]:
    report = {
        "schema_version": "1.0",
        "batch_id": batch_id,
        "run_id": run_id,
        "outcome": outcome,
        "status": status,
        **sections,
        "recorded_at": utc_now(),
    }
    write_json(batch_dir(batch_id) / "audit_report.json", report)
    return report


def _intentional_stop(
    stop_after: str | None,
    phase: str,
    database_path: Path,
    batch_id: str,
    run_id: str,
    status: dict[str, Any],
) -> dict[str, Any] | None:
    if stop_after != phase:
        return None
    outcome = {
        **status,
        "outcome": "INTERRUPTED_FOR_CHECKPOINT_TEST",
        "resume_from": phase,
    }
    _write_audit_report(batch_id, run_id, outcome["outcome"], outcome)
    _finish_run(database_path, run_id, phase, "INTERRUPTED", outcome)
    return outcome


def run_batch(
    *,
    batch_id: str,
    input_path: Path | None = None,
    start_row: int | None = None,
    end_row: int | None = None,
    database_path: Path = DEFAULT_DB_PATH,
    merge: bool = False,
    stop_after: str | None = None,
) -> dict[str, Any]:
    validate_batch_id(batch_id)
    if stop_after is not None and stop_after not in CHECKPOINTS:
        raise WorkflowError(f"stop-after must be one of {sorted(CHECKPOINTS)}")
    migrate_database(database_path)
    directory = batch_dir(batch_id)
    directory.mkdir(parents=True, exist_ok=True)
    run_id = str(uuid.uuid4())
    lock = BatchRunLock(directory / ".run.lock", batch_id, run_id)

    with lock:
        _start_run(database_path, batch_id, run_id)
        if lock.recovered_lock:
            _mark_recovered_run(database_path, lock.recovered_lock)
            _record_event(
                batch_id,
                run_id,
                "STALE_LOCK_RECOVERED",
                {"recovered_lock": lock.recovered_lock},
            )
        _record_event(batch_id, run_id, "RUN_STARTED")
        _append_log(batch_id, run_id, "run started")
        try:
            previous = _read_json(directory / "status.json")
            if previous.get("phase") == "COMPLETE":
                built_report = validate_built_batch(batch_id, complete=True)
                export_report = verify_export(batch_id)
                if built_report["valid"] and export_report["valid"]:
                    merge_result: dict[str, Any] | None = None
                    if merge and not previous.get("merged", False):
                        merge_result = merge_batch(batch_id, database_path)
                    outcome = {
                        **previous,
                        "run_id": run_id,
                        "outcome": "ALREADY_COMPLETE",
                        "merged": bool(previous.get("merged") or merge_result),
                        "updated_at": utc_now(),
                    }
                    write_json(directory / "status.json", outcome)
                    _record_event(batch_id, run_id, "RUN_ALREADY_COMPLETE")
                    _finish_run(database_path, run_id, "COMPLETE", "SKIPPED", outcome)
                    return outcome

            if not (directory / "raw_input.tsv").exists() and input_path is None:
                raise WorkflowError("input is required when the batch has not been prepared")
            if input_path is not None:
                prepared = prepare_batch(
                    input_path,
                    batch_id,
                    start_row,
                    end_row,
                    database_path,
                )
            else:
                prepared = _read_json(directory / "status.json")
            status = _checkpoint(batch_id, run_id, "PREPARED", lock, **prepared)
            stopped = _intentional_stop(
                stop_after,
                "PREPARED",
                database_path,
                batch_id,
                run_id,
                status,
            )
            if stopped:
                return stopped

            research_report = validate_research(batch_id)
            if not research_report["valid"]:
                missing_only = research_report["errors"] and all(
                    error.startswith("missing result for cluster")
                    for error in research_report["errors"]
                )
                if not missing_only:
                    raise WorkflowError(
                        "research validation failed: " + "; ".join(research_report["errors"][:5])
                    )
                status = _checkpoint(
                    batch_id,
                    run_id,
                    "WAITING_RESEARCH",
                    lock,
                    research_queued=research_report["queue_count"],
                    missing_results=len(research_report["errors"]),
                )
                metrics = _write_metrics(database_path, batch_id, status)
                _write_audit_report(
                    batch_id,
                    run_id,
                    "WAITING_RESEARCH",
                    status,
                    research_validation=research_report,
                    metrics=metrics,
                )
                _finish_run(
                    database_path,
                    run_id,
                    "WAITING_RESEARCH",
                    "WAITING",
                    status,
                )
                return {**status, "outcome": "WAITING_RESEARCH"}

            database_backup = backup_database(database_path, f"pre-apply-{batch_id}-{run_id}")
            applied = apply_batch_results(batch_id, database_path)
            status = _checkpoint(
                batch_id,
                run_id,
                "APPLIED",
                lock,
                database_backup=str(database_backup),
                **applied,
            )
            stopped = _intentional_stop(
                stop_after,
                "APPLIED",
                database_path,
                batch_id,
                run_id,
                status,
            )
            if stopped:
                return stopped

            built = build_batch(batch_id, database_path, applied_summary=applied)
            status = _checkpoint(batch_id, run_id, "BUILT", lock, **built)
            stopped = _intentional_stop(
                stop_after,
                "BUILT",
                database_path,
                batch_id,
                run_id,
                status,
            )
            if stopped:
                return stopped

            validation = validate_built_batch(batch_id)
            if not validation["valid"]:
                raise WorkflowError(
                    "batch validation failed: " + "; ".join(validation["errors"][:5])
                )
            status = _checkpoint(batch_id, run_id, "VALIDATED", lock, **validation)
            stopped = _intentional_stop(
                stop_after,
                "VALIDATED",
                database_path,
                batch_id,
                run_id,
                status,
            )
            if stopped:
                return stopped
            if validation["pending_mappings"]:
                status = _checkpoint(
                    batch_id,
                    run_id,
                    "PENDING_REVIEW",
                    lock,
                    pending_mappings=validation["pending_mappings"],
                )
                metrics = _write_metrics(database_path, batch_id, status)
                _write_audit_report(
                    batch_id,
                    run_id,
                    "PENDING_REVIEW",
                    status,
                    validation=validation,
                    metrics=metrics,
                )
                _finish_run(
                    database_path,
                    run_id,
                    "PENDING_REVIEW",
                    "WAITING",
                    status,
                )
                return {**status, "outcome": "PENDING_REVIEW"}

            complete_validation = validate_built_batch(batch_id, complete=True)
            if not complete_validation["valid"]:
                raise WorkflowError(
                    "complete validation failed: " + "; ".join(complete_validation["errors"][:5])
                )
            mapping_path, dimension_path = export_batch(batch_id)
            export_report = verify_export(batch_id)
            if not export_report["valid"]:
                raise WorkflowError(
                    "export verification failed: " + "; ".join(export_report["errors"][:5])
                )
            status = _checkpoint(
                batch_id,
                run_id,
                "EXPORTED",
                lock,
                mapping_output=str(mapping_path),
                dimensions_output=str(dimension_path),
            )
            stopped = _intentional_stop(
                stop_after,
                "EXPORTED",
                database_path,
                batch_id,
                run_id,
                status,
            )
            if stopped:
                return stopped

            merge_result = merge_batch(batch_id, database_path) if merge else None
            status = _checkpoint(
                batch_id,
                run_id,
                "COMPLETE",
                lock,
                complete=True,
                merged=merge_result is not None,
                merge_result=merge_result or {},
            )
            metrics = _write_metrics(database_path, batch_id, status)
            audit_report = {
                "schema_version": "1.0",
                "batch_id": batch_id,
                "run_id": run_id,
                "outcome": "COMPLETE",
                "validation": complete_validation,
                "export": export_report,
                "metrics": metrics,
                "merge": merge_result or {},
                "completed_at": utc_now(),
            }
            write_json(directory / "audit_report.json", audit_report)
            _finish_run(database_path, run_id, "COMPLETE", "COMPLETE", audit_report)
            _append_log(batch_id, run_id, "run complete")
            return {**status, "outcome": "COMPLETE"}
        except Exception as error:
            failure = _checkpoint(
                batch_id,
                run_id,
                "FAILED",
                lock,
                error_type=type(error).__name__,
                error=str(error),
                retryable=isinstance(error, (TimeoutError, ConnectionError)),
            )
            _write_audit_report(
                batch_id,
                run_id,
                "FAILED",
                failure,
                error={"type": type(error).__name__, "message": str(error)},
            )
            _finish_run(database_path, run_id, "FAILED", "FAILED", failure)
            _record_event(
                batch_id,
                run_id,
                "RUN_FAILED",
                {"error_type": type(error).__name__, "error": str(error)},
            )
            _append_log(batch_id, run_id, f"run failed: {error}")
            raise


def retry_pending(
    *,
    batch_id: str,
    max_attempts: int = 3,
    base_delay_seconds: int = 60,
) -> dict[str, Any]:
    validate_batch_id(batch_id)
    if max_attempts < 1:
        raise WorkflowError("max-attempts must be at least 1")
    if base_delay_seconds < 1:
        raise WorkflowError("base-delay-seconds must be at least 1")
    directory = batch_dir(batch_id)
    results_path = directory / "research_results.jsonl"
    results = read_results_jsonl(results_path)
    events_path = directory / "research_events.jsonl"
    events = _read_event_dicts(events_path)
    attempts: dict[str, int] = {}
    for event in events:
        if event.get("event_type") == "RETRY_REQUESTED":
            cluster_id = str(event.get("details", {}).get("cluster_id", ""))
            attempts[cluster_id] = attempts.get(cluster_id, 0) + 1

    retained: list[Any] = []
    retried: list[str] = []
    exhausted: list[str] = []
    next_retry_times: list[str] = []
    run_id = f"retry-{uuid.uuid4()}"
    for result in results:
        if (
            not isinstance(result, PendingResearchResult)
            or not result.retryable
            or result.failure_stage not in RETRYABLE_FAILURE_STAGES
        ):
            retained.append(result)
            continue
        count = attempts.get(result.cluster_id, 0)
        if count >= max_attempts:
            exhausted.append(result.cluster_id)
            retained.append(result)
            continue
        retried.append(result.cluster_id)
        delay_seconds = base_delay_seconds * (2**count)
        next_retry_at = (
            (datetime.now(UTC) + timedelta(seconds=delay_seconds))
            .replace(microsecond=0)
            .isoformat()
        )
        next_retry_times.append(next_retry_at)
        events.append(
            {
                "schema_version": "1.0",
                "batch_id": batch_id,
                "run_id": run_id,
                "event_type": "RETRY_REQUESTED",
                "details": {
                    "cluster_id": result.cluster_id,
                    "attempt": count + 1,
                    "max_attempts": max_attempts,
                    "backoff_seconds": delay_seconds,
                    "next_retry_at": next_retry_at,
                },
                "created_at": utc_now(),
            }
        )
    write_jsonl(results_path, retained)
    write_jsonl(events_path, events)
    status = _read_json(directory / "status.json")
    status.update(
        {
            "phase": "WAITING_RESEARCH" if retried else status.get("phase", ""),
            "retry_requested": len(retried),
            "retry_exhausted": len(exhausted),
            "next_retry_at": min(next_retry_times) if next_retry_times else "",
            "updated_at": utc_now(),
        }
    )
    write_json(directory / "status.json", status)
    return {
        "batch_id": batch_id,
        "retry_requested": len(retried),
        "retry_exhausted": len(exhausted),
        "retried_clusters": retried,
        "exhausted_clusters": exhausted,
        "next_retry_at": min(next_retry_times) if next_retry_times else "",
    }
