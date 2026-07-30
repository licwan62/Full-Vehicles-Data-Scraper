# AGENTS.md

## Project objective

Build and maintain an EU Auto-Data Ktype-to-physical-dimension resolution system.
The durable state is stored in project files and SQLite, never in chat memory.

## Mandatory workflow

1. Read `Doc/CODEX_STARTUP.md`, `docs/PHASE_STATUS.md`, and only the current batch.
2. Treat Ktype as text at every boundary.
3. Normalize and cluster before any external research.
4. Research physical body clusters, never individual engine Ktypes.
5. Query SQLite caches before any external research.
6. Reuse an exact locked dimension group without reopening its sources.
7. A READY result requires one physical configuration, positive integer dimensions,
   width without mirrors, and a direct traceable source.
8. Search snippets are leads only. Do not use them as final dimension evidence.
9. If body boundaries, width basis, page access, or sources remain unresolved,
   emit a structured PENDING result.
10. Never overwrite a locked dimension group. Roll back and audit conflicts.
11. Write model research to JSONL. Use project Python commands for stable IDs,
   mapping expansion, sorting, validation, and export.

## File safety

- Never edit raw input snapshots.
- Use atomic file replacement for durable outputs.
- Preserve unrelated user changes.
- Never edit a SQLite binary as text or run ad hoc production write SQL.
- Apply migrations and research results only through project commands and transactions.

## Output discipline

- Do not print full TSV files to the terminal.
- Store detailed results in files and print only compact counts, failures, and paths.
- The mapping TSV has exactly 10 required columns.
- The dimension-group TSV has exactly 6 required columns.
- Do not create a subseries output table.

## Verification

Before declaring Phase 3 or a batch complete, run:

```powershell
python -m fitment.cli lint
python -m fitment.cli test
python -m fitment.cli migrate-db
python -m fitment.cli validate-batch --batch-id <BATCH_ID>
```

For a final batch, also run:

```powershell
python -m fitment.cli export --batch-id <BATCH_ID>
python -m fitment.cli verify-export --batch-id <BATCH_ID>
```

For production orchestration, prefer:

```powershell
python -m fitment.cli run-batch --batch-id <BATCH_ID> --input <INPUT_TSV>
```

Resume by rerunning the same command without `--input`. Never remove an active
run lock. Merge only a complete batch.
