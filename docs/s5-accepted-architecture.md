# Accepted ingestion architecture and technical evidence

Baseline for this revision: S4 `bc06f8f61812249ad9f518e67bec843a7ea71642`, accepted 29 November 2026 within demonstrated scopes. Serving is deferred.

```mermaid
flowchart LR
    A[NESO Carbon and historical Generation] --> F[Bounded synchronous HTTPS GET]
    B[Open-Meteo modeled Weather] --> F
    F --> V[Flatten JSON and validate typed Pandera batch]
    V --> P[PostgreSQL facts and Carbon snapshots]
    V --> Q[Independent restricted quarantine transaction]
    F --> L[Attempts and task outcomes linked to run and cycle]
    P --> L
    P --> T[Read-only T1/T2 alignment reference]
    T -. deferred .-> S[Future serving and Metabase]
```

The hourly scheduler runs and reaps one child at a time with a 300-second watchdog. Simulated tests cover overrun, failure and next-cycle recovery for one scheduler. The order Carbon → Generation → Weather is an execution policy. Failed upstream work records downstream skips, while Generation NOT_DUE permits Weather. Accepted partial Generation remains partial and can advance freshness when valid slots commit. See [S4 execution](s4-fetch-execution.md). Sustained current scheduling, absolute request time under OS/DNS stalls and cross-process exclusion are unverified. Forced termination can leave incomplete telemetry. Historical INT-07 remains PARTIAL and strict J2 remains BLOCKED.

REST responses are flattened into typed inline Pandera batches. Carbon uses aligned UTC half-hours, collapses identical intervals, rejects conflicting duplicates and retains previously known Actual when incoming Actual is null. Facts, forecast snapshots and success counts commit together. Generation keeps closed historical intervals, nine fuels, Decimal precision, original shares and accepted partial slots. Weather uses UTC-valid hourly modeled forecasts for London, Manchester and Edinburgh. Valid zero sunshine and field NULL remain distinct. See [S2 validation](s2-ingestion-validation.md) and the [targeted Weather review](s5-weather-validation.md).

PostgreSQL retains the approved business and foreign keys. Additive metadata, grants and execution migrations extend the [physical ERD](../ER_DIAGRAM.md). Rejected payload excerpts are bounded, projected and redacted. They commit independently before eligible writes, with a durable run link. A failed quarantine write prevents progression for the rejected response. Production role grants and migration still require authorization. Fresh and synthetic migrated targets were compared, without touching historical databases. Separately scoped operator, collector and analytics-reader roles were tested in S3. See [S3 metadata](s3-ingestion-metadata.md) and [S1 reproducibility](s1-reproducibility-security.md) for Linux/amd64 locked wheels, image digests, non-root container, build allowlist and deployment boundaries.

Run records link a job, cycle, task, dataset and source, with requested bounds where available, returned coverage, provenance, UTC observation, outcomes and versioned declared column mappings. The mapping is linked at runtime and maintained explicitly. Returned grid and supplied model metadata are kept separate from requested Weather location. Successful observation freshness can advance on identical replay; fact last_collected_at still means last insert or effective change. Failed, skipped and NOT_DUE work does not advance successful freshness. Historical unknowns stay unknown.

T1/T2 use UTC half-open intervals, explicit coverage, separate national hour/fuel and city/hour grains, independent Carbon forecast/actual completeness, duration-weighted Generation shares, wind at H and sunshine at H+1. Preserve NULL for insufficient coverage and avoid cross-city fanout or causal interpretation. The exact patched SQL remains a read-only diagnostic reference. Original T2 Docker restoration/integrity limitations stand; Native and Synthetic evidence remain scoped. Historical Generation gaps and missing original payloads remain qualified. S2 automated Docker protection FAIL and its separate bridge exception both remain part of the record. Metadata agreement does not prove historical DB integrity.

## Report appendix source inventory at S4

