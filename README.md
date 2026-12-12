# Great Britain Carbon Intensity and Weather Data Analysis

This project examines how Great Britain’s electricity generation mix, carbon intensity and modeled weather vary over time. The team used the NESO Carbon Intensity API and Open-Meteo for London, Manchester and Edinburgh. The instructor accepted a 48-hour forecast horizon provided the team completed the data engineering stages and presented results in the serving layer.

## Assessor access and reproduction

| What to open | Verified source |
| --- | --- |
| Technical implementation | [Frozen Day 5 tree](https://github.com/jana707a/gb-carbon-weather-analysis/tree/f7636d2d47900ca2a60b263dce003a604dea8d72) · [day5-v01 tag](https://github.com/jana707a/gb-carbon-weather-analysis/tree/day5-v01) |
| Scientific implementation | [Academic source tree](https://github.com/jana707a/gb-carbon-weather-analysis/tree/e4a240acb6079ce5f100d7f6d06f792c3f8eb929) · [12 analysis scripts and supporting files](https://github.com/jana707a/gb-carbon-weather-analysis/tree/e4a240acb6079ce5f100d7f6d06f792c3f8eb929/academic/science) |
| Python, SQL and validation | [Collector](https://github.com/jana707a/gb-carbon-weather-analysis/blob/f7636d2d47900ca2a60b263dce003a604dea8d72/ingest_data.py) · [Pandera schemas](https://github.com/jana707a/gb-carbon-weather-analysis/blob/f7636d2d47900ca2a60b263dce003a604dea8d72/validation_schemas.py) · [Schema](https://github.com/jana707a/gb-carbon-weather-analysis/blob/f7636d2d47900ca2a60b263dce003a604dea8d72/schema.sql) · [Migrations](https://github.com/jana707a/gb-carbon-weather-analysis/tree/f7636d2d47900ca2a60b263dce003a604dea8d72/migrations) |
| Architecture, deployment and dashboard | [Architecture](https://github.com/jana707a/gb-carbon-weather-analysis/blob/f7636d2d47900ca2a60b263dce003a604dea8d72/docs/release/day5-v01/ARCHITECTURE.md) · [ER diagram](https://github.com/jana707a/gb-carbon-weather-analysis/blob/f7636d2d47900ca2a60b263dce003a604dea8d72/docs/release/day5-v01/ERD.md) · [Technical reproduction guide](https://github.com/jana707a/gb-carbon-weather-analysis/blob/f7636d2d47900ca2a60b263dce003a604dea8d72/docs/release/day5-v01/REPRODUCTION.md) · [Dashboard and analytical SQL](https://github.com/jana707a/gb-carbon-weather-analysis/tree/f7636d2d47900ca2a60b263dce003a604dea8d72/analytics/day5/v01) |
| Scientific reproduction | [Inputs, commands, versions and limitations](https://github.com/jana707a/gb-carbon-weather-analysis/blob/e4a240acb6079ce5f100d7f6d06f792c3f8eb929/academic/science/REPRODUCTION.md) · [Script manifest](https://github.com/jana707a/gb-carbon-weather-analysis/blob/e4a240acb6079ce5f100d7f6d06f792c3f8eb929/academic/science/SCIENCE_SCRIPT_MANIFEST.csv) |
| Data and software notices | [Technical sources and attribution](https://github.com/jana707a/gb-carbon-weather-analysis/blob/f7636d2d47900ca2a60b263dce003a604dea8d72/docs/release/day5-v01/SOURCES.md) · [Scientific source notices](https://github.com/jana707a/gb-carbon-weather-analysis/blob/e4a240acb6079ce5f100d7f6d06f792c3f8eb929/academic/science/DATA_SOURCE_NOTICES.md) |

The technical guide describes a clean target, dependency pins and the local Metabase readback. The scientific guide identifies the required stored inputs and their checksums. Protected inputs and original assessment evidence follow the authorised course channel. The original O09 cohort had no eligible pairs (0/4); C2 paired four retrospective observations within its fixed cohort (4/4). The complete historical candidate population is unavailable.

Use the commit-pinned trees for citations and assessed source. The academic branch adds the scientific supplement to the unchanged technical release.

## Data engineering lifecycle

| Stage | Implementation |
|---|---|
| Generation | NESO supplies national Carbon forecasts, available published Actual estimates and Generation shares. Open-Meteo supplies modeled wind and sunshine. The forecast valid time, provider issue time and collector retrieval time are distinct. |
| Ingestion | A Dockerized Python collector uses approved UTC windows, bounded retries and dependency-aware task outcomes. It records attempts and receipts. |
| Transformation and storage | Python validates and flattens JSON. PostgreSQL applies foreign keys, UPSERTs, forecast snapshots and field lineage. SQL checks completeness before serving aggregates. A verified Parquet export partitions facts by dataset and UTC date. |
| Serving | Metabase OSS connects through a scoped PostgreSQL reader. The dashboard has 18 analytical questions and native Date Range, City and Fuel Type filters within their documented routing. |

The default branch preserves the historical development record and provides this guide. Use the pinned release paths for setup and current code. Some older files describe planned work, reference different deployment identities or document a failed or superseded approach. Each remains evidence for its own revision.

The earlier central I03 run collected all three sources. The later Stage D fallback verified Carbon and Weather on committed data and recorded Generation NOT_DUE. The final report, presentation and assessed demonstration are separate course deliverables.

## Team responsibilities

Jana led acquisition, scheduling and carbon analytics. Reema led containerisation, recovery and generation quality. Rital led SQL validation, weather and paired analytics. Jori led central integration and acceptance. Following the integration handoff, Jana coordinated academic source delivery and repository verification. Engineering and scientific work remains credited to the original contributors.
