SELECT 'data_sources', jsonb_agg(to_jsonb(t) ORDER BY source_id) FROM data_sources t
UNION ALL SELECT 'locations', jsonb_agg(to_jsonb(t) ORDER BY location_id) FROM locations t
UNION ALL SELECT 'fuel_types', jsonb_agg(to_jsonb(t) ORDER BY fuel_id) FROM fuel_types t
UNION ALL SELECT 'carbon_intensity', jsonb_agg(to_jsonb(t) ORDER BY intensity_id) FROM carbon_intensity t
UNION ALL SELECT 'carbon_forecast_snapshots', jsonb_agg(to_jsonb(t) ORDER BY snapshot_id) FROM carbon_forecast_snapshots t
UNION ALL SELECT 'generation_mix', jsonb_agg(to_jsonb(t) ORDER BY generation_id) FROM generation_mix t
UNION ALL SELECT 'weather_hourly', jsonb_agg(to_jsonb(t) ORDER BY weather_id) FROM weather_hourly t
UNION ALL SELECT 'ingestion_runs', jsonb_agg(to_jsonb(t) ORDER BY run_id) FROM ingestion_runs t;
