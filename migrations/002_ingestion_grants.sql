-- S3 version 002. Cluster roles are NOLOGIN; operators assign dedicated logins.
BEGIN;
DO $$
BEGIN
    IF NOT EXISTS (SELECT FROM pg_roles WHERE rolname = 'gb_collector') THEN
        CREATE ROLE gb_collector NOLOGIN;
    END IF;
    IF NOT EXISTS (SELECT FROM pg_roles WHERE rolname = 'gb_analytics_reader') THEN
        CREATE ROLE gb_analytics_reader NOLOGIN;
    END IF;
    EXECUTE format('REVOKE TEMPORARY, CREATE ON DATABASE %I FROM PUBLIC', current_database());
END
$$;

REVOKE CREATE ON SCHEMA public FROM PUBLIC;
REVOKE ALL ON SCHEMA ingestion_meta FROM PUBLIC;
REVOKE ALL ON ALL TABLES IN SCHEMA ingestion_meta FROM PUBLIC;
GRANT USAGE ON SCHEMA public, ingestion_meta TO gb_collector, gb_analytics_reader;
GRANT SELECT ON public.data_sources, public.locations, public.fuel_types,
    public.carbon_intensity, public.carbon_forecast_snapshots, public.generation_mix,
    public.weather_hourly TO gb_collector, gb_analytics_reader;
GRANT SELECT ON ingestion_meta.dataset_freshness TO gb_analytics_reader;
GRANT INSERT, UPDATE ON public.carbon_intensity, public.generation_mix, public.weather_hourly TO gb_collector;
GRANT INSERT ON public.carbon_forecast_snapshots TO gb_collector;
GRANT SELECT, INSERT, UPDATE ON public.ingestion_runs TO gb_collector;
GRANT SELECT, INSERT ON ingestion_meta.pipeline_cycles TO gb_collector;
GRANT SELECT, INSERT, UPDATE ON ingestion_meta.task_runs TO gb_collector;
GRANT INSERT ON ingestion_meta.quarantine TO gb_collector;
GRANT USAGE ON SEQUENCE public.carbon_intensity_intensity_id_seq,
    public.carbon_forecast_snapshots_snapshot_id_seq, public.generation_mix_generation_id_seq,
    public.weather_hourly_weather_id_seq, public.ingestion_runs_run_id_seq,
    ingestion_meta.quarantine_rejection_id_seq TO gb_collector;
COMMIT;
