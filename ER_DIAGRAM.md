
# ER Diagram — Day 1 Final Design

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

## S3 runtime metadata extension

```mermaid
erDiagram
    ingestion_runs ||--o| task_runs : "run_id (S3 only)"
    pipeline_cycles ||--o{ task_runs : "cycle_id"
    mapping_versions ||--o{ task_runs : "dataset + mapping_version"
    task_runs ||--o{ quarantine : "run_id"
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
