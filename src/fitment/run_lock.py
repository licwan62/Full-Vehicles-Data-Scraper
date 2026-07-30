from __future__ import annotations

import json
import os
import socket
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from pathlib import Path

from fitment.io_utils import write_json


class RunLockError(RuntimeError):
    pass


def _now() -> datetime:
    return datetime.now(UTC).replace(microsecond=0)


def _parse_time(value: str) -> datetime:
    return datetime.fromisoformat(value.replace("Z", "+00:00"))


def _pid_exists(pid: int) -> bool:
    if pid <= 0:
        return False
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    except OSError:
        return False
    return True


@dataclass
class BatchRunLock:
    path: Path
    batch_id: str
    run_id: str
    stale_after: timedelta = timedelta(minutes=5)
    recovered_lock: dict[str, object] | None = field(default=None, init=False)

    def _payload(self) -> dict[str, object]:
        timestamp = _now().isoformat()
        return {
            "schema_version": "1.0",
            "batch_id": self.batch_id,
            "run_id": self.run_id,
            "host": socket.gethostname(),
            "pid": os.getpid(),
            "started_at": timestamp,
            "heartbeat_at": timestamp,
        }

    def acquire(self) -> dict[str, object]:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        payload = self._payload()
        for _ in range(2):
            try:
                descriptor = os.open(self.path, os.O_WRONLY | os.O_CREAT | os.O_EXCL)
            except FileExistsError:
                existing = self._read_existing()
                if not self._is_stale(existing):
                    raise RunLockError(
                        f"batch {self.batch_id!r} is locked by run "
                        f"{existing.get('run_id', '<unknown>')} on "
                        f"{existing.get('host', '<unknown>')} "
                        f"(pid {existing.get('pid', '<unknown>')})"
                    ) from None
                self.recovered_lock = existing
                current_text = self.path.read_text(encoding="utf-8")
                if json.loads(current_text) != existing:
                    continue
                self.path.unlink()
                continue
            with os.fdopen(descriptor, "w", encoding="utf-8", newline="") as handle:
                json.dump(payload, handle, ensure_ascii=False, sort_keys=True)
                handle.write("\n")
                handle.flush()
                os.fsync(handle.fileno())
            return payload
        raise RunLockError(f"could not safely acquire lock for {self.batch_id!r}")

    def _read_existing(self) -> dict[str, object]:
        try:
            return json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as error:
            raise RunLockError(f"cannot inspect existing lock {self.path}: {error}") from error

    def _is_stale(self, payload: dict[str, object]) -> bool:
        try:
            heartbeat = _parse_time(str(payload["heartbeat_at"]))
            pid = int(payload["pid"])
            host = str(payload["host"])
        except (KeyError, TypeError, ValueError):
            return False
        expired = _now() - heartbeat > self.stale_after
        if not expired:
            return False
        return not (host == socket.gethostname() and _pid_exists(pid))

    def heartbeat(self) -> None:
        payload = self._read_existing()
        if payload.get("run_id") != self.run_id:
            raise RunLockError("run lock ownership changed")
        payload["heartbeat_at"] = _now().isoformat()
        write_json(self.path, payload)

    def release(self) -> None:
        if not self.path.exists():
            return
        payload = self._read_existing()
        if payload.get("run_id") != self.run_id:
            raise RunLockError("refusing to release a lock owned by another run")
        self.path.unlink()

    def __enter__(self) -> BatchRunLock:
        self.acquire()
        return self

    def __exit__(self, *_: object) -> None:
        self.release()
