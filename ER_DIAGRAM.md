# PostgreSQL ERD — accepted S4 schema

```mermaid
erDiagram
    data_sources ||--o{ carbon_intensity : provides
    data_sources ||--o{ generation_mix : provides
    data_sources ||--o{ weather_hourly : provides
    data_sources ||--o{ ingestion_runs : logs
    locations ||--o{ weather_hourly : identifies
    fuel_types ||--o{ generation_mix : categorizes
    carbon_intensity ||--o{ carbon_forecast_snapshots : retains

    data_sources {
        smallint source_id PK
        text source_name UK
        text api_url
    }

    locations {
        smallint location_id PK
        text city UK
        numeric latitude
        numeric longitude
    }

    fuel_types {
        smallint fuel_id PK
        text fuel_code UK
    }

    carbon_intensity {
        bigint intensity_id PK
        smallint source_id FK
        timestamptz period_start
        timestamptz period_end
        numeric forecast_value
        numeric actual_value
        text intensity_index
        timestamptz last_collected_at
    }

    carbon_forecast_snapshots {
        bigint snapshot_id PK
        bigint intensity_id FK
        timestamptz collected_at
        numeric forecast_value
    }

    generation_mix {
        bigint generation_id PK
        smallint source_id FK
        smallint fuel_id FK
        timestamptz period_start
        timestamptz period_end
        numeric percentage
        timestamptz last_collected_at
    }

    weather_hourly {
        bigint weather_id PK
        smallint source_id FK
        smallint location_id FK
        timestamptz valid_at
        numeric wind_speed_80m
        numeric wind_direction_80m
        numeric wind_speed_180m
        numeric wind_direction_180m
        numeric sunshine_duration_seconds
        timestamptz last_collected_at
    }

    ingestion_runs {
        bigint run_id PK
        smallint source_id FK
        timestamptz started_at
        timestamptz finished_at
        text status
        int inserted_rows
        int updated_rows
        text error_message
    }
```

## Runtime metadata from migrations 001–003

```mermaid
erDiagram
    ingestion_runs ||--o| task_runs : "run_id"
    pipeline_cycles ||--o{ task_runs : "cycle_id"
    mapping_versions ||--o{ task_runs : "dataset + mapping_version"
    task_runs ||--o{ quarantine : "run_id"
    task_runs ||--o{ fetch_attempts : "run_id"
    pipeline_cycles ||--o{ task_outcomes : "cycle_id"
    task_runs o|--o| task_outcomes : "optional run_id"
    pipeline_cycles {
        uuid cycle_id PK
        text job_key
    }
    mapping_versions {
        text dataset PK
        text version PK
        jsonb fields
    }
    task_runs {
        bigint run_id PK,FK
        uuid cycle_id FK
        text task_key
        text dataset FK
        text mapping_version FK
        text validation_version
        text endpoint
        timestamptz requested_start
        timestamptz requested_end
        timestamptz observed_at
        jsonb returned_coverage
        jsonb provenance
        integer accepted_count
        integer unchanged_rows
        boolean quarantine_failed
    }
    fetch_attempts {
        bigint run_id PK,FK
        smallint operation PK
        smallint attempt PK
        text provider
        timestamptz started_at
        timestamptz finished_at
        integer http_status
        text outcome
        text reason
        double delay_seconds
    }
    task_outcomes {
        uuid cycle_id PK,FK
        text task_key PK
        bigint run_id FK,UK
        text outcome
        text prerequisite
        text reason
        timestamptz recorded_at
    }
    quarantine {
        bigint rejection_id PK
        bigint run_id FK
        timestamptz rejected_at
        text scope
        text reason
        jsonb payload
        boolean truncated
    }
```

S3 objects live in `ingestion_meta`. Each cycle/task pair is unique. The task mapping is a composite FK and old ingestion runs have no fabricated task record. Request times, observation, coverage, provenance and fact counts can be unknown. Quarantine payloads are capped at 8,192 bytes. `run_lineage` and `dataset_freshness` are views derived from the linked rows, with freshness restricted to successful executions.


Migration 003 keys request attempts by (run_id, operation, attempt) and task outcomes by (cycle_id, task_key). A skipped or not_due outcome has no linked run. Retry bookkeeping belongs to the requesting run. The earlier base schema retains the fact business keys and foreign keys described in the [architecture notes](docs/s5-accepted-architecture.md).
