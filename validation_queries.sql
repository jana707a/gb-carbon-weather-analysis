-- Day 3: SQL Validation
-- Project: Great Britain Carbon Intensity and Weather Data Analysis

-- Test 00: Verify PostgreSQL Connection.
-- Expected result: PostgreSQL connection is successful.

SELECT
    1 AS connection_test,
    current_database() AS database_name,
    current_timestamp AS connection_time;

-- Test 01: Verify the eight required tables exist.
-- Read-only validation.

SELECT
    table_name
FROM information_schema.tables
WHERE table_schema = 'public'
  AND table_name IN (
      'data_sources',
      'locations',
      'fuel_types',
      'carbon_intensity',
      'carbon_forecast_snapshots',
      'generation_mix',
      'weather_hourly',
      'ingestion_runs'
  )
ORDER BY table_name;
-- Test 02: Validate Carbon Intensity records.
-- Check record counts, missing values, and invalid values.

SELECT
    COUNT(*) AS total_records,
    COUNT(*) FILTER (
        WHERE forecast_value IS NULL
    ) AS missing_forecast,
    COUNT(*) FILTER (
        WHERE actual_value IS NULL
    ) AS missing_actual,
    COUNT(*) FILTER (
        WHERE period_end <= period_start
    ) AS invalid_periods,
    COUNT(*) FILTER (
        WHERE forecast_value < 0 OR actual_value < 0
    ) AS negative_values
FROM carbon_intensity;
-- Test 03: Validate Generation Mix records.
-- Check record counts, percentages, and time periods.

SELECT
    COUNT(*) AS total_records,
    COUNT(DISTINCT fuel_id) AS distinct_fuel_types,
    COUNT(*) FILTER (
        WHERE percentage IS NULL
    ) AS missing_percentages,
    COUNT(*) FILTER (
        WHERE percentage < 0 OR percentage > 100
    ) AS invalid_percentages,
    COUNT(*) FILTER (
        WHERE period_end <= period_start
    ) AS invalid_periods
FROM generation_mix;
-- Test 04: Validate Weather Hourly records.
-- Check weather records by city and invalid measurements.

SELECT
    l.city,
    COUNT(*) AS total_records,
    COUNT(*) FILTER (
        WHERE w.wind_speed_80m < 0
           OR w.wind_speed_180m < 0
    ) AS invalid_wind_speeds,
    COUNT(*) FILTER (
        WHERE w.wind_direction_80m NOT BETWEEN 0 AND 360
           OR w.wind_direction_180m NOT BETWEEN 0 AND 360
    ) AS invalid_wind_directions,
    COUNT(*) FILTER (
        WHERE w.sunshine_duration_seconds NOT BETWEEN 0 AND 3600
    ) AS invalid_sunshine_duration,
    COUNT(*) FILTER (
        WHERE w.wind_speed_80m IS NULL
           OR w.wind_direction_80m IS NULL
           OR w.wind_speed_180m IS NULL
           OR w.wind_direction_180m IS NULL
           OR w.sunshine_duration_seconds IS NULL
    ) AS records_with_missing_measurements
FROM weather_hourly AS w
JOIN locations AS l
    ON w.location_id = l.location_id
GROUP BY l.city
ORDER BY l.city;
-- Test 05: Validate Pipeline Ingestion Runs.
-- Check execution status, inserted/updated counts, and errors.

SELECT
    ir.run_id,
    ds.source_name,
    ir.started_at,
    ir.finished_at,
    ir.status,
    ir.inserted_rows,
    ir.updated_rows,
    ir.error_message
FROM ingestion_runs AS ir
JOIN data_sources AS ds
    ON ir.source_id = ds.source_id
ORDER BY ir.started_at DESC, ir.run_id DESC;
-- Test 06: Validate Carbon Forecast Snapshots.
-- Check snapshot counts, forecast values, and timestamps.

SELECT
    COUNT(*) AS total_snapshots,
    COUNT(DISTINCT intensity_id) AS distinct_intensity_records,
    COUNT(DISTINCT collected_at) AS distinct_collection_times,
    COUNT(*) FILTER (
        WHERE forecast_value IS NULL
    ) AS missing_forecasts,
    COUNT(*) FILTER (
        WHERE forecast_value < 0
    ) AS negative_forecasts,
    COUNT(*) FILTER (
        WHERE collected_at IS NULL
    ) AS missing_timestamps
