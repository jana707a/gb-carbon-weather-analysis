# Great Britain Carbon Intensity and Weather Data Analysis

**Documentation status:** The historical Day 4 record is closed. S0–S4 are accepted within their documented verification scopes. See the [accepted architecture and artifact inventory](docs/s5-accepted-architecture.md), [reconciled ERD](ER_DIAGRAM.md) and [Weather validation review](docs/s5-weather-validation.md). The serving layer is deferred.

## 1. Project Overview

This project develops a data engineering pipeline to collect, store, validate, and analyze electricity carbon intensity, electricity generation mix, and weather data for Great Britain.

Python retrieves data from public APIs and stores it in PostgreSQL. Docker Compose runs the PostgreSQL database and the Python collector. The project also plans to use Metabase for data exploration and visualization; dashboard completion has not yet been verified.

## 2. Project Objectives

1. Collect carbon intensity forecasts and available actual values for Great Britain.
2. Collect electricity generation mix percentages.
3. Collect hourly weather forecasts for London, Manchester, and Edinburgh.
4. Store data in a relational PostgreSQL database with integrity constraints.
5. Prevent duplicate business records through database keys and UPSERT operations.
6. Record ingestion outcomes for monitoring and troubleshooting.
7. Schedule repeated ingestion approximately every hour.
8. Deploy the database and collector using Docker Compose.
9. Validate data quality, scheduling, failure handling, and persistence.
10. Support future analysis and visualization with Metabase.

## 3. Data Sources

### 3.1 Carbon Intensity API

