from __future__ import annotations

from pathlib import Path

import pytest

import fitment.database
import fitment.merge
import fitment.metrics
import fitment.orchestrator
import fitment.workflow


@pytest.fixture
def isolated_batches(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    root = tmp_path / "batches"
    monkeypatch.setattr(fitment.workflow, "batch_dir", lambda batch_id: root / batch_id)
    monkeypatch.setattr(fitment.orchestrator, "batch_dir", lambda batch_id: root / batch_id)
    monkeypatch.setattr(fitment.metrics, "batch_dir", lambda batch_id: root / batch_id)
    monkeypatch.setattr(fitment.merge, "batch_dir", lambda batch_id: root / batch_id)
    monkeypatch.setattr(fitment.merge, "PROJECT_ROOT", tmp_path)
    monkeypatch.setattr(fitment.database, "PROJECT_ROOT", tmp_path)
    monkeypatch.setattr(fitment.workflow, "DEFAULT_DB_PATH", tmp_path / "data" / "fitment.sqlite")
    return root