FROM carbon_forecast_snapshots;
-- Test 07: Check duplicate business keys.
-- Expected result: 4 rows, each with duplicate_groups = 0.
-- Read-only validation.

SELECT
    'carbon_intensity' AS table_name,
    COUNT(*) AS duplicate_groups
FROM (
    SELECT source_id, period_start, period_end
    FROM carbon_intensity
    GROUP BY source_id, period_start, period_end
    HAVING COUNT(*) > 1
) AS duplicates

UNION ALL

SELECT
    'generation_mix' AS table_name,
    COUNT(*) AS duplicate_groups
FROM (
    SELECT source_id, fuel_id, period_start, period_end
    FROM generation_mix
    GROUP BY source_id, fuel_id, period_start, period_end
    HAVING COUNT(*) > 1
) AS duplicates

UNION ALL

SELECT
    'weather_hourly' AS table_name,
    COUNT(*) AS duplicate_groups
FROM (
    SELECT source_id, location_id, valid_at
    FROM weather_hourly
    GROUP BY source_id, location_id, valid_at
    HAVING COUNT(*) > 1
) AS duplicates

UNION ALL

SELECT
    'carbon_forecast_snapshots' AS table_name,
    COUNT(*) AS duplicate_groups
FROM (
    SELECT intensity_id, collected_at
    FROM carbon_forecast_snapshots
    GROUP BY intensity_id, collected_at
    HAVING COUNT(*) > 1
) AS duplicates;
-- Test 08: Verify the seven expected Foreign Keys.
-- Expected result: 7 rows, all with PASS.

WITH expected(table_name, column_name, referenced_table, referenced_column) AS (
    VALUES
    ('carbon_intensity', 'source_id', 'data_sources', 'source_id'),
    ('carbon_forecast_snapshots', 'intensity_id', 'carbon_intensity', 'intensity_id'),
    ('generation_mix', 'source_id', 'data_sources', 'source_id'),
    ('generation_mix', 'fuel_id', 'fuel_types', 'fuel_id'),
    ('weather_hourly', 'source_id', 'data_sources', 'source_id'),
    ('weather_hourly', 'location_id', 'locations', 'location_id'),
    ('ingestion_runs', 'source_id', 'data_sources', 'source_id')
),
actual AS (
    SELECT
        tc.table_name,
        kcu.column_name,
        ccu.table_name AS referenced_table,
        ccu.column_name AS referenced_column
    FROM information_schema.table_constraints AS tc
    JOIN information_schema.key_column_usage AS kcu
        ON tc.constraint_name = kcu.constraint_name
       AND tc.constraint_schema = kcu.constraint_schema
    JOIN information_schema.constraint_column_usage AS ccu
        ON tc.constraint_name = ccu.constraint_name
       AND tc.constraint_schema = ccu.constraint_schema
    WHERE tc.constraint_type = 'FOREIGN KEY'
      AND tc.table_schema = 'public'
)
SELECT
    e.table_name,
    e.column_name,
    e.referenced_table,
    e.referenced_column,
    CASE
        WHEN a.table_name IS NOT NULL THEN 'PASS'
        ELSE 'FAIL'
    END AS test_status
FROM expected AS e
LEFT JOIN actual AS a
    ON e.table_name = a.table_name
   AND e.column_name = a.column_name
   AND e.referenced_table = a.referenced_table
   AND e.referenced_column = a.referenced_column
ORDER BY e.table_name, e.column_name;
-- Test 09: Data Persistence Validation.
-- Record table counts before and after container recreation.
-- Read-only validation.

SELECT
    'carbon_intensity' AS table_name,
    COUNT(*) AS total_records
FROM carbon_intensity

UNION ALL

SELECT
    'generation_mix' AS table_name,
    COUNT(*) AS total_records
FROM generation_mix

UNION ALL

SELECT
    'weather_hourly' AS table_name,
    COUNT(*) AS total_records
FROM weather_hourly

UNION ALL

SELECT
    'carbon_forecast_snapshots' AS table_name,
    COUNT(*) AS total_records
FROM carbon_forecast_snapshots

UNION ALL

SELECT
    'ingestion_runs' AS table_name,
    COUNT(*) AS total_records
FROM ingestion_runs

ORDER BY table_name;
-- Test 09-B: Verify Record Identity After Container Recreation.
-- Capture selected record IDs before and after container recreation.
-- Compare both results to confirm that the same records are preserved.
-- Read-only validation.

