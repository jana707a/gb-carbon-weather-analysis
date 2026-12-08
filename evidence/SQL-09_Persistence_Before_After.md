# SQL-09 Database Persistence Before and After

Source: team PowerShell transcript `نص ملصق(10).txt`. This file preserves only the relevant excerpts. Line numbers refer to the original transcript, which is not included in the repository.

Tested code: `24cf233565daf14825d8fc5221ded462eceead43`. Compose project: `gb-carbon-day3-qc-test`. Service: `db-test`. Database: `gb_energy_test`.

## Comparison query

The same read-only query and invocation were recorded before recreation (lines 2218–2260) and afterwards (2412–2454). The PowerShell invocation piped this SQL into the test database:

```sql
BEGIN TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY;

SELECT 'carbon_intensity' AS table_name,
       COUNT(*) AS row_count,
       MD5(COALESCE(STRING_AGG(to_jsonb(t)::text, '|' ORDER BY intensity_id), '')) AS data_hash
FROM public.carbon_intensity t
UNION ALL
SELECT 'generation_mix', COUNT(*),
       MD5(COALESCE(STRING_AGG(to_jsonb(t)::text, '|' ORDER BY generation_id), ''))
FROM public.generation_mix t
UNION ALL
SELECT 'weather_hourly', COUNT(*),
       MD5(COALESCE(STRING_AGG(to_jsonb(t)::text, '|' ORDER BY weather_id), ''))
FROM public.weather_hourly t
UNION ALL
SELECT 'carbon_forecast_snapshots', COUNT(*),
       MD5(COALESCE(STRING_AGG(to_jsonb(t)::text, '|' ORDER BY snapshot_id), ''))
FROM public.carbon_forecast_snapshots t
UNION ALL
SELECT 'ingestion_runs', COUNT(*),
       MD5(COALESCE(STRING_AGG(to_jsonb(t)::text, '|' ORDER BY run_id), ''))
FROM public.ingestion_runs t
ORDER BY table_name;

ROLLBACK;
```

```powershell
<SQL above> | docker --context desktop-linux compose -f compose.test.yaml -p gb-carbon-day3-qc-test exec -T db-test psql -X -v ON_ERROR_STOP=1 -U gb_energy_test_user -d gb_energy_test
```

## Recreation and volume evidence

Before recreation, line 2063:

```text
volume gb-carbon-day3-qc-test_test_postgres_data /var/lib/postgresql
```

Recorded command and successful start, lines 2381–2383:

```powershell
docker --context desktop-linux compose -f compose.test.yaml -p gb-carbon-day3-qc-test up -d --no-deps --no-build --pull never --force-recreate db-test
```

```text
[+] up 1/1
 ✔ Container gb-carbon-day3-qc-test-db-test-1 Started                                                               0.9s
```

New container and mount, lines 2402–2409:

```text
gb-carbon-day3-qc-test-db-test-1   postgres:18   "docker-entrypoint.s…"   db-test   About a minute ago   Up About a minute (healthy)   5432/tcp
Container ID: 7812e096869bd814a43c326a91337e3f69c2681d263420bfa1664b3d02a11b24
volume gb-carbon-day3-qc-test_test_postgres_data /var/lib/postgresql
```

## Before and after results

Before rows: lines 2252–2256; exit code 0 at line 2260. After rows: lines 2446–2450; exit code 0 at line 2454. Both query transactions ended with ROLLBACK.

| Table | Before rows | After rows | Before MD5 | After MD5 |
|---|---:|---:|---|---|
| carbon_forecast_snapshots | 194 | 194 | `d4cd849ad8c9143224be42f34e456a0b` | `d4cd849ad8c9143224be42f34e456a0b` |
| carbon_intensity | 97 | 97 | `bde3716cd8165617728faea80cdf4c22` | `bde3716cd8165617728faea80cdf4c22` |
| generation_mix | 9 | 9 | `5020a3833fb11a9c420b1522b4fb3381` | `5020a3833fb11a9c420b1522b4fb3381` |
| ingestion_runs | 7 | 7 | `7a39a62a21781875da942529c17442d6` | `7a39a62a21781875da942529c17442d6` |
| weather_hourly | 147 | 147 | `e2ee1665cc84ef3dc01dff57c2892e87` | `e2ee1665cc84ef3dc01dff57c2892e87` |

All five counts and fingerprints match exactly. `to_jsonb(t)` includes every column of every row, including the identifier. `STRING_AGG` orders by each table's primary key (`intensity_id`, `generation_id`, `weather_id`, `snapshot_id`, or `run_id`); there is no row filter or column projection.

Execution of the original SQL-09-B query that returns identifier arrays is unverified. The full-row comparison includes those identifiers and provides equivalent evidence for the SQL-09 acceptance criterion. An MD5 collision is theoretically possible; it is not a practical obstacle to this operational comparison, which also matched counts, query scope, and the retained volume.

**SQL-09: PASS.**
