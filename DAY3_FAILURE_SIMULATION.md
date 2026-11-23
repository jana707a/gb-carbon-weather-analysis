# Day 3 — Isolated Carbon API Failure and Manual Recovery

**Execution:** 2026-11-22/23. **Scope:** isolated Docker test project, not the primary database.

## Safety checks

1. Place the **exact tested** `compose.test.yaml` alongside the approved `Dockerfile`, `schema.sql`, and `ingest_data.py`. Do not change approved team code.
2. Run `docker compose -f compose.test.yaml -p gb-carbon-weather-test config` and verify `db-test`, `collector-test`, `PGHOST=db-test`, `PGDATABASE=gb_energy_test`, a separate test volume, and no production volume mount. Do not publish database ports unnecessarily.
3. Check `docker compose -f compose.test.yaml -p gb-carbon-weather-test ps` and ensure `db-test` is healthy. Do not run `docker compose down -v` against the main project.

## Failure injection (one command, PowerShell)

```powershell
docker compose -f compose.test.yaml -p gb-carbon-weather-test run --rm collector-test python -c "import ingest_data; ingest_data.run_live_carbon_ingestion(fetch_function=lambda: (_ for _ in ()).throw(RuntimeError('SIMULATED_API_FAILURE_TEST')))"
```

The injected `fetch_function` raises `RuntimeError` before calling the live Carbon API. The Python traceback and nonzero exit are **expected**. This is not a network outage test. The operation's error handler records the failed run in PostgreSQL.

```powershell
docker compose -f compose.test.yaml -p gb-carbon-weather-test exec -T db-test psql -U gb_energy_test_user -d gb_energy_test -c "SELECT run_id, status, inserted_rows, updated_rows, error_message FROM ingestion_runs ORDER BY run_id;"
```

**Observed:** run 4 = `failed`, message `SIMULATED_API_FAILURE_TEST`, 0 inserted, 0 updated. Existing counts remained 97 carbon, 9 generation, 144 weather, 97 snapshots immediately after failure.

## Manual recovery

```powershell
docker compose -f compose.test.yaml -p gb-carbon-weather-test run --rm collector-test python ingest_data.py
```

**Observed:** runs 5–7 `success`, inserted rows 0 for all three operations, updated 75 carbon, 7 generation, 0 weather. This is **manual recovery** only. It does **not** prove the hourly scheduler recovers automatically from a failed scheduled cycle.

## Evidence

- `evidence/Day3/06_Failure_Recovery_Run_History.png`
- `evidence/Day3/05_Post_Recovery_Record_Counts.png`
- `Day3_Docker_Pipeline_Test_Report_with_Evidence.pdf`

Do not rerun merely for documentation. Never commit `.env`, production passwords, or the database volume.