WITH all_record_ids AS (
    SELECT
        'carbon_intensity' AS table_name,
        intensity_id AS record_id
    FROM carbon_intensity

    UNION ALL

    SELECT
        'generation_mix',
        generation_id
    FROM generation_mix

    UNION ALL

    SELECT
        'weather_hourly',
        weather_id
    FROM weather_hourly

    UNION ALL

    SELECT
        'carbon_forecast_snapshots',
        snapshot_id
    FROM carbon_forecast_snapshots

    UNION ALL

    SELECT
        'ingestion_runs',
        run_id
    FROM ingestion_runs
),
ranked_ids AS (
    SELECT
        table_name,
        record_id,
        ROW_NUMBER() OVER (
            PARTITION BY table_name
            ORDER BY record_id
        ) AS row_number
    FROM all_record_ids
)
SELECT
    table_name,
    ARRAY_AGG(record_id ORDER BY record_id) AS sample_record_ids
FROM ranked_ids
WHERE row_number <= 10
GROUP BY table_name
ORDER BY table_name;
-- Test 10: Verify weather data coverage for all three cities.
-- Expected result: 3 rows, one for each city.
-- Each city should have at least one weather record.
-- Read-only validation.

SELECT
    l.city,
    COUNT(w.weather_id) AS total_weather_records,
    CASE
        WHEN COUNT(w.weather_id) > 0 THEN 'PASS'
        ELSE 'FAIL'
    END AS test_status
FROM locations AS l
LEFT JOIN weather_hourly AS w
    ON l.location_id = w.location_id
WHERE l.city IN (
    'London',
    'Manchester',
    'Edinburgh'
)
GROUP BY l.city
ORDER BY l.city;
-- Test 11: Validate ingestion run completion.
-- Check run statuses and completion timestamps.
-- Read-only validation.

SELECT
    ds.source_name,
    ir.run_id,
    ir.status,
    ir.started_at,
    ir.finished_at,
    ir.error_message,
    CASE
        WHEN ir.status IN ('success', 'failed')
             AND ir.finished_at IS NULL
            THEN 'FAIL: Missing finish time'

        WHEN ir.status = 'running'
             AND ir.finished_at IS NOT NULL
            THEN 'FAIL: Running with finish time'

        WHEN ir.status = 'running'
            THEN 'REVIEW: Still running'

        ELSE 'PASS'
    END AS validation_result
FROM ingestion_runs AS ir
JOIN data_sources AS ds
    ON ir.source_id = ds.source_id
ORDER BY ir.started_at DESC, ir.run_id DESC;
-- Test 12: Validate Referential Integrity.
-- Check for orphan records in all seven FK relationships.
-- Expected result: 7 rows, all with orphan_records = 0.
-- Read-only validation.

SELECT
    'carbon_intensity -> data_sources' AS relationship,
    COUNT(*) AS orphan_records
FROM carbon_intensity AS c
LEFT JOIN data_sources AS d
    ON c.source_id = d.source_id
WHERE d.source_id IS NULL

UNION ALL

SELECT
    'carbon_forecast_snapshots -> carbon_intensity',
    COUNT(*)
FROM carbon_forecast_snapshots AS s
LEFT JOIN carbon_intensity AS c
    ON s.intensity_id = c.intensity_id
WHERE c.intensity_id IS NULL

UNION ALL

SELECT
    'generation_mix -> data_sources',
    COUNT(*)
FROM generation_mix AS g
LEFT JOIN data_sources AS d
    ON g.source_id = d.source_id
WHERE d.source_id IS NULL

UNION ALL

SELECT
    'generation_mix -> fuel_types',
    COUNT(*)
FROM generation_mix AS g
LEFT JOIN fuel_types AS f
    ON g.fuel_id = f.fuel_id
WHERE f.fuel_id IS NULL

UNION ALL

SELECT
    'weather_hourly -> data_sources',
    COUNT(*)
FROM weather_hourly AS w
LEFT JOIN data_sources AS d
    ON w.source_id = d.source_id
WHERE d.source_id IS NULL

UNION ALL

SELECT
    'weather_hourly -> locations',
    COUNT(*)
FROM weather_hourly AS w
LEFT JOIN locations AS l
    ON w.location_id = l.location_id
WHERE l.location_id IS NULL

UNION ALL

SELECT
    'ingestion_runs -> data_sources',
    COUNT(*)
FROM ingestion_runs AS ir
LEFT JOIN data_sources AS d
    ON ir.source_id = d.source_id
WHERE d.source_id IS NULL;
