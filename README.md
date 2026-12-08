# Great Britain Carbon Intensity and Weather Data Analysis

This project examines how Great Britain’s electricity generation mix, carbon intensity and modeled weather vary over time. The team used the NESO Carbon Intensity API and Open-Meteo for London, Manchester and Edinburgh. The instructor accepted a 48-hour forecast horizon provided the team completed the data engineering stages and presented results in the serving layer.

## Start here

1. Read the [verified Day 5 release](https://github.com/jana707a/gb-carbon-weather-analysis/tree/f7636d2d47900ca2a60b263dce003a604dea8d72) or browse the [day5-v01 tag](https://github.com/jana707a/gb-carbon-weather-analysis/tree/day5-v01). Both identify the submitted technical snapshot.
2. Use the pinned [architecture](https://github.com/jana707a/gb-carbon-weather-analysis/blob/f7636d2d47900ca2a60b263dce003a604dea8d72/docs/release/day5-v01/ARCHITECTURE.md), [ERD](https://github.com/jana707a/gb-carbon-weather-analysis/blob/f7636d2d47900ca2a60b263dce003a604dea8d72/docs/release/day5-v01/ERD.md) and [clean reproduction instructions](https://github.com/jana707a/gb-carbon-weather-analysis/blob/f7636d2d47900ca2a60b263dce003a604dea8d72/docs/release/day5-v01/REPRODUCTION.md).
3. Follow the [project timeline and engineering decisions](docs/assessment/PROJECT_RECORD.md) for original milestones, corrections and historical records.
4. Use the [technical evidence index](docs/assessment/TECHNICAL_EVIDENCE.md) for independent verification, dashboard captures, storage measurements and limitations. See the [X13 attribution erratum](docs/assessment/X13_SOURCES_ERRATUM.md) alongside the release source guide.

## Data engineering lifecycle

| Stage | Implementation |
|---|---|
| Generation | NESO supplies national Carbon forecasts, available published Actual estimates and Generation shares. Open-Meteo supplies modeled wind and sunshine. The forecast valid time, provider issue time and collector retrieval time are distinct. |
| Ingestion | A Dockerized Python collector uses approved UTC windows, bounded retries and dependency-aware task outcomes. It records attempts and receipts. |
| Transformation and storage | Python validates and flattens JSON. PostgreSQL applies foreign keys, UPSERTs, forecast snapshots and field lineage. SQL checks completeness before serving aggregates. A verified Parquet export partitions facts by dataset and UTC date. |
| Serving | Metabase OSS connects through a scoped PostgreSQL reader. The dashboard has 18 analytical questions and native Date Range, City and Fuel Type filters within their documented routing. |

The default branch preserves the historical development record and provides this guide. Use the pinned release paths for setup and current code. Some older files describe planned work, reference different deployment identities or document a failed or superseded approach. Each remains evidence for its own revision.

The earlier central I03 run collected all three sources. The later Stage D fallback verified Carbon and Weather on committed data and recorded Generation NOT_DUE. The final report, presentation and assessed demonstration are separate course deliverables.
