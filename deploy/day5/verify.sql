BEGIN READ ONLY;

DO $verify$
DECLARE
    login_name name;
    expected_database name;
BEGIN
    FOR login_name, expected_database IN
        SELECT * FROM (VALUES
            ('gbcw_day5_collector'::name, 'gbcw_day5_project'::name),
            ('gbcw_day5_bi', 'gbcw_day5_project'),
            ('gbcw_day5_mb_app', 'gbcw_day5_metabase')
        ) AS allowed(login_name, expected_database)
    LOOP
        IF EXISTS (
            SELECT FROM pg_database d
            WHERE has_database_privilege(login_name, d.oid, 'CONNECT') <> (d.datname = expected_database)
               OR has_database_privilege(login_name, d.oid, 'CREATE,TEMP')
        ) OR EXISTS (
            SELECT FROM pg_roles r
            WHERE (r.rolsuper OR r.rolcreaterole OR r.rolcreatedb OR r.rolreplication OR r.rolbypassrls
                   OR r.rolname IN ('gb_carbon_writer', 'gb_dataset_lineage_writer', 'pg_read_all_data', 'pg_write_all_data'))
              AND (pg_has_role(login_name, r.oid, 'USAGE') OR pg_has_role(login_name, r.oid, 'SET'))
        ) THEN
            RAISE EXCEPTION 'Database or role isolation failed for %', login_name;
        END IF;
    END LOOP;

    IF EXISTS (
        SELECT FROM pg_namespace n
        WHERE n.nspname IN ('public', 'ingestion_meta', 'carbon_private', 'dataset_lineage_private')
          AND (has_schema_privilege('gbcw_day5_bi', n.oid, 'CREATE')
               OR (n.nspname IN ('carbon_private', 'dataset_lineage_private')
                   AND has_schema_privilege('gbcw_day5_bi', n.oid, 'USAGE')))
    ) OR EXISTS (
        SELECT FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace
        WHERE n.nspname IN ('public', 'ingestion_meta', 'carbon_private', 'dataset_lineage_private')
          AND c.relkind IN ('r', 'p', 'v', 'm', 'f')
          AND (has_any_column_privilege('gbcw_day5_bi', c.oid, 'INSERT,UPDATE,REFERENCES')
               OR has_table_privilege('gbcw_day5_bi', c.oid, 'DELETE,TRUNCATE,TRIGGER,MAINTAIN')
               OR (has_any_column_privilege('gbcw_day5_bi', c.oid, 'SELECT') <>
                   ((n.nspname, c.relname) IN (
                       ('public', 'data_sources'), ('public', 'locations'), ('public', 'fuel_types'),
                       ('public', 'carbon_intensity'), ('public', 'carbon_forecast_snapshots'),
                       ('public', 'generation_mix'), ('public', 'weather_hourly'),
                       ('ingestion_meta', 'dataset_freshness'), ('ingestion_meta', 'carbon_field_freshness')
                   ))))
    ) OR EXISTS (
        SELECT FROM pg_proc p JOIN pg_namespace n ON n.oid = p.pronamespace
        WHERE n.nspname IN ('public', 'ingestion_meta', 'carbon_private', 'dataset_lineage_private')
          AND has_function_privilege('gbcw_day5_bi', p.oid, 'EXECUTE')
    ) OR EXISTS (
        SELECT FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace
        WHERE CASE
            WHEN c.relkind = 'S'
             AND n.nspname IN ('public', 'ingestion_meta', 'carbon_private', 'dataset_lineage_private')
            THEN has_sequence_privilege('gbcw_day5_bi', c.oid, 'USAGE,SELECT,UPDATE')
            ELSE false
        END
    ) THEN
        RAISE EXCEPTION 'Analytics allowlist or effective denial failed';
    END IF;

    IF NOT pg_has_role('gbcw_day5_collector', 'gb_collector', 'USAGE')
       OR pg_has_role('gbcw_day5_collector', 'gb_collector', 'SET')
       OR NOT has_function_privilege('gbcw_day5_collector', 'ingestion_meta.carbon_begin_cycle(uuid,uuid)', 'EXECUTE')
       OR EXISTS (
           SELECT FROM pg_class c
           WHERE c.oid IN ('public.carbon_intensity'::regclass, 'public.carbon_forecast_snapshots'::regclass,
               'public.generation_mix'::regclass, 'public.weather_hourly'::regclass)
             AND (has_any_column_privilege('gbcw_day5_collector', c.oid, 'INSERT,UPDATE')
                  OR has_table_privilege('gbcw_day5_collector', c.oid, 'DELETE,TRUNCATE'))
       ) THEN
        RAISE EXCEPTION 'Collector privilege boundary failed';
    END IF;

    IF EXISTS (
        SELECT FROM (VALUES
            ('carbon_intensity', 'intensity_id'), ('carbon_intensity', 'source_id'),
            ('carbon_intensity', 'period_start'), ('carbon_intensity', 'period_end'),
            ('carbon_intensity', 'actual_value'), ('carbon_intensity', 'forecast_value'),
            ('carbon_forecast_snapshots', 'intensity_id'), ('carbon_forecast_snapshots', 'snapshot_id'),
            ('carbon_forecast_snapshots', 'collected_at'), ('carbon_forecast_snapshots', 'forecast_value'),
            ('generation_mix', 'generation_id'), ('generation_mix', 'source_id'),
            ('generation_mix', 'period_start'), ('generation_mix', 'period_end'),
            ('generation_mix', 'percentage'), ('generation_mix', 'fuel_id'),
            ('weather_hourly', 'weather_id'), ('weather_hourly', 'source_id'),
            ('weather_hourly', 'valid_at'), ('weather_hourly', 'location_id'),
            ('weather_hourly', 'wind_speed_80m'), ('weather_hourly', 'wind_direction_80m'),
            ('weather_hourly', 'wind_speed_180m'), ('weather_hourly', 'wind_direction_180m'),
            ('weather_hourly', 'sunshine_duration_seconds')
        ) AS required(table_name, column_name)
        WHERE NOT EXISTS (
            SELECT FROM information_schema.columns c
            WHERE c.table_schema = 'public' AND c.table_name = required.table_name AND c.column_name = required.column_name
        )
    ) OR to_regclass('ingestion_meta.task_outcomes') IS NULL
      OR to_regclass('carbon_private.lineage_receipts') IS NULL
      OR to_regclass('dataset_lineage_private.receipts') IS NULL
      OR to_regclass('ingestion_meta.serving_input_origins') IS NULL THEN
        RAISE EXCEPTION 'Required serving or operator lineage interfaces are missing';
    END IF;
END
$verify$;

COMMIT;
