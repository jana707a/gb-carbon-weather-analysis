# Great Britain Carbon Intensity and Weather Data Analysis

A containerized Python pipeline collects, validates and stores national carbon intensity, generation mix and modeled Weather for London, Manchester and Edinburgh. PostgreSQL is the primary store, Metabase OSS serves the analytics, and a verified partitioned Parquet export provides a portable copy.

## Sources and usage

| Source | What is collected | Documentation and licence |
|---|---|---|
| NESO Carbon Intensity | Half-hour national forecasts and published Actual estimates. The collector uses the approved 48-hour forward route. Valid, published and retrieved times have different meanings. | [API documentation](https://carbon-intensity.github.io/api-definitions/) · [NESO data terms and attribution](https://github.com/carbon-intensity/terms/) |
| NESO Generation Mix | Historical national fuel shares for eligible closed UTC hours in `[max(H−3h, cutover), H)`. A window with no eligible closed hour yields NOT_DUE. | [API documentation](https://carbon-intensity.github.io/api-definitions/) · [NESO data terms and attribution](https://github.com/carbon-intensity/terms/) |
| Open-Meteo | Modeled hourly wind speed and direction at 80 m and 180 m, and sunshine duration. The collector requests 48 hourly timestamps per city and retains requested coordinates separately from returned grid coordinates when available. | [Forecast API](https://open-meteo.com/en/docs) · [Data licence and attribution](https://open-meteo.com/en/licence) · [Hosted service terms](https://open-meteo.com/en/terms) |

The project credits NESO and Open-Meteo. See [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/) and the source-specific terms above. UTC alignment, validation, selection and analytical aggregation are project transformations. The approved run charged 29 of 58 allowed HTTP attempts, all returning HTTP 200. That is run accounting; provider usage rules apply separately.

## Engineering lifecycle

1. **Ingest** with a scheduled container, bounded retries, a UTC cutover and dependency-aware task outcomes.
2. **Transform and validate** nested JSON with Pandera and temporal and domain rules. Invalid input is routed to restricted quarantine.
3. **Store and trace** with PostgreSQL keys, UPSERT, forecast snapshots, and receipt-linked field origins. Export verified data to typed dataset/UTC-date Parquet partitions.
4. **Serve** through a restricted PostgreSQL reader and Metabase. The dashboard has 18 cards and Date Range, City and Fuel Type filters. Requested coverage, operational due status and freshness remain distinct.

## Release guides and evidence

| Resource | Purpose |
|---|---|
| [Clean reproduction](docs/release/day5-v01/REPRODUCTION.md) and [deployment instructions](deploy/day5/README.md) | Pins, clean-host prerequisites, database initialization, M001–M006, access rules and dashboard setup |
| [Architecture](docs/release/day5-v01/ARCHITECTURE.md) and [database ERD](docs/release/day5-v01/ERD.md) | Release topology, identity boundaries, physical keys and lineage |
| [Owner SQL and dashboard configuration](analytics/day5/v01/README.md) | Saved questions, filter wiring and pre-live setup |
| [Serving setup evidence](analytics/day5/v01/I05_PRELIVE.md) | Recorded pre-live setup, interpreted within its historical scope |
| [Provider mechanics and attribution](docs/release/day5-v01/SOURCES.md) | Time semantics, supported usage and credits for dashboard and figures |
| [Weather provenance diagnosis](tools/academic_storage/WEATHER_PROVENANCE.md) | Request, grid and stored coordinate semantics |
| [Parquet export and comparator](tools/academic_storage/README.md) and [J-R7 evidence](docs/jr7/README.md) | Storage method and separately scoped historical measurements |
| [Isolated demonstration profile](deploy/demo/README.md) | Separately approved supervised execution and evidence capture |

For Day 5, use [compose.day5.yaml](compose.day5.yaml) and the release guides. The older Compose files, root ER diagram and Day 1–4 notes are historical references. The collector build uses the hash-pinned [requirements.lock](requirements.lock). Clean reproduction uses fresh state and keeps the collector stopped.

## Observed results and limits

The accepted run retained 106 Carbon, 90 Generation and 159 Weather facts. An executed lineage trace linked the displayed 12.55% Wind share to its contributing records and committed receipts. An isolated malformed fixture exercised Pandera rejection, committed quarantine and exclusion from facts. Refresh and saved-state persistence were verified within scope.

The Parquet snapshot contains 369 rows in 10 Parquet files. Isolated PostgreSQL and Parquet workload outputs matched. PostgreSQL had lower warmed read medians for both measured workloads and Parquet used less measured space. These observations apply to the measured dataset and workload.

There were 0/106 usable Carbon Actuals and 0/4 eligible fixed-cohort matched pairs. Weather/Generation comparisons are descriptive. The Date picker can silently normalize invalid typed values. Dashboard guidance asks users to select both dates in the calendar and verify the UTC bounds. Explicit input-error feedback remains unresolved. Final course presentation and live demonstration are separate deliverables.

## Team responsibilities

Jana led ingestion, scheduling and Carbon analytics. Reema led Docker, recovery and Generation quality. Rital led SQL validation, Weather and paired analytics. Jori led central integration and acceptance. The team retained revision-specific handoffs, peer reviews and owner responses.
