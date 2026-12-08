# Day 5 PostgreSQL project database ERD

These diagrams show the 21 physical project tables, 28 physical FK relationships and selected attributes. Types, composite key order and additional constraints are defined by [schema.sql](../../../schema.sql) and M001–M006 in the [migration order](REPRODUCTION.md). The clean rehearsal reconciles this diagram against the catalog. Prefixes META, CARBON and DATASET identify the `ingestion_meta`, `carbon_private` and `dataset_lineage_private` schemas for operational and lineage tables.

```mermaid
erDiagram
  DATA_SOURCES {
    smallint source_id PK
    text source_name UK
    text api_url
  }
  LOCATIONS {
    smallint location_id PK
    text city UK
    numeric latitude "8,5"
    numeric longitude "8,5"
  }
  FUEL_TYPES {
    smallint fuel_id PK
    text fuel_code UK
  }
  CARBON_INTENSITY {
    bigint intensity_id PK
    smallint source_id FK
    timestamptz period_start
    timestamptz period_end
    numeric forecast_value "9,2 nullable"
    numeric actual_value "9,2 nullable"
  }
  CARBON_FORECAST_SNAPSHOTS {
    bigint snapshot_id PK
    bigint intensity_id FK
    timestamptz collected_at
    numeric forecast_value "9,2"
  }
  GENERATION_MIX {
    bigint generation_id PK
    smallint source_id FK
    smallint fuel_id FK
    timestamptz period_start
    timestamptz period_end
    numeric percentage "5,2"
  }
  WEATHER_HOURLY {
    bigint weather_id PK
    smallint source_id FK
    smallint location_id FK
    timestamptz valid_at
    numeric wind_speed_80m "8,2 nullable"
    numeric wind_speed_180m "8,2 nullable"
    numeric wind_direction_80m "6,2 nullable"
    numeric wind_direction_180m "6,2 nullable"
    numeric sunshine_duration_seconds "8,2 nullable"
  }
  INGESTION_RUNS {
    bigint run_id PK
    smallint source_id FK
    timestamptz started_at
    timestamptz finished_at "nullable"
    text status
  }
  DATA_SOURCES ||--o{ CARBON_INTENSITY : source
  DATA_SOURCES ||--o{ GENERATION_MIX : source
  DATA_SOURCES ||--o{ WEATHER_HOURLY : source
  DATA_SOURCES ||--o{ INGESTION_RUNS : source
  FUEL_TYPES ||--o{ GENERATION_MIX : fuel
  LOCATIONS ||--o{ WEATHER_HOURLY : location
  CARBON_INTENSITY ||--o{ CARBON_FORECAST_SNAPSHOTS : fact
```

