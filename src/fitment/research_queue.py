from __future__ import annotations

import json

from fitment.contracts import ResearchQueueItem


def build_queue(
    batch_id: str,
    normalized_rows: list[dict[str, str]],
    cluster_plan: list[dict[str, str]],
) -> list[ResearchQueueItem]:
    row_by_cluster: dict[str, dict[str, str]] = {}
    for row in normalized_rows:
        row_by_cluster.setdefault(row["ClusterId"], row)

    queue: list[ResearchQueueItem] = []
    for cluster in cluster_plan:
        representative = row_by_cluster[cluster["cluster_id"]]
        queue.append(
            ResearchQueueItem(
                batch_id=batch_id,
                cluster_id=cluster["cluster_id"],
                canonical_make=representative["CanonicalMake"],
                canonical_model=representative["CanonicalModel"],
                generation_candidate=representative["GenerationCandidate"],
                normalized_body_style=representative["NormalizedBodyStyle"],
                member_ktypes=json.loads(cluster["member_ktypes"]),
                production_start=cluster["production_start"],
                production_end=cluster["production_end"],
                research_questions=json.loads(cluster["research_questions"]),
                preferred_sources=["official", "automobile_catalog", "auto_data"],
            )
        )
    return queue
