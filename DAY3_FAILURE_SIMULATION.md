# Day 3 — Isolated Carbon API Failure and Manual Recovery

**Execution:** 2026-11-22/23. **Scope:** isolated Docker test project, not the primary database.

## Safety checks

### Prerequisites

The complete Docker test environment requires the approved `Dockerfile`, `compose.yaml`, and `.env.example` from Reema's integrated Docker version, together with the required project files. These files are not all included in the `feature/testing-docs` branch alone.

Place the exact tested `compose.test.yaml` alongside the approved `Dockerfile`, `schema.sql`, and `ingest_data.py`. Do not modify approved team code.
### Python Version Used During Failure Simulation

The exact Git commit of `ingest_data.py` used during the `SIMULATED_API_FAILURE_TEST` execution could not be confirmed from the available test records. Therefore, no specific commit hash is attributed to this test. Compatibility of the tested Python version with the final integrated version will be verified during team integration. No failure test is being repeated solely for this documentation update.
### Configure the test password (PowerShell)

Set the test database password locally. Never include a real password in this document or commit `.env`.

```powershell
$secure = Read-Host "Enter test database password" -AsSecureString
$env:TEST_PGPASSWORD = [System.Net.NetworkCredential]::new("", $secure).Password
```

### Validate and start the isolated test database

Run the following commands from the directory containing `compose.test.yaml`:

```powershell
docker compose -f compose.test.yaml -p gb-carbon-weather-test config --quiet

docker compose -f compose.test.yaml -p gb-carbon-weather-test up -d db-test

docker compose -f compose.test.yaml -p gb-carbon-weather-test ps

docker compose -f compose.test.yaml -p gb-carbon-weather-test exec db-test pg_isready -U gb_energy_test_user -d gb_energy_test
```

Verify that `db-test` reports `healthy` and PostgreSQL reports `accepting connections`.

The test environment uses a separate Compose project named `gb-carbon-weather-test`, database `gb_energy_test`, service `db-test`, and a dedicated named volume. Verify that `collector-test` uses `PGHOST=db-test` and `PGDATABASE=gb_energy_test`, and that no production database volume is mounted.

### Safety requirements

- Use `collector-test` only for controlled manual failure simulation and recovery.
- Do not start a second hourly scheduler during isolated testing.
- Never point the failure simulation at the main project database.
- Do not use `docker compose down -v` against the main project.
- Do not remove the test volume during persistence testing.
- Never commit `.env`, real credentials, or database volumes.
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

- `evidence/06_Failure_Recovery_Run_History.png`
- `evidence/05_Post_Recovery_Record_Counts.png`
- `Day3_Docker_Pipeline_Test_Report_with_Evidence.pdf`

Do not rerun merely for documentation. Never commit `.env`, production passwords, or the database volume.
