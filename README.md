# Great Britain Carbon Intensity and Weather Data Analysis

**Documentation Status:** Day 3 integration evidence collected; some SQL and scheduler failure-recovery requirements remain under review. See `DAY3_TEST_PLAN.md` §5.1.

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
- The current electricity generation mix, including percentages by fuel type.

The Python collector calls the `/intensity/{timestamp}/fw48h` and `/generation` endpoints. The number of returned carbon records can vary.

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
2. `ingest_data.py` connects to PostgreSQL and retrieves carbon intensity, generation mix, and weather data from the APIs.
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

The database schema defines seven foreign-key relationships across the eight tables. Day 3 isolated database testing verified all eight tables, the seven expected foreign-key relationships, and the reference data (2 sources, 9 fuel types, and 3 locations). Other SQL validation cases remain under REVIEW or PENDING as documented in DAY3_TEST_PLAN.md.

The collector uses UPSERT logic for carbon intensity, generation mix, and weather data. Carbon forecast snapshots use `ON CONFLICT DO NOTHING` for the `(intensity_id, collected_at)` key.

## 7. Docker Configuration and Local Setup

The provided Docker configuration defines:

- `db`: PostgreSQL 18, database `gb_energy_project`, user `gb_energy_user`, health check via `pg_isready`.
- `collector`: a Python 3.13-based image built from `Dockerfile`, started with `python run_hourly.py` after the database becomes healthy.
- `postgres_data`: a named volume for PostgreSQL data.
- `schema.sql`: mounted read-only as `/docker-entrypoint-initdb.d/01-schema.sql` for initialization of a new database data directory.

The `.dockerignore` excludes `.env`, virtual environments, Git metadata, caches, IDE files, and `evidence/` from the Docker build context. It does not replace `.gitignore` for preventing secrets from being committed to Git.

### Environment variables

Create a local `.env` file based on `.env.example` and replace the placeholder password with a strong local password. Do not commit `.env` to GitHub.

```dotenv
PGHOST=db
PGPORT=5432
PGDATABASE=gb_energy_project
PGUSER=gb_energy_user
PGPASSWORD=replace_with_a_private_password
```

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

**Evidence provenance:** These results were reported by Jana based on her local Docker testing. The supporting image (`evidence/Day3_Jana_Docker_Integration_Evidence.png`) is currently in the `jana-pipeline` branch and will be available in the combined version after integration. These results were not independently rerun for this README. Row counts are specific to that test execution and are not fixed acceptance thresholds because API responses and database contents may change.
## 9. Validation Status and Remaining Work

The project has a prepared `validation_queries.sql` file and `DAY3_TEST_PLAN.md`. The test plan contains 23 planned cases (13 SQL validation cases and 10 integration cases); this count does **not** mean all 23 still need independent execution. Initial Docker startup, connectivity, ingestion, and ingestion logging have already been reported successful by Jana.

The Day 3 tests have been partially completed and documented. The isolated test environment successfully initialized the database, verified reference data, and completed baseline ingestion. Controlled Carbon API failure logging and subsequent manual recovery were also verified. The main Docker collector completed two scheduled ingestion cycles approximately one hour apart.

Some SQL validation cases remain under review or pending because the available evidence does not establish full completion of every test requirement. Automatic scheduler recovery after a failed scheduled cycle and prevention of multiple independent scheduler instances have not been verified.

For the exact PASS, REVIEW, and PENDING status of each test case, refer to Section 5.1 of `DAY3_TEST_PLAN.md` and the supporting Day 3 evidence.

**Known limitation:** Carbon intensity and generation mix ingestion runs both use the `carbon_intensity` data-source ID in `ingestion_runs`. The table does not independently label these two ingestion operation types, so distinguish them using supporting logs and the corresponding data tables rather than assuming `source_id` alone identifies the operation.
**Scheduler limitation:** `run_hourly.py` runs cycles sequentially within one process and logs nonzero exit codes, but it does not implement a cross-process lock. A single Compose collector service does not, by itself, prove that no other scheduler process can run independently.


## Day 3 Verified Results and Evidence (2026-11-22/23)

The isolated test environment (`gb-carbon-weather-test`) initialized eight tables and reference data (2 sources, 9 fuel types, 3 locations). Baseline ingestion created 97 carbon records, 9 generation records and 144 weather records. A deliberately injected Carbon fetch exception was logged as run 4 `failed` with `SIMULATED_API_FAILURE_TEST`; original data counts remained unchanged. A subsequent **manual** ingestion succeeded as runs 5–7.

The **main** Docker collector separately logged scheduler starts at 2026-11-22 22:23:40 UTC and 23:23:40 UTC and exit code 0 for the second cycle. One scheduler process was observed at inspection time. Neither a cross-process lock nor **automatic scheduler recovery after a failed scheduled cycle** has been verified.

See [the Day 3 test plan](DAY3_TEST_PLAN.md), [test report](Day3_Docker_Pipeline_Test_Report_with_Evidence.pdf), and [Day 3 screenshots](evidence/). SQL cases are marked individually as PASS, REVIEW, or PENDING according to available results. Evidence from teammates is identified separately from local test runs.

### Safe isolated failure simulation

The full Docker test environment requires the approved `Dockerfile`, `compose.yaml`, and `.env.example` from Reema's integrated Docker version, together with the required project files. These files are not all included in the `feature/testing-docs` branch alone.

The isolated test environment uses `compose.test.yaml`, a separate Compose project named `gb-carbon-weather-test`, the test database `gb_energy_test`, the `db-test` service, and a dedicated named volume.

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


The failure command intentionally exits nonzero; confirm run status and message in the **test** database. For full reproducible steps, see [Day 3 Failure Simulation Procedure](DAY3_FAILURE_SIMULATION.md). Never commit `.env` or real credentials.

**Known limitation:** Carbon and Generation ingestion runs share the `carbon_intensity` `source_id` in `ingestion_runs`; their operation type cannot be distinguished from `source_id` alone.