The project uses the [Carbon Intensity API](https://carbonintensity.org.uk/) to retrieve:

- Carbon intensity forecasts for a 48-hour forward window and actual values when provided.
- Historical electricity generation mix, including percentages by fuel type.

The collector calls `/intensity/{timestamp}/fw48h` for Carbon and `/generation/{from}/{to}` for Generation. The number of Carbon records can vary. An unavailable Carbon Actual value is stored as `NULL` if no actual value is known. An update with an unavailable Actual preserves any previously stored Actual.

For Generation, `H` is the current UTC hour boundary. The collector requests `[max(H−3h, Cutover), H)` and does not automatically retrieve periods before Cutover. If no eligible hour has closed, it reports `NOT_DUE` and makes no Generation request. Successive windows overlap and can recover missing periods if the source supplies them later. Complete long-term coverage is not guaranteed.

Response coverage describes valid periods in the current response. Database coverage describes valid periods already stored for the requested window. The collector stores valid periods from partial responses. It warns when the total for a period differs from 100% by more than one percentage point and preserves source percentages without normalization.

### 3.2 Open-Meteo API

The project uses the [Open-Meteo API](https://open-meteo.com/) to retrieve 48 hourly forecast timestamps per city for London, Manchester, and Edinburgh, with UTC timestamps and the following fields:

- Wind speed at 80 m (`wind_speed_80m`)
- Wind direction at 80 m (`wind_direction_80m`)
- Wind speed at 180 m (`wind_speed_180m`)
- Wind direction at 180 m (`wind_direction_180m`)
- Sunshine duration (`sunshine_duration`, stored as `sunshine_duration_seconds`)

A weather record is rejected if all five measurements are missing; partially missing measurements are permitted subject to validation.

## 4. Technologies

| Technology | Purpose |
|---|---|
| Python 3.13 (Docker image) | API requests, validation, and ingestion |
| `requests` | HTTP API requests |
| `psycopg` | PostgreSQL connectivity |
| PostgreSQL 18 (Docker image) | Relational data storage |
| SQL | Data validation and analysis |
| Docker | Containerized Python runtime |
| Docker Compose | Database and collector orchestration |
| Metabase | Planned data exploration and visualization |
| GitHub | Version control and team collaboration |

`requirements.txt` specifies `requests>=2.31,<3` and `psycopg>=3.3,<4`. These are version ranges rather than exact dependency pins; record installed versions when capturing reproducibility evidence.

## 5. Data Pipeline Architecture

The implemented ingestion flow is:

1. `run_hourly.py` starts `ingest_data.py` as a subprocess.
2. `ingest_data.py` validates `GENERATION_HISTORY_FROM_UTC` before connecting to PostgreSQL or collecting data, then processes Carbon Intensity, Historical Generation, and Weather.
3. API responses are validated, and records are inserted or updated using PostgreSQL `ON CONFLICT` operations.
4. Carbon forecasts are also recorded in `carbon_forecast_snapshots` when forecast values are present.
5. Each source ingestion attempt is logged in `ingestion_runs` with a final `success` or `failed` status when the logging operation completes.
6. The scheduler waits for the remainder of a 3,600-second interval after each ingestion cycle and then starts the next cycle.

### Pipeline Flow

```text
Carbon Intensity API ──┐
                       ├── Python ingestion ── PostgreSQL ── Metabase (planned)
Open-Meteo API ────────┘         ↑
                           run_hourly.py
```

## 6. Database Design

The approved schema includes eight tables:

1. `data_sources`
2. `locations`
3. `fuel_types`
4. `carbon_intensity`
5. `carbon_forecast_snapshots`
6. `generation_mix`
7. `weather_hourly`
8. `ingestion_runs`

The database schema defines seven foreign-key relationships across the eight tables. Day 3 isolated database testing verified all eight tables, the seven expected foreign-key relationships, and the reference data (2 sources, 9 fuel types, and 3 locations). All 13 SQL validation cases are recorded as PASS in the final integrated Day 3 results. See [the Day 3 test results](DAY3_TEST_PLAN.md#51-test-execution-results) for evidence and scope.

The collector uses UPSERT logic for carbon intensity, generation mix, and weather data. Carbon forecast snapshots use `ON CONFLICT DO NOTHING` for the `(intensity_id, collected_at)` key.

## 7. Docker Configuration and Local Setup

The provided Docker configuration defines:

- `db`: PostgreSQL 18, database `gb_energy_project`, user `gb_energy_user`, health check via `pg_isready`.
- `collector`: a Python 3.13-based image built from `Dockerfile`, started with `python run_hourly.py` after the database becomes healthy.
- `postgres_data`: a named volume for PostgreSQL data.
- `schema.sql`: mounted read-only as `/docker-entrypoint-initdb.d/01-schema.sql` for initialization of a new database data directory.

The collector build context uses a default-deny list with only the Dockerfile, dependency lock and two runtime Python files allowed. Compose forwards only the named collector settings. See [S1 reproducibility and security](docs/s1-reproducibility-security.md) for the verified platform, build procedure and role boundaries.

### Environment variables

Use a private local copy of `.env.example`. The database service uses the bootstrap password for its environment. The collector receives a separate password and a dedicated login with membership in `gb_collector`. Run initialization, provision approved logins separately, and verify grants before starting a collector. See [S3 migration and runtime evidence](docs/s3-ingestion-metadata.md) for fresh initialization, migration prerequisites and role setup.

Set `GENERATION_HISTORY_FROM_UTC` in the private `.env` for the main Collector before activation. Use an explicit UTC timestamp on an hour boundary in the form `YYYY-MM-DDTHH:00:00Z`. An empty, missing, or invalid value stops the pipeline before a database connection or API call.

Choose the first UTC hour boundary at or after the approved deployment activation time. If activation moves, confirm the value again before starting. Do not reuse the isolated smoke-test cutover or use deployment to backfill historical Day 3 data.

### Run the integrated services

From the project directory containing `compose.yaml`:

```bash
docker compose up -d --build
docker compose ps
docker compose logs --tail=100 collector
```

To stop services while retaining the named volume:

```bash
docker compose down
```
To start the services again without deleting the existing database volume:

```bash
docker compose up -d
docker compose ps
```
The existing PostgreSQL data is retained as long as the named volume is not removed.
 **Do not use `docker compose down -v` during persistence testing:** the `-v` option removes named volumes. Initialization scripts run when PostgreSQL initializes a fresh data directory; they are not automatically rerun against an existing populated volume.

## 8. Initial Integration Evidence

A team member reported testing the shared `feature/docker` version with `docker compose up -d --build` and SQL queries against PostgreSQL inside Docker. The reported results were:

| Check | Reported result |
|---|---|
| PostgreSQL container | `Up (healthy)` |
| Python collector | `Up` |
| Database connection | `Database connection OK` |
| Carbon intensity rows | 97 |
| Generation mix rows | 9 |
| Weather rows | 144 (48 per city) |
| Ingestion runs | 3, all `success` |
| Ingestion process | Exit code 0; scheduler logged a wait before the next run |

**Evidence provenance:** These results were reported by Jana based on her local Docker testing. The [supporting image](evidence/Day3_Jana_Docker_Integration_Evidence.png) is included in the combined branch as historical evidence. These results were not independently rerun for this README. Row counts are specific to that test execution and are not fixed acceptance thresholds because API responses and database contents may change.
## 9. Validation Status and Remaining Work

**Day 3 Closed — INT-07 Follow-up Deferred to Day 4**

The results below refer to `integration/day3` at `24cf233565daf14825d8fc5221ded462eceead43`, in `gb-carbon-day3-qc-test`. Evidence source: Team-provided PowerShell output — not yet archived in repository. The [test plan](DAY3_TEST_PLAN.md#51-test-execution-results) identifies the original outputs to archive and distinguishes them from historical evidence.

- The Collector connected to PostgreSQL over TCP. Carbon, Generation, and Weather UPSERT Update each passed using the Python implementation, a temporary table, and rollback.
- SQL-07 returned zero duplicate groups for all four tables. SQL-10 returned three PASS rows with 51 records each for Edinburgh, London, and Manchester. The team's supplemental SQL-11 check returned PASS for all 13 run records (12 `success`, one `failed`), with exit code 0 and no `finished_at` earlier than `started_at` at the time of the check. Run 6 remained `failed`.
- PostgreSQL container recreation retained the test volume. Counts and ordered full-row fingerprints, including record identifiers, matched for all five tables (SQL-09 and INT-08 PASS). See the [archived before/after evidence](evidence/SQL-09_Persistence_Before_After.md).
- INT-09 passed at the time of inspection in `gb-carbon-day3-qc-test`: one scheduler container and one `python run_hourly.py` process (PID 31579). The team reports that `db-test` was recreated with the same volume before the scheduler started. The observation does not establish continuous single-instance operation or cross-process locking.
- INT-07 remains PARTIAL. The first two automatic cycles completed successfully, with a start-to-start interval of 4062.331 seconds (+462.331 seconds; cause UNVERIFIED). The third started at `2026-11-23T20:45:52.688684722Z`, about 3599.983 seconds after the second start. Carbon (run 14) and Generation (run 15) succeeded; Weather (run 16) was logged as `failed` with a finish time and an SSL error. The process exited with code 1 and the scheduler logged `WARNING: Ingestion cycle failed with exit code 1` and `Waiting 3597 seconds before next run...`. Persistence of the London changes is unverified. The integration and QC lead reported team approval to defer the INT-07 timing investigation to Day 4. The [timing evidence](evidence/INT-07_Scheduler_Interval_Review.md) records all four UTC starts and the three intervals. INT-07 remains PARTIAL.
- INT-10 passed: the scheduler log records a fourth cycle starting automatically at `2026-11-23T21:45:52.696673809Z`, about 3600.008 seconds after the third cycle started. Carbon 17, Generation 18, and Weather 19 succeeded; the cycle exited 0 and returned to waiting. The integration and QC lead reported that Jana, Reema, and Retal accepted the natural Weather failure as the procedural substitute. See the [archived recovery evidence](evidence/INT-10_Scheduler_Failure_Recovery.md) for the source and limits of that approval and of the restart evidence.
- SQL-02, SQL-03, and SQL-04 passed in `gb-carbon-day3-qc-test`, each with exit code 0. Counts at the time of the checks were 105 Carbon records, 36 Generation records, and 51 Weather records in each of the three cities. The schema permits the 99 missing Carbon actual values; their temporal distribution is unverified. The quality checks do not change the third cycle's Weather failure. Exact query execution timestamps were not supplied. The tested code commit is identified above; `c25908c665ca43c90d06b630e1d698a925d4988f` is the later baseline documentation commit.

**Current summary:** 23 tests (13 SQL, 10 integration) — 22 PASS, 1 PARTIAL, 0 FAIL, 0 NOT TESTED. Day 3 work is closed with the INT-07 follow-up open, as reported by the integration and QC lead. Original team approval messages were not independently reviewed.

**Known limitation:** Carbon intensity and generation mix share the `carbon_intensity` data-source ID in `ingestion_runs`. Use supporting logs and data tables to distinguish their operations.

### Day 4 alignment and validation

The approved [Day 4 alignment and validation notes](docs/day4-alignment-and-validation.md) describe the T1 analytical rules, accepted T2 results and remaining evidence limits. The [patched T2 Alignment SQL](sql/t2/alignment-check.sql) is a read-only psql reference with explicit transaction-local approval and UTC window requirements. Day 5 dashboard queries will use the accepted analytical rules with their own parameters.

The historical J2 and I2 decisions retain their original limitations. Integration closed the Day 4 engineering record at 13/13, with Jana's independent R2 as the official technical outage and recovery reference. The historical closure applies to the Day 4 record. Remediation acceptance and operational activation have separate gates.

## Historical Day 3 Evidence (2026-11-22/23)

Retal's earlier isolated environment (`gb-carbon-weather-test`) initialized eight tables and reference data (2 sources, 9 fuel types, 3 locations). Baseline ingestion created 97 carbon records, 9 generation records, and 144 weather records. The injected `SIMULATED_API_FAILURE_TEST` was logged as failed run 4 with unchanged original data counts; manual runs 5–7 succeeded.

The earlier main Docker collector logged scheduler starts at 2026-11-22 22:23:40 UTC and 23:23:40 UTC, with exit code 0 for the second cycle. The historical PDF records INT-07 as PASS for that November 22 main-collector observation window. The final integrated Day 3 assessment remains PARTIAL because the first observed start-to-start interval exceeded the configured hour by 462.331 seconds. The cause is UNVERIFIED, and the investigation is deferred to Day 4.

See the [historical test report](Day3_Docker_Pipeline_Test_Report_with_Evidence.pdf) and [Day 3 screenshots](evidence/).


### Future isolated Collector runs

For a full pipeline run with `compose.test.yaml`, set `GENERATION_HISTORY_FROM_UTC` explicitly in the calling environment or in a private test environment file passed with `--env-file`. Compose forwards it to `collector-test`. An omitted value stays empty and the full pipeline fails fast. Choose an explicit cutover for each approved test environment.

### Historical isolated failure simulation — gb-carbon-weather-test

The historical procedure used the approved Docker files from Reema together with `compose.test.yaml`, `schema.sql`, and `ingest_data.py`.

The commands below target the historical Compose project `gb-carbon-weather-test`. They use `compose.test.yaml`, the `db-test` and `collector-test` services, the `gb_energy_test` database, and the project-scoped `test_postgres_data` volume. No explicit container names are set. The combined Day 3 evidence above comes from the separate project `gb-carbon-day3-qc-test`.

**Historical commands.** Copying this block as written targets `gb-carbon-weather-test` and can start or use containers and data in that project. Keep it as a record of the earlier test. For a new run, confirm the intended project, database, and volume before approving any command.

The test environment must remain separate from the main project database. The `collector-test` service is used for manually controlled testing and must not start a second hourly scheduler.
```powershell
$secure = Read-Host "Enter test database password" -AsSecureString
$env:TEST_PGPASSWORD = [System.Net.NetworkCredential]::new("", $secure).Password

docker compose -f compose.test.yaml -p gb-carbon-weather-test config --quiet

docker compose -f compose.test.yaml -p gb-carbon-weather-test up -d db-test

docker compose -f compose.test.yaml -p gb-carbon-weather-test ps

docker compose -f compose.test.yaml -p gb-carbon-weather-test exec db-test pg_isready -U gb_energy_test_user -d gb_energy_test

docker compose -f compose.test.yaml -p gb-carbon-weather-test run --rm collector-test python -c "import ingest_data; ingest_data.run_live_carbon_ingestion(fetch_function=lambda: (_ for _ in ()).throw(RuntimeError('SIMULATED_API_FAILURE_TEST')))"
 ```


The historical failure command was expected to exit nonzero. The [Day 3 Failure Simulation Procedure](DAY3_FAILURE_SIMULATION.md) documents that test project's run checks and manual recovery. Never commit `.env` or real credentials.

**Known limitation:** Carbon and Generation ingestion runs share the `carbon_intensity` `source_id` in `ingestion_runs`; their operation type cannot be distinguished from `source_id` alone.
