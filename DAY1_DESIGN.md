# Day 1 — GB Carbon Intensity & Weather (design baseline)

## Source of requirements
- Mandatory steps: 7 lifecycle / report / demonstration tasks from instructor's project requirements.
- Team: 4 students; every student must contribute to design, code, tests, documentation, and be ready to explain all modules.
- Instructor email: 48-hour carbon forecast horizon is acceptable; all stages and serving still mandatory.
- Proposal: GB carbon intensity + generation mix + Open-Meteo 80m and 180m wind and sunshine duration.

## Approved for planning, not yet verified in live runtime
- Python and Docker Compose for a containerized collector.
- PostgreSQL as RDBMS; Metabase open-source edition as serving/dashboard.
- National GB carbon intensity 48-hour forecast; national current/historical generation mix.
- Weather point forecasts for London, Manchester, and Edinburgh (sample sites, **not** nationally representative).
- All stored timestamps in UTC; compare carbon half-hour readings using hourly aggregates to weather hourly readings.
- Preserve 30-minute carbon data and timestamp of forecast retrieval separately.
- Open-Meteo hourly sunshine_duration is supported by documentation; request with hourly=..., not necessarily daily=...

## API requests to test
1. GET https://api.carbonintensity.org.uk/intensity/{UTC_NOW}/fw48h
2. GET https://api.carbonintensity.org.uk/generation
3. GET https://api.open-meteo.com/v1/forecast?latitude=51.5074&longitude=-0.1278&hourly=wind_speed_80m,wind_direction_80m,wind_speed_180m,wind_direction_180m,sunshine_duration&forecast_hours=48&timezone=GMT

Run `python -m pip install -r requirements.txt` then `python verify_apis.py`; samples are saved to `api_samples/` upon success. One failed API test means the day-1 validation is not complete. API queries are designed for students to test; no live requests were successfully executed in the artifact-building environment.

## Relational entities (see schema_draft.sql)
- data_sources: reference source catalog
- locations: reference weather sample points
- fuel_types: reference fuel categories
- carbon_intensity: latest forecast and estimated actual, at original 30-minute granularity
- carbon_forecast_snapshots: retains forecast revision information across retrieval runs
- generation_mix: share of fuel type by interval, as returned from API
- weather_hourly: hourly point-specific wind/sunshine forecast values
- ingestion_runs: audit log and reproducibility checks

## Important data limitations and engineering choices
1. 48-hour forecast only for national carbon intensity; **do not claim** 48-hour future forecasts for generation mix from the national generation endpoints.
2. The 3 weather sites are geographic samples; do not describe them as a measured GB-wide national average.
3. Forecast and actual are different fields; actual can be null until published.
4. Hourly wind/sunshine values and 30-minute carbon intervals require explicitly documented time alignment; represent the preceding-hour sunshine duration correctly.
5. Validate missing values and quality using documented API units. Do not treat NULL as zero.
6. Ensure API terms, rate limits, and attribution requirements are read and cited in report.
7. Schema is a design draft; SQL has not yet been executed against PostgreSQL.

## Joint day-1 acceptance
- [ ] All four members understand the goal and source limitations
- [ ] Five API requests (including 3 weather locations) tested and JSON samples saved
- [ ] Weather locations agreed and documented
- [ ] Database schema agreed, including PKs and FKs
- [ ] Data definitions and UTC time alignment agreed
- [ ] Dashboard requirements: at least two interactive filters and live refresh
- [ ] Team members review and sign off on scope/design

## Proposed division with shared work
1. Member A leads API collection and Docker. Pair-tests database queries.
2. Member B leads database and ERD. Pair-tests ingestion.
3. Member C leads transformations, upserts, validations. Pair-tests dashboard queries.
4. Member D leads Metabase and visualization. Pair-tests data quality validation.
Everyone writes code/SQL, documents work, tests integration, and rehearses explaining every module.
