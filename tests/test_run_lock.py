from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from fitment.run_lock import BatchRunLock, RunLockError


def test_active_lock_is_not_removed(tmp_path: Path) -> None:
    path = tmp_path / ".run.lock"
    first = BatchRunLock(path, "batch", "run-1")
    second = BatchRunLock(path, "batch", "run-2")
    first.acquire()
    try:
        with pytest.raises(RunLockError, match="locked by run run-1"):
            second.acquire()
        assert json.loads(path.read_text(encoding="utf-8"))["run_id"] == "run-1"
    finally:
        first.release()

    assert not path.exists()


def test_expired_lock_from_unreachable_host_can_be_recovered(
    tmp_path: Path,
) -> None:
    path = tmp_path / ".run.lock"
    path.write_text(
        json.dumps(
            {
                "batch_id": "batch",
                "run_id": "stale-run",
                "host": "unreachable-test-host",
                "pid": 1,
                "started_at": "2000-01-01T00:00:00+00:00",
                "heartbeat_at": "2000-01-01T00:00:00+00:00",
            }
        ),
        encoding="utf-8",
    )
    replacement = BatchRunLock(
        path,
        "batch",
        "replacement-run",
        stale_after=timedelta(seconds=1),
    )

    replacement.acquire()
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
        assert payload["run_id"] == "replacement-run"
        assert datetime.fromisoformat(payload["heartbeat_at"]).tzinfo == UTC
        assert replacement.recovered_lock
        assert replacement.recovered_lock["run_id"] == "stale-run"
    finally:
        replacement.release()
