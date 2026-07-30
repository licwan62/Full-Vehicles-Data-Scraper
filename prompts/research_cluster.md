# Research one physical body cluster

Read only the supplied `research_queue.jsonl` item and project contracts.
Research the physical body cluster, not individual engine Ktypes.

Return one compact JSON object matching `contracts/research_result.schema.json`.
A `READY` result needs complete dimensions from one physical configuration,
width explicitly without mirrors, and a direct traceable HTTP(S) source. Search
snippets are discovery leads only. If any required fact remains unresolved,
return `PENDING` with the correct failure stage and a concise reason.
