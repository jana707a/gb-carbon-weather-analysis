-- S3 version 001. Apply after the approved base schema.
BEGIN;
CREATE SCHEMA ingestion_meta;

CREATE TABLE ingestion_meta.mapping_versions (
    dataset TEXT NOT NULL,
    version TEXT NOT NULL,
    fields JSONB NOT NULL CHECK (jsonb_typeof(fields) = 'object'),
    PRIMARY KEY (dataset, version)
);
INSERT INTO ingestion_meta.mapping_versions (dataset, version, fields) VALUES
('carbon', 's3-v1', '{
  "data[].from/to": {"target":"carbon_intensity.period_start/period_end","unit":"UTC","transform":"normalize exact half-hours"},
  "data[].intensity.forecast": {"target":["carbon_intensity.forecast_value","carbon_forecast_snapshots.forecast_value"],"unit":"gCO2/kWh","metric":"hourly forecast with both half-hours"},
  "data[].intensity.actual": {"target":"carbon_intensity.actual_value","unit":"gCO2/kWh","transform":"preserve known actual on null update","metric":"hourly actual with both values"},
  "data[].intensity.index": {"target":"carbon_intensity.intensity_index","transform":"preserve known index on null update"},
  "collector.collection_time": {"target":"carbon_forecast_snapshots.collected_at","unit":"UTC","metric":"as-of forecast selection"}
}'::jsonb),
('generation', 's3-v1', '{
  "data[].from/to": {"target":"generation_mix.period_start/period_end","unit":"UTC","transform":"select closed half-hours within accepted window"},
  "data[].generationmix[].fuel": {"target":"generation_mix.fuel_id","transform":"resolve approved fuel code"},
  "data[].generationmix[].perc": {"target":"generation_mix.percentage","unit":"percent","transform":"retain exact validated shares","metric":"duration-weighted hourly national share"}
}'::jsonb),
('weather', 's3-v1', '{
  "request.latitude/longitude": {"target":"ingestion_meta.task_runs.provenance","unit":"degrees","transform":"retain requested site separately from returned grid"},
  "response.latitude/longitude/model": {"target":"ingestion_meta.task_runs.provenance","transform":"retain provider metadata only when supplied"},
  "hourly.time": {"target":"weather_hourly.valid_at","unit":"UTC","transform":"forecast valid time"},
  "hourly.wind_speed_80m": {"target":"weather_hourly.wind_speed_80m","unit":"km/h","metric":"forecast wind at H"},
  "hourly.wind_speed_180m": {"target":"weather_hourly.wind_speed_180m","unit":"km/h","metric":"forecast wind at H"},
  "hourly.wind_direction_80m": {"target":"weather_hourly.wind_direction_80m","unit":"degrees","metric":"forecast direction at H"},
  "hourly.wind_direction_180m": {"target":"weather_hourly.wind_direction_180m","unit":"degrees","metric":"forecast direction at H"},
  "hourly.sunshine_duration": {"target":"weather_hourly.sunshine_duration_seconds","unit":"seconds","metric":"forecast sunshine at H+1 for the preceding hour"}
}'::jsonb);

CREATE TABLE ingestion_meta.pipeline_cycles (
    cycle_id UUID PRIMARY KEY,
    job_key TEXT NOT NULL
);

CREATE TABLE ingestion_meta.task_runs (
    run_id BIGINT PRIMARY KEY REFERENCES public.ingestion_runs(run_id),
    cycle_id UUID NOT NULL REFERENCES ingestion_meta.pipeline_cycles(cycle_id),
    task_key TEXT NOT NULL,
    dataset TEXT NOT NULL,
    mapping_version TEXT NOT NULL,
    validation_version TEXT NOT NULL,
    endpoint TEXT NOT NULL,
    requested_start TIMESTAMPTZ,
    requested_end TIMESTAMPTZ,
    observed_at TIMESTAMPTZ,
    returned_coverage JSONB,
    provenance JSONB,
    accepted_count INTEGER CHECK (accepted_count >= 0),
    unchanged_rows INTEGER CHECK (unchanged_rows >= 0),
    quarantine_failed BOOLEAN NOT NULL DEFAULT FALSE,
    FOREIGN KEY (dataset, mapping_version) REFERENCES ingestion_meta.mapping_versions(dataset, version),
    UNIQUE (cycle_id, task_key),
    CHECK (requested_end IS NULL OR requested_start IS NULL OR requested_end > requested_start)
);
CREATE INDEX task_runs_dataset_observed_idx ON ingestion_meta.task_runs(dataset, observed_at DESC);

CREATE TABLE ingestion_meta.quarantine (
    rejection_id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    run_id BIGINT NOT NULL REFERENCES ingestion_meta.task_runs(run_id),
    rejected_at TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp(),
    scope TEXT NOT NULL CHECK (scope IN ('batch', 'slot')),
    reason TEXT NOT NULL,
    payload JSONB NOT NULL,
    truncated BOOLEAN NOT NULL,
    CHECK (octet_length(payload::text) <= 8192)
);
CREATE INDEX quarantine_run_idx ON ingestion_meta.quarantine(run_id);

CREATE VIEW ingestion_meta.run_lineage AS
SELECT t.*, c.job_key, r.source_id, s.source_name, r.status, r.started_at, r.finished_at,
       r.finished_at - r.started_at AS duration, r.inserted_rows, r.updated_rows,
       (SELECT count(*) FROM ingestion_meta.quarantine q WHERE q.run_id = t.run_id) AS rejection_entries
FROM ingestion_meta.task_runs t
JOIN ingestion_meta.pipeline_cycles c USING (cycle_id)
JOIN public.ingestion_runs r USING (run_id)
JOIN public.data_sources s USING (source_id);

CREATE VIEW ingestion_meta.dataset_freshness AS
SELECT t.dataset, max(t.observed_at) AS last_successful_observation
FROM ingestion_meta.task_runs t
JOIN public.ingestion_runs r USING (run_id)
WHERE r.status = 'success' AND t.observed_at IS NOT NULL
GROUP BY t.dataset;

COMMIT;
