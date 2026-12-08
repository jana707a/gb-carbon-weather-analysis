# S2 ingestion validation and Carbon transactions

S2 validates raw payloads and uses typed Pandera batches before the ingestion code writes facts. It retains the S1 dependency lock and S1 collector security settings. The PostgreSQL schema, accepted T1/T2 SQL and scheduler are unchanged.

## Validation boundaries

| Batch | Raw checks and Pandera contract |
|---|---|
| Carbon | The data array must be nonempty. Each record requires from, to and an intensity object containing forecast, actual and index. An explicit, syntactically valid offset is required and normalized to UTC. Pandera requires exact half-hours on the UTC :00 or :30 grid, unique normalized interval keys, nullable forecast and actual Decimal values in 0–9,999,999.99, and nullable text index. The numeric maximum is the capacity of NUMERIC(9,2); PostgreSQL retains its existing storage rounding. Boolean and string numerics, non-finite values and invalid index types are rejected before writes. Explicit null remains distinct from a missing required key. After normalization exact duplicates collapse, and conflicting duplicates reject the batch. |
| Generation | The existing selector retains the approved closed UTC window, cutover, NOT_DUE, overlap/duplicate checks, nine named fuels, finite exactly representable two-decimal percentages in 0–100, and the 1-percentage-point warning threshold. Valid slots from a partial response remain eligible. The typed Pandera batch checks the exact periods, Decimal values and unique interval/fuel keys from accepted slots. If no valid slots remain the run fails. No percentage scaling is applied. A wholly unattributable malformed interval retains the existing response-level failure behavior. |
| Weather | Response headers declare a zero UTC offset. Arrays must contain the required hourly fields at equal lengths; live collection still expects 48 hours for each of the three locations. Pandera checks unique UTC hourly timestamps, nullable typed Decimal values in the storage/physical ranges and at least one available measurement per row. Sunshine is 0–3600 seconds, wind direction 0–360 degrees, and wind speeds are nonnegative with the existing NUMERIC(8,2) maximum. All three city batches are checked before the first Weather write. Requested coordinates still come from the approved location table, and returned provider grid coordinates do not replace that identity. Weather remains forecast data. Field-level upserts retain previously available values when a new field is null. |

The raw adapters distinguish missing keys, explicitly nullable values and invalid values. Pandera validates a typed representation while the SQL writer uses the same validated UTC/Decimal values without pandas coercing their stored representation. Validation errors include dataset and reason without quoting the rejected payload. Rejected payload persistence belongs to S3.

## Carbon commit boundary

A single batch and a single PostgreSQL transaction drive the Carbon fact upserts, non-null forecast snapshots and the success run update. The fact business key stays source plus UTC period start/end, and snapshots remain unique on fact ID plus UTC collection time. The existing fact's actual and index survive incoming nulls. A replay with the same observation and same stored forecast is a no-op. A different forecast claiming the same snapshot key fails, preserving the previous snapshot and rolling back any corresponding fact writes. The transaction sorts keys consistently before upserting.

PostgreSQL 18's INSERT RETURNING OLD distinguishes real inserts from updates. A no-change upsert counts as neither. Success and its committed fact counts are written in the same transaction. On failure, the transaction exits before the separate failed-run update attempts to record zero committed fact rows. If writing the failed status also fails, the original error is re-raised with that limitation noted. Counts measure facts, and successful snapshot inserts are evidenced separately. PostgreSQL sequence allocations may create gaps during conflicts or rollback.

## Scoped verification

Use tests/s2/test_ingestion.py in the S2 image with PYTHONPATH=/app. The offline group uses networking disabled. The PostgreSQL group requires a fresh dedicated S2 database and verifies its authorization marker, database name, role and actual server address. Those cases are a sequential synthetic scenario on a single new volume. It does not issue real HTTP requests. Preserve a tested volume for evidence instead of using it for another fresh-install test.

Results, fixture identifiers and hashes are recorded in the S2 verification evidence. This change addresses M20–M24, the inline engineering portion of M39, and provides engineering evidence for R2, R3 and P3. The full report appendix and live assessment remain separate deliverables. Migration, database backup/restore, quarantine, lineage, freshness, orchestration and all Day 5 work remain outside S2.

