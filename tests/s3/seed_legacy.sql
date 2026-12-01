BEGIN;
INSERT INTO carbon_intensity (source_id, period_start, period_end, forecast_value, actual_value)
SELECT source_id, '2026-11-20 10:00Z', '2026-11-20 10:30Z', 54, 47 FROM data_sources WHERE source_name='carbon_intensity';
INSERT INTO carbon_forecast_snapshots (intensity_id, collected_at, forecast_value)
SELECT intensity_id, '2026-11-20 09:00Z', 54 FROM carbon_intensity;
INSERT INTO generation_mix (source_id,fuel_id,period_start,period_end,percentage)
SELECT source_id,fuel_id,'2026-11-20 10:00Z','2026-11-20 10:30Z',26.50
FROM data_sources CROSS JOIN fuel_types WHERE source_name='carbon_intensity' AND fuel_code='wind';
INSERT INTO weather_hourly (source_id,location_id,valid_at,wind_speed_80m,sunshine_duration_seconds)
SELECT source_id,location_id,'2026-11-20 10:00Z',6,0 FROM data_sources CROSS JOIN locations
WHERE source_name='open_meteo' AND city='London';
INSERT INTO ingestion_runs (source_id,started_at,finished_at,status,inserted_rows,updated_rows)
SELECT source_id,'2026-11-20 09:00Z','2026-11-20 09:01Z','success',1,0
FROM data_sources WHERE source_name='carbon_intensity';
COMMIT;