| Class | Tracked files |
|---|---|
| Collector, validation, orchestration | ingest_data.py, validation_schemas.py, ingestion_metadata.py, fetch_retry.py, run_hourly.py |
| Probes | verify_apis.py and test_live_carbon.py. Historical/live-capable probes, outside S5 execution |
| DDL and analytical SQL | schema.sql, validation_queries.sql, sql/t2/alignment-check.sql |
| Additive SQL | migrations/001_ingestion_metadata.sql, 002_ingestion_grants.sql, 003_fetch_execution.sql |
| Docker and dependency controls | Dockerfile, .dockerignore, compose.yaml, compose.test.yaml, .env.example, requirements.txt and requirements.lock. Include templates only |
| Targeted test source | tests/s2/test_ingestion.py, tests/s3/test_s3.py, tests/s3/seed_legacy.sql, tests/s3/legacy_state.sql, tests/s3/schema_compare.sql, tests/s4/test_s4.py |
| API calls | ingest_data.py fetch_live_carbon, fetch_live_generation, fetch_live_weather; retry policy in fetch_retry.py. Include parameter and time contracts alongside the code |

## Accepted source documentation

J-R2 reviewed official sources on **29 November 2026**. The full official-reference register, including fallback and unavailable pages, remains inside its immutable delivery. Relevant citations follow.

- NESO national Carbon `/intensity/{from}/fw48h` reports gCO₂/kWh over half-hours. Forecast is modeled; Actual is estimated from metered generation. Publication, modeled validity and collector retrieval are separate. Keep the explicit 48-hour route and historical approval status. [National Carbon Intensity](https://carbonintensity.org.uk/) · [API definitions](https://carbon-intensity.github.io/api-definitions/)
- NESO historical Generation `/generation/{from}/{to}` returns percentage shares by fuel. A current Generation dashboard describes a 30-minute update; this does not establish historical JSON release cadence, revision policy or SLA. The NESO Data Portal CSV is a separate product. [API definitions](https://carbon-intensity.github.io/api-definitions/) · [Generation dashboard](https://dashboard.neso.energy/genmix.html) · [Historic Data Portal product](https://www.neso.energy/data-portal/historic-generation-mix)
- Open-Meteo `/v1/forecast` requests one WGS84 point per call, 48 hourly timestamps, UTC, wind speed km/h, direction degrees and sunshine seconds. Model-dependent publication and initialization differ from validity and collection; historical model/run identity remains unknown unless supplied. [Forecast API](https://open-meteo.com/en/docs) · [Model availability](https://open-meteo.com/en/docs/model-updates)
- Credit NESO and Open-Meteo where their data are used, link CC BY 4.0, indicate modifications and preserve required notices. Open-Meteo server software reports AGPLv3-or-later with applicable exceptions. Its free hosted endpoint is for non-commercial use subject to limits and shared IP/application accounting. NESO service is free subject to use restrictions; its hosted-backend software licence and exact numeric allowance were not established. Data terms, hosted service eligibility and server software licences answer distinct questions. [NESO terms](https://github.com/carbon-intensity/terms/) · [Open-Meteo licence](https://open-meteo.com/en/licence) · [Open-Meteo terms and usage](https://open-meteo.com/en/terms) · [Pricing](https://open-meteo.com/en/pricing) · [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/)
- For 24 eligible cycles: Carbon 24, Generation up to 24, NESO up to 48, Weather up to 72, total up to 120 attempts. One eligible retry can reach 48, 48, 96, 144 and 240 respectively. S4 disables redirects and verifies the retry ceiling using mocks. Manual calls, restarts and additional schedulers can add traffic. Open-Meteo weighting is an estimate and actual debit rules and provider traffic remain unverified. A04's 19 requests are reconstructed; S01's five HTTP 200 responses are a scoped observation. **HISTORICAL API COMPLIANCE — PARTIAL / NOT FULLY VERIFIED.**