```mermaid
erDiagram
  META_MAPPING_VERSIONS {
    text dataset PK
    text version PK
    jsonb fields
  }
  META_PIPELINE_CYCLES {
    uuid cycle_id PK
    text job_key
  }
  META_TASK_RUNS {
    bigint run_id PK, FK
    uuid cycle_id FK
    text task_key
    text dataset FK
    text mapping_version FK
    jsonb provenance "nullable"
  }
  META_FETCH_ATTEMPTS {
    bigint run_id PK, FK
    smallint operation PK
    smallint attempt PK
    integer http_status "nullable"
    smallint weather_location_id FK "nullable"
  }
  META_TASK_OUTCOMES {
    uuid cycle_id PK, FK
    text task_key PK
    bigint run_id FK, UK "nullable"
    text outcome
  }
  META_QUARANTINE {
    bigint rejection_id PK
    bigint run_id FK
    smallint carbon_operation FK "nullable"
    smallint carbon_attempt FK "nullable"
    jsonb payload
  }
  CARBON_POLICY {
    boolean singleton PK
    uuid deployment_id UK
    boolean history_enabled
    uuid active_cycle FK "nullable"
  }
  CARBON_OPERATIONS {
    bigint run_id PK, FK
    smallint operation PK, FK
    smallint accepted_attempt FK "nullable"
    text status
  }
  CARBON_ACTUAL_STATE {
    bigint intensity_id PK, FK
    bigint run_id FK
    smallint operation FK
    timestamptz observed_at
    timestamptz changed_at "nullable"
  }
  CARBON_LINEAGE_RECEIPTS {
    bigint run_id PK, FK
    smallint operation PK, FK
    smallint attempt FK
    jsonb document
  }
  CARBON_LINEAGE_ORIGINS {
    bigint intensity_id PK, FK
    text field PK
    bigint run_id FK
    smallint operation FK
    smallint attempt FK
  }
  DATASET_RECEIPTS {
    bigint run_id PK, FK
    smallint operation PK, FK
    smallint attempt FK
    jsonb document
  }
  DATASET_ORIGINS {
    text dataset PK
    bigint fact_id PK
    text field PK
    bigint run_id FK
    smallint operation FK
    smallint attempt FK
  }
  INGESTION_RUNS ||--o| META_TASK_RUNS : extends
  META_PIPELINE_CYCLES ||--o{ META_TASK_RUNS : cycle
  META_MAPPING_VERSIONS ||--o{ META_TASK_RUNS : mapping
  META_TASK_RUNS ||--o{ META_FETCH_ATTEMPTS : run
  META_TASK_RUNS ||--o{ META_QUARANTINE : run
  META_PIPELINE_CYCLES ||--o{ META_TASK_OUTCOMES : cycle
  META_TASK_RUNS o|--o| META_TASK_OUTCOMES : optional_run
  LOCATIONS o|--o{ META_FETCH_ATTEMPTS : weather_location
  META_PIPELINE_CYCLES o|--o| CARBON_POLICY : optional_active_cycle
  META_TASK_RUNS ||--o{ CARBON_OPERATIONS : run
  META_FETCH_ATTEMPTS o|--o| CARBON_OPERATIONS : accepted_attempt
  CARBON_OPERATIONS o|--o{ META_QUARANTINE : carbon_operation
  META_FETCH_ATTEMPTS o|--o{ META_QUARANTINE : carbon_attempt
  CARBON_INTENSITY ||--o| CARBON_ACTUAL_STATE : fact
  CARBON_OPERATIONS ||--o{ CARBON_ACTUAL_STATE : observation
  CARBON_OPERATIONS ||--o| CARBON_LINEAGE_RECEIPTS : operation
  META_FETCH_ATTEMPTS ||--o| CARBON_LINEAGE_RECEIPTS : attempt
  CARBON_INTENSITY ||--o{ CARBON_LINEAGE_ORIGINS : fact
  CARBON_LINEAGE_RECEIPTS ||--o{ CARBON_LINEAGE_ORIGINS : receipt
  META_FETCH_ATTEMPTS ||--o| DATASET_RECEIPTS : attempt
  DATASET_RECEIPTS ||--o{ DATASET_ORIGINS : receipt
```

Task mapping uses `(dataset, mapping_version)` → `(dataset, version)`. Fetch attempt identity is `(run_id, operation, attempt)`. Carbon operations use `(run_id, operation)` with an optional `accepted_attempt` to complete the attempt FK. Quarantine keeps its run FK and nullable Carbon operation and attempt FKs. Each lineage receipt table has PK `(run_id, operation)` and a unique `(run_id, operation, attempt)` for origin bindings. Dataset origins use `(dataset, fact_id, field)`; their connection to Generation and Weather facts is logical, not a physical FK.

The ordered physical column bindings below were checked against the retained catalog. In the diagrams, a nullable source FK allows zero parent rows for the child. A child PK or unique constraint covered by the source columns bounds the reverse relation to one. The policy's primary key and `CHECK (singleton)` also bound it to one. Nullable composite FKs use `MATCH SIMPLE`. No link implies a parent is required to have children.

