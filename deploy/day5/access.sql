-- Run once as the bootstrap database owner, after migrations 001–006.
-- Credentials are assigned independently over standard input.
\set ON_ERROR_STOP on
\connect gbcw_day5_project

BEGIN;
CREATE ROLE gbcw_day5_collector LOGIN INHERIT NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION NOBYPASSRLS;
CREATE ROLE gbcw_day5_bi LOGIN NOINHERIT NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION NOBYPASSRLS;
CREATE ROLE gbcw_day5_mb_app LOGIN NOINHERIT NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION NOBYPASSRLS;

REVOKE ALL ON DATABASE postgres, template0, template1, gbcw_day5_project, gbcw_day5_metabase FROM PUBLIC;
GRANT CONNECT ON DATABASE gbcw_day5_project TO gbcw_day5_collector, gbcw_day5_bi;
GRANT CONNECT ON DATABASE gbcw_day5_metabase TO gbcw_day5_mb_app;
GRANT gb_collector TO gbcw_day5_collector WITH INHERIT TRUE, SET FALSE;

GRANT USAGE ON SCHEMA public, ingestion_meta TO gbcw_day5_bi;
GRANT SELECT ON public.data_sources, public.locations, public.fuel_types,
    public.carbon_intensity, public.carbon_forecast_snapshots, public.generation_mix,
    public.weather_hourly, ingestion_meta.dataset_freshness,
    ingestion_meta.carbon_field_freshness TO gbcw_day5_bi;
ALTER ROLE gbcw_day5_bi IN DATABASE gbcw_day5_project SET default_transaction_read_only = on;
COMMIT;

\connect gbcw_day5_metabase
BEGIN;
REVOKE ALL ON SCHEMA public FROM PUBLIC;
GRANT USAGE, CREATE ON SCHEMA public TO gbcw_day5_mb_app;
COMMIT;
