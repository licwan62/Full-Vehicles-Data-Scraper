from __future__ import annotations

import sqlite3
from typing import Any

from fitment.database import utc_now
from fitment.io_utils import write_json
from fitment.settings import batch_dir


def collect_batch_metrics(
    connection: sqlite3.Connection,
    batch_id: str,
    status: dict[str, Any],
) -> dict[str, Any]:
    input_count = int(status.get("input_ktypes", 0))
    clusters = int(status.get("candidate_clusters", 0))
    cache_hits = int(status.get("exact_cache_hits", 0))
    source = connection.execute(
        """
        SELECT
            COALESCE(SUM(attempt_count), 0) AS attempts,
            COALESCE(SUM(complete_dimensions_count), 0) AS complete,
            COALESCE(SUM(conflict_count), 0) AS conflicts
        FROM source_usage_stats
        """
    ).fetchone()
    metrics = {
        "schema_version": "1.0",
        "batch_id": batch_id,
        "input_ktypes": input_count,
        "candidate_clusters": clusters,
        "exact_cache_hits": cache_hits,
        "cache_hit_rate": round(cache_hits / clusters, 4) if clusters else 0.0,
        "research_queued": int(status.get("research_queued", 0)),
        "ready_clusters": int(status.get("ready_clusters", 0)),
        "pending_clusters": int(status.get("pending_clusters", 0)),
        "pending_mappings": int(status.get("pending_mappings", 0)),
        "mapping_rows": int(status.get("mapping_rows", 0)),
        "dimension_groups": int(status.get("dimension_groups", 0)),
        "new_dimension_groups": int(status.get("new_dimension_groups", 0)),
        "reused_dimension_groups": int(status.get("reused_dimension_groups", 0)),
        "source_attempts_total": int(source["attempts"]),
        "source_complete_total": int(source["complete"]),
        "source_conflicts_total": int(source["conflicts"]),
        "source_success_rate": (
            round(source["complete"] / source["attempts"], 4) if source["attempts"] else 0.0
        ),
        "updated_at": utc_now(),
    }
    write_json(batch_dir(batch_id) / "metrics.json", metrics)
    return metrics