| Referencing key (child) | Referenced key (parent) |
|---|---|
| `carbon_private.actual_state(intensity_id)` | `public.carbon_intensity(intensity_id)` |
| `carbon_private.actual_state(run_id,operation)` | `carbon_private.operations(run_id,operation)` |
| `carbon_private.lineage_origins(intensity_id)` | `public.carbon_intensity(intensity_id)` |
| `carbon_private.lineage_origins(run_id,operation,attempt)` | `carbon_private.lineage_receipts(run_id,operation,attempt)` |
| `carbon_private.lineage_receipts(run_id,operation)` | `carbon_private.operations(run_id,operation)` |
| `carbon_private.lineage_receipts(run_id,operation,attempt)` | `ingestion_meta.fetch_attempts(run_id,operation,attempt)` |
| `carbon_private.operations(run_id)` | `ingestion_meta.task_runs(run_id)` |
| `carbon_private.operations(run_id,operation,accepted_attempt)` | `ingestion_meta.fetch_attempts(run_id,operation,attempt)` |
| `carbon_private.policy(active_cycle)` | `ingestion_meta.pipeline_cycles(cycle_id)` |
| `dataset_lineage_private.origins(run_id,operation,attempt)` | `dataset_lineage_private.receipts(run_id,operation,attempt)` |
| `dataset_lineage_private.receipts(run_id,operation,attempt)` | `ingestion_meta.fetch_attempts(run_id,operation,attempt)` |
| `ingestion_meta.fetch_attempts(run_id)` | `ingestion_meta.task_runs(run_id)` |
| `ingestion_meta.fetch_attempts(weather_location_id)` | `public.locations(location_id)` |
| `ingestion_meta.quarantine(run_id)` | `ingestion_meta.task_runs(run_id)` |
| `ingestion_meta.quarantine(run_id,carbon_operation)` | `carbon_private.operations(run_id,operation)` |
| `ingestion_meta.quarantine(run_id,carbon_operation,carbon_attempt)` | `ingestion_meta.fetch_attempts(run_id,operation,attempt)` |
| `ingestion_meta.task_outcomes(cycle_id)` | `ingestion_meta.pipeline_cycles(cycle_id)` |
| `ingestion_meta.task_outcomes(run_id)` | `ingestion_meta.task_runs(run_id)` |
| `ingestion_meta.task_runs(cycle_id)` | `ingestion_meta.pipeline_cycles(cycle_id)` |
| `ingestion_meta.task_runs(dataset,mapping_version)` | `ingestion_meta.mapping_versions(dataset,version)` |
| `ingestion_meta.task_runs(run_id)` | `public.ingestion_runs(run_id)` |
| `public.carbon_forecast_snapshots(intensity_id)` | `public.carbon_intensity(intensity_id)` |
| `public.carbon_intensity(source_id)` | `public.data_sources(source_id)` |
| `public.generation_mix(fuel_id)` | `public.fuel_types(fuel_id)` |
| `public.generation_mix(source_id)` | `public.data_sources(source_id)` |
| `public.ingestion_runs(source_id)` | `public.data_sources(source_id)` |
| `public.weather_hourly(location_id)` | `public.locations(location_id)` |
| `public.weather_hourly(source_id)` | `public.data_sources(source_id)` |

The six project views are listed below. View dependencies are read paths and impose no physical FKs.

| View (all in ingestion_meta) | Source dependency and purpose |
|---|---|
| run_lineage | public.ingestion_runs, ingestion_meta.task_runs, ingestion_meta.pipeline_cycles, public.data_sources and a count from ingestion_meta.quarantine. Run, cycle, mapping and rejection-count context. No quarantine payloads. |
| dataset_freshness | ingestion_meta.task_runs and public.ingestion_runs. Successful observation timestamps by dataset. |
| carbon_operation_audit | carbon_private.operations and ingestion_meta.fetch_attempts. Approved operation and final-attempt projection. |
| carbon_field_freshness | carbon_private.operations and carbon_private.actual_state. Carbon field observation and change metrics. |
| serving_input_origins | Restricted lineage receipts and origins with approved field and provenance projection. See [M006](../../../migrations/006_generation_weather_lineage.sql) for the effective projection and dependencies. |
| day5_v07_cycle_status | Accepted slots and eligible matching cycles, outcomes and run/policy evidence. See [V07](../../../deploy/day5/v07-serving-proposed.sql) for exact scope. |

The distinct Metabase application database and the Parquet export are outside this project ERD.
