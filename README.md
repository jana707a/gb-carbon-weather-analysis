# Great Britain Carbon Intensity and Weather Data Analysis

This project examines how Great Britain’s electricity generation mix and carbon intensity vary alongside modelled weather. The NESO Carbon Intensity API supplies national Carbon and Generation series. Open-Meteo supplies modelled wind and sunshine forecasts for grid locations representing London, Manchester and Edinburgh. The location comparisons use the same national electricity series. The instructor accepted a 48-hour forecast horizon provided the team completed the data engineering stages and presented results in the serving layer.

## Assessor access and reproduction

| What to open | Verified source |
| --- | --- |
| Technical implementation | [Frozen Day 5 tree](https://github.com/jana707a/gb-carbon-weather-analysis/tree/f7636d2d47900ca2a60b263dce003a604dea8d72) · [day5-v01 tag](https://github.com/jana707a/gb-carbon-weather-analysis/tree/day5-v01) |
| Scientific implementation | [Academic source tree](https://github.com/jana707a/gb-carbon-weather-analysis/tree/e4a240acb6079ce5f100d7f6d06f792c3f8eb929) · [12 analysis scripts and supporting files](https://github.com/jana707a/gb-carbon-weather-analysis/tree/e4a240acb6079ce5f100d7f6d06f792c3f8eb929/academic/science) |
| Python, SQL and validation | [Collector](https://github.com/jana707a/gb-carbon-weather-analysis/blob/f7636d2d47900ca2a60b263dce003a604dea8d72/ingest_data.py) · [Hourly scheduler](https://github.com/jana707a/gb-carbon-weather-analysis/blob/f7636d2d47900ca2a60b263dce003a604dea8d72/run_hourly.py) · [Retry handling](https://github.com/jana707a/gb-carbon-weather-analysis/blob/f7636d2d47900ca2a60b263dce003a604dea8d72/fetch_retry.py) · [Pandera schemas](https://github.com/jana707a/gb-carbon-weather-analysis/blob/f7636d2d47900ca2a60b263dce003a604dea8d72/validation_schemas.py) · [Schema](https://github.com/jana707a/gb-carbon-weather-analysis/blob/f7636d2d47900ca2a60b263dce003a604dea8d72/schema.sql) · [Migrations](https://github.com/jana707a/gb-carbon-weather-analysis/tree/f7636d2d47900ca2a60b263dce003a604dea8d72/migrations) |
| Architecture, deployment and dashboard | [Architecture](https://github.com/jana707a/gb-carbon-weather-analysis/blob/f7636d2d47900ca2a60b263dce003a604dea8d72/docs/release/day5-v01/ARCHITECTURE.md) · [ER diagram](https://github.com/jana707a/gb-carbon-weather-analysis/blob/f7636d2d47900ca2a60b263dce003a604dea8d72/docs/release/day5-v01/ERD.md) · [Technical reproduction guide](https://github.com/jana707a/gb-carbon-weather-analysis/blob/f7636d2d47900ca2a60b263dce003a604dea8d72/docs/release/day5-v01/REPRODUCTION.md) · [Metabase configuration](https://github.com/jana707a/gb-carbon-weather-analysis/blob/f7636d2d47900ca2a60b263dce003a604dea8d72/analytics/day5/v01/configure-metabase.ps1) · [Dashboard and analytical SQL](https://github.com/jana707a/gb-carbon-weather-analysis/tree/f7636d2d47900ca2a60b263dce003a604dea8d72/analytics/day5/v01) |
| Runtime and storage tools | [Dockerfile](https://github.com/jana707a/gb-carbon-weather-analysis/blob/f7636d2d47900ca2a60b263dce003a604dea8d72/Dockerfile) · [Day 5 Compose](https://github.com/jana707a/gb-carbon-weather-analysis/blob/f7636d2d47900ca2a60b263dce003a604dea8d72/compose.day5.yaml) · [Dependency lock](https://github.com/jana707a/gb-carbon-weather-analysis/blob/f7636d2d47900ca2a60b263dce003a604dea8d72/requirements.lock) · [PostgreSQL–Parquet storage tools](https://github.com/jana707a/gb-carbon-weather-analysis/blob/f7636d2d47900ca2a60b263dce003a604dea8d72/tools/academic_storage/README.md) |
| Scientific reproduction | [Inputs, commands, versions and limitations](https://github.com/jana707a/gb-carbon-weather-analysis/blob/e4a240acb6079ce5f100d7f6d06f792c3f8eb929/academic/science/REPRODUCTION.md) · [Script manifest](https://github.com/jana707a/gb-carbon-weather-analysis/blob/e4a240acb6079ce5f100d7f6d06f792c3f8eb929/academic/science/SCIENCE_SCRIPT_MANIFEST.csv) |
| Data and software notices | [Technical sources and attribution](https://github.com/jana707a/gb-carbon-weather-analysis/blob/f7636d2d47900ca2a60b263dce003a604dea8d72/docs/release/day5-v01/SOURCES.md) · [Scientific source notices](https://github.com/jana707a/gb-carbon-weather-analysis/blob/e4a240acb6079ce5f100d7f6d06f792c3f8eb929/academic/science/DATA_SOURCE_NOTICES.md) |

The technical guide describes a clean target, dependency pins and the local Metabase readback. The scientific guide identifies the required stored inputs and their checksums. Protected inputs and original assessment evidence follow the authorised course channel.

Use the commit-pinned trees for citations and assessed source. The academic branch adds the scientific supplement to the unchanged technical release.

## Data engineering lifecycle

| Stage | Implementation |
|---|---|
| Generation | NESO supplies national Carbon forecasts, available published Actual estimates and Generation shares. Open-Meteo supplies modelled wind and sunshine forecasts. The forecast valid time, provider issue time and collector retrieval time are distinct. |
| Ingestion | A containerised Python collector schedules approved UTC windows, applies bounded retries and records dependency-aware task outcomes, attempts and receipts. |
| Transformation and storage | Python flattens JSON and applies Pandera and semantic checks. PostgreSQL is the canonical database, with foreign keys, idempotent upserts, forecast snapshots, scoped lineage and restricted quarantine. SQL checks completeness before serving aggregates. |
| Serving | Metabase OSS serves analytical results from PostgreSQL through a scoped reader. The dashboard has native Date Range, City and Fuel Type filters within their documented routing. |

The default branch preserves the historical development record and provides this guide. Use the pinned release paths for setup and current code. Some older files describe planned work, reference different deployment identities or document a failed or superseded approach. Each remains evidence for its own revision.

## Selected verified results

- **Historical I03.** Across six scheduled collection slots, all 29 recorded HTTP attempts returned HTTP 200, with no recorded retries. The run collected from all three sources and stored no usable Carbon Actual values in that window.
- **Stage D fallback.** The retained acceptance verified 18/18 saved questions. The fallback collected Carbon and Weather and recorded Generation as NOT_DUE. AC04 typed-date entry remains partial. The calendar picker is the documented workaround.
- **Derived storage.** The Parquet export partitions facts by dataset and UTC date and contains ten files and 369 rows. Metabase serves from PostgreSQL.
- **Forecast evaluation.** Original O09 remains **0/4 UNMET**. The separate retrospective C2 comparison matched earlier forecasts to later NESO Actual estimates for four valid-time keys (**4/4**). MAE was **16.75 gCO₂/kWh** and signed bias was **+16.75 gCO₂/kWh** (forecast minus later Actual estimate). The result applies to those four pairs. The complete original historical candidate population is unavailable.

The final report, presentation and assessed demonstration are separate course deliverables.

## Team responsibilities

Jana led acquisition, scheduling and carbon analytics. Reema led containerisation, recovery and generation quality. Rital led SQL validation, weather and paired analytics. Joori led central integration and acceptance. Following Joori’s integration handoff, Jana completed academic source delivery, repository verification and public publication. Joori independently reviewed the published source and verified the public assessor links. Engineering and scientific work remains credited to the original contributors.

## Data credits

National electricity data are from the [NESO Carbon Intensity API](https://www.carbonintensity.org.uk/). Weather forecast data are from [Open-Meteo](https://open-meteo.com/). The [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/) data attribution covers those sources within the documented scope. Project transformations include UTC alignment, validation, aggregation and pairing. See the [weather attribution guide](https://github.com/jana707a/gb-carbon-weather-analysis/blob/f7636d2d47900ca2a60b263dce003a604dea8d72/docs/release/day5-v01/WEATHER_ATTRIBUTION.md) and the source notices above for applicable provider credits and terms. Project code licensing is a separate matter.
