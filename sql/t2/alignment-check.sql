-- ============================================================
-- D4-T2: TIME ALIGNMENT VALIDATION - STATIC REVIEW REVISION
-- Owner: Rital | Workstream: Data Validation & Time Alignment
-- Reference branch: integration/day3
-- Reference commit: 741de25f07dcf0c1b393682a6a19eee934b13805
--
-- STATUS: PREPARATION DRAFT - NOT EXECUTED
-- Planned database name in earlier draft: gb_energy_test
-- Actual database/environment: UNVERIFIED; confirm with Reema.
--
-- SAFETY:
-- 1. Do not execute until Integration lead explicitly authorizes T2 SQL.
-- 2. Do not modify schema, tables, stored data, Docker, or collector.
-- 3. Do not invent or fill the UTC window before sample approval.
-- 4. All sections read ONE transaction-local parameter source:
--    app.t2_execution_approved, app.t2_window_start, app.t2_window_end.
--    These settings are intentionally NOT set in this draft. Until explicit
--    approval and valid settings exist, the effective window is NULL and
--    data-window queries return no rows. Do not set them before authorization.
-- 5. Keep actual database results separate from synthetic expected cases; Section 13
--    uses isolated fixtures and does not read project tables or live database rows;
--    synthetic outputs are not observed database results.
-- 6. This script contains SELECT statements only, plus a read-only
--    transaction guard for future authorized execution.
--
-- T1 RULES:
-- UTC; half-open intervals [H,H+1h); exact Carbon half-hours;
-- Forecast and Actual independently; Generation time-weighted average
-- only with complete 60-minute coverage and no overlap;
-- Wind at H. Sunshine at H+1 is CONDITIONALLY APPROVED for [H,H+1);
-- historical default-model identity remains UNVERIFIED.
-- preserve NULL and legitimate zero; no normalization/tolerance invention;
-- aggregate national series independently before city joins.
-- ============================================================


-- ============================================================
-- SECTION 0: FUTURE READ-ONLY / CONSISTENT-SNAPSHOT GUARD
-- Do not execute during preparation.
-- For future authorized execution, use one connection and run
-- the complete inspection in this transaction.
-- ============================================================

BEGIN TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY;

-- After explicit execution authorization ONLY, a future operator may set:
-- SET LOCAL app.t2_execution_approved = 'true';
-- SET LOCAL app.t2_window_start = 'YYYY-MM-DD HH:00:00+00';
-- SET LOCAL app.t2_window_end   = 'YYYY-MM-DD HH:00:00+00';
-- Do not uncomment/use these examples during preparation.


-- ============================================================
-- SECTION 1: SOURCE AND REFERENCE CATALOGS
-- Resolve IDs by unique source_name; never assume numeric IDs.
-- ============================================================

SELECT source_id, source_name, api_url
FROM data_sources
ORDER BY source_name;

SELECT location_id, city, latitude, longitude
FROM locations
ORDER BY city;

SELECT fuel_id, fuel_code
FROM fuel_types
ORDER BY fuel_code;


-- ============================================================
-- SECTION 2: UTC WINDOW PARAMETERS AND VALIDATION
-- Read the single approved transaction-local window configured in Section 0.
-- Missing approval, missing values, reversed bounds or non-hour UTC bounds
-- produce a NULL effective window; no data-window query can proceed.
-- Window must be whole-hour aligned and end-exclusive.
-- ============================================================

WITH raw_window_settings AS (
    SELECT
        current_setting('app.t2_execution_approved', true) AS approved_flag,
        current_setting('app.t2_window_start', true) AS raw_window_start,
        current_setting('app.t2_window_end', true) AS raw_window_end
), parsed_window AS (
    SELECT
        approved_flag,
        CASE
            WHEN approved_flag = 'true'
             AND raw_window_start ~ '^[0-9]{4}-[0-9]{2}-[0-9]{2}[ T][0-9]{2}:[0-9]{2}(:[0-9]{2}(\.[0-9]+)?)?([+]00(:00)?|Z)$'
             AND pg_input_is_valid(raw_window_start, 'timestamp with time zone')
            THEN raw_window_start::timestamptz
            ELSE NULL::timestamptz
        END AS parsed_start,
        CASE
            WHEN approved_flag = 'true'
             AND raw_window_end ~ '^[0-9]{4}-[0-9]{2}-[0-9]{2}[ T][0-9]{2}:[0-9]{2}(:[0-9]{2}(\.[0-9]+)?)?([+]00(:00)?|Z)$'
             AND pg_input_is_valid(raw_window_end, 'timestamp with time zone')
            THEN raw_window_end::timestamptz
            ELSE NULL::timestamptz
        END AS parsed_end
    FROM raw_window_settings
), params AS (
    SELECT
        CASE
            WHEN parsed_start IS NOT NULL
             AND parsed_end IS NOT NULL
             AND parsed_end > parsed_start
             AND parsed_start = date_trunc('hour', parsed_start AT TIME ZONE 'UTC') AT TIME ZONE 'UTC'
             AND parsed_end = date_trunc('hour', parsed_end AT TIME ZONE 'UTC') AT TIME ZONE 'UTC'
            THEN parsed_start
            ELSE NULL::timestamptz
        END AS window_start,
        CASE
            WHEN parsed_start IS NOT NULL
             AND parsed_end IS NOT NULL
             AND parsed_end > parsed_start
             AND parsed_start = date_trunc('hour', parsed_start AT TIME ZONE 'UTC') AT TIME ZONE 'UTC'
             AND parsed_end = date_trunc('hour', parsed_end AT TIME ZONE 'UTC') AT TIME ZONE 'UTC'
            THEN parsed_end
            ELSE NULL::timestamptz
        END AS window_end
    FROM parsed_window
)
SELECT
    window_start AT TIME ZONE 'UTC' AS window_start_utc,
    window_end AT TIME ZONE 'UTC' AS window_end_utc,
    CASE
        WHEN window_start IS NULL OR window_end IS NULL
            THEN 'WINDOW NOT APPROVED'
        WHEN window_end <= window_start
            THEN 'INVALID WINDOW: END MUST BE AFTER START'
        WHEN window_start <> date_trunc('hour', window_start AT TIME ZONE 'UTC')
                                  AT TIME ZONE 'UTC'
          OR window_end <> date_trunc('hour', window_end AT TIME ZONE 'UTC')
                                AT TIME ZONE 'UTC'
            THEN 'INVALID WINDOW: WHOLE UTC HOURS REQUIRED'
        ELSE 'WINDOW STRUCTURALLY VALID - APPROVAL STILL REQUIRED'
    END AS window_status
FROM params;


-- ============================================================
-- SECTION 3: ORIGINAL CARBON INTERVALS
-- Show original records before hourly aggregation.
-- Keep all source periods; no rounding or timestamp shifting.
-- ============================================================

WITH raw_window_settings AS (
    SELECT
        current_setting('app.t2_execution_approved', true) AS approved_flag,
        current_setting('app.t2_window_start', true) AS raw_window_start,
        current_setting('app.t2_window_end', true) AS raw_window_end
), parsed_window AS (
    SELECT
        approved_flag,
        CASE
            WHEN approved_flag = 'true'
             AND raw_window_start ~ '^[0-9]{4}-[0-9]{2}-[0-9]{2}[ T][0-9]{2}:[0-9]{2}(:[0-9]{2}(\.[0-9]+)?)?([+]00(:00)?|Z)$'
             AND pg_input_is_valid(raw_window_start, 'timestamp with time zone')
            THEN raw_window_start::timestamptz
            ELSE NULL::timestamptz
        END AS parsed_start,
        CASE
            WHEN approved_flag = 'true'
             AND raw_window_end ~ '^[0-9]{4}-[0-9]{2}-[0-9]{2}[ T][0-9]{2}:[0-9]{2}(:[0-9]{2}(\.[0-9]+)?)?([+]00(:00)?|Z)$'
             AND pg_input_is_valid(raw_window_end, 'timestamp with time zone')
            THEN raw_window_end::timestamptz
            ELSE NULL::timestamptz
        END AS parsed_end
    FROM raw_window_settings
), params AS (
    SELECT
        CASE
            WHEN parsed_start IS NOT NULL
             AND parsed_end IS NOT NULL
             AND parsed_end > parsed_start
             AND parsed_start = date_trunc('hour', parsed_start AT TIME ZONE 'UTC') AT TIME ZONE 'UTC'
             AND parsed_end = date_trunc('hour', parsed_end AT TIME ZONE 'UTC') AT TIME ZONE 'UTC'
            THEN parsed_start
            ELSE NULL::timestamptz
        END AS window_start,
        CASE
            WHEN parsed_start IS NOT NULL
             AND parsed_end IS NOT NULL
             AND parsed_end > parsed_start
             AND parsed_start = date_trunc('hour', parsed_start AT TIME ZONE 'UTC') AT TIME ZONE 'UTC'
             AND parsed_end = date_trunc('hour', parsed_end AT TIME ZONE 'UTC') AT TIME ZONE 'UTC'
            THEN parsed_end
            ELSE NULL::timestamptz
        END AS window_end
    FROM parsed_window
 )
SELECT
    ci.intensity_id,
    ds.source_name,
    ci.period_start AT TIME ZONE 'UTC' AS period_start_utc,
    ci.period_end AT TIME ZONE 'UTC' AS period_end_utc,
    EXTRACT(EPOCH FROM (ci.period_end - ci.period_start)) / 60
        AS duration_minutes,
    ci.forecast_value,
    ci.actual_value,
    ci.intensity_index,
    ci.last_collected_at AT TIME ZONE 'UTC' AS last_collected_at_utc
FROM carbon_intensity ci
JOIN data_sources ds ON ds.source_id = ci.source_id
CROSS JOIN params p
WHERE ds.source_name = 'carbon_intensity'
  AND p.window_start IS NOT NULL
  AND p.window_end IS NOT NULL
  AND ci.period_start < p.window_end
  AND ci.period_end > p.window_start
ORDER BY ci.period_start, ci.intensity_id;


-- ============================================================
-- SECTION 4: CARBON HALF-HOUR COMPLETENESS, OVERLAPS,
-- MISSING HOURS, FORECAST VS ACTUAL
--
-- A valid Carbon hour requires exactly:
-- [H,H+30 minutes) and [H+30 minutes,H+1 hour).
-- Forecast and Actual are calculated independently.
-- A NULL value does not invalidate interval coverage, but it
-- prevents the corresponding hourly metric from being calculated.
-- ============================================================

WITH raw_window_settings AS (
    SELECT
        current_setting('app.t2_execution_approved', true) AS approved_flag,
        current_setting('app.t2_window_start', true) AS raw_window_start,
        current_setting('app.t2_window_end', true) AS raw_window_end
), parsed_window AS (
    SELECT
        approved_flag,
        CASE
            WHEN approved_flag = 'true'
             AND raw_window_start ~ '^[0-9]{4}-[0-9]{2}-[0-9]{2}[ T][0-9]{2}:[0-9]{2}(:[0-9]{2}(\.[0-9]+)?)?([+]00(:00)?|Z)$'
             AND pg_input_is_valid(raw_window_start, 'timestamp with time zone')
            THEN raw_window_start::timestamptz
            ELSE NULL::timestamptz
        END AS parsed_start,
        CASE
            WHEN approved_flag = 'true'
             AND raw_window_end ~ '^[0-9]{4}-[0-9]{2}-[0-9]{2}[ T][0-9]{2}:[0-9]{2}(:[0-9]{2}(\.[0-9]+)?)?([+]00(:00)?|Z)$'
             AND pg_input_is_valid(raw_window_end, 'timestamp with time zone')
            THEN raw_window_end::timestamptz
            ELSE NULL::timestamptz
        END AS parsed_end
    FROM raw_window_settings
), params AS (
    SELECT
        CASE
            WHEN parsed_start IS NOT NULL
             AND parsed_end IS NOT NULL
             AND parsed_end > parsed_start
             AND parsed_start = date_trunc('hour', parsed_start AT TIME ZONE 'UTC') AT TIME ZONE 'UTC'
             AND parsed_end = date_trunc('hour', parsed_end AT TIME ZONE 'UTC') AT TIME ZONE 'UTC'
            THEN parsed_start
            ELSE NULL::timestamptz
        END AS window_start,
        CASE
            WHEN parsed_start IS NOT NULL
             AND parsed_end IS NOT NULL
             AND parsed_end > parsed_start
             AND parsed_start = date_trunc('hour', parsed_start AT TIME ZONE 'UTC') AT TIME ZONE 'UTC'
             AND parsed_end = date_trunc('hour', parsed_end AT TIME ZONE 'UTC') AT TIME ZONE 'UTC'
            THEN parsed_end
            ELSE NULL::timestamptz
        END AS window_end
    FROM parsed_window
),
hours AS (
    SELECT gs.hour_start
    FROM params p
    CROSS JOIN LATERAL generate_series(
        p.window_start,
        p.window_end - INTERVAL '1 hour',
        INTERVAL '1 hour'
    ) AS gs(hour_start)
    WHERE p.window_start IS NOT NULL
      AND p.window_end IS NOT NULL
      AND p.window_end > p.window_start
      AND p.window_start = date_trunc('hour', p.window_start AT TIME ZONE 'UTC')
                                      AT TIME ZONE 'UTC'
      AND p.window_end = date_trunc('hour', p.window_end AT TIME ZONE 'UTC')
                                    AT TIME ZONE 'UTC'
),
carbon_rows AS (
    SELECT
        ci.intensity_id,
        ci.period_start,
        ci.period_end,
        ci.forecast_value,
        ci.actual_value
    FROM carbon_intensity ci
    JOIN data_sources ds ON ds.source_id = ci.source_id
    CROSS JOIN params p
    WHERE ds.source_name = 'carbon_intensity'
      AND p.window_start IS NOT NULL
      AND p.window_end IS NOT NULL
      AND ci.period_start < p.window_end
      AND ci.period_end > p.window_start
),
hour_checks AS (
    SELECT
        h.hour_start,
        COUNT(cr.intensity_id) AS overlapping_row_count,
        COUNT(*) FILTER (
            WHERE cr.period_start = h.hour_start
              AND cr.period_end = h.hour_start + INTERVAL '30 minutes'
        ) AS first_half_count,
        COUNT(*) FILTER (
            WHERE cr.period_start = h.hour_start + INTERVAL '30 minutes'
              AND cr.period_end = h.hour_start + INTERVAL '1 hour'
        ) AS second_half_count,
        COUNT(cr.forecast_value) FILTER (
            WHERE cr.period_start = h.hour_start
              AND cr.period_end = h.hour_start + INTERVAL '30 minutes'
        ) AS first_half_forecast_non_null,
        COUNT(cr.forecast_value) FILTER (
            WHERE cr.period_start = h.hour_start + INTERVAL '30 minutes'
              AND cr.period_end = h.hour_start + INTERVAL '1 hour'
        ) AS second_half_forecast_non_null,
        COUNT(cr.actual_value) FILTER (
            WHERE cr.period_start = h.hour_start
              AND cr.period_end = h.hour_start + INTERVAL '30 minutes'
        ) AS first_half_actual_non_null,
        COUNT(cr.actual_value) FILTER (
            WHERE cr.period_start = h.hour_start + INTERVAL '30 minutes'
              AND cr.period_end = h.hour_start + INTERVAL '1 hour'
        ) AS second_half_actual_non_null,
        COALESCE(
            BOOL_OR(
                cr.period_start < h.hour_start
                OR cr.period_end > h.hour_start + INTERVAL '1 hour'
            ), FALSE
        ) AS has_cross_boundary_interval,
        COALESCE(
            BOOL_OR(
                cr.period_start >= h.hour_start
                AND cr.period_end <= h.hour_start + INTERVAL '1 hour'
                AND NOT (
                    (cr.period_start = h.hour_start
                     AND cr.period_end = h.hour_start + INTERVAL '30 minutes')
                    OR
                    (cr.period_start = h.hour_start + INTERVAL '30 minutes'
                     AND cr.period_end = h.hour_start + INTERVAL '1 hour')
                )
            ), FALSE
        ) AS has_unexpected_interval
    FROM hours h
    LEFT JOIN carbon_rows cr
      ON cr.period_start < h.hour_start + INTERVAL '1 hour'
     AND cr.period_end > h.hour_start
    GROUP BY h.hour_start
),
carbon_values AS (
    SELECT
        h.hour_start,
        MAX(cr.forecast_value) FILTER (
            WHERE cr.period_start = h.hour_start
              AND cr.period_end = h.hour_start + INTERVAL '30 minutes'
        ) AS first_forecast,
        MAX(cr.forecast_value) FILTER (
            WHERE cr.period_start = h.hour_start + INTERVAL '30 minutes'
              AND cr.period_end = h.hour_start + INTERVAL '1 hour'
        ) AS second_forecast,
        MAX(cr.actual_value) FILTER (
            WHERE cr.period_start = h.hour_start
              AND cr.period_end = h.hour_start + INTERVAL '30 minutes'
        ) AS first_actual,
        MAX(cr.actual_value) FILTER (
            WHERE cr.period_start = h.hour_start + INTERVAL '30 minutes'
              AND cr.period_end = h.hour_start + INTERVAL '1 hour'
        ) AS second_actual
    FROM hours h
    LEFT JOIN carbon_rows cr
      ON cr.period_start < h.hour_start + INTERVAL '1 hour'
     AND cr.period_end > h.hour_start
    GROUP BY h.hour_start
)
SELECT
    hc.hour_start AT TIME ZONE 'UTC' AS hour_start_utc,
    hc.first_half_count,
    hc.second_half_count,
    hc.overlapping_row_count,
    hc.has_cross_boundary_interval,
    hc.has_unexpected_interval,
    30 * (LEAST(hc.first_half_count, 1) + LEAST(hc.second_half_count, 1))
        AS expected_half_hour_slot_coverage_minutes,
    CASE
        WHEN hc.first_half_count = 1
         AND hc.second_half_count = 1
         AND hc.overlapping_row_count = 2
         AND NOT hc.has_cross_boundary_interval
         AND NOT hc.has_unexpected_interval
        THEN 60
        ELSE NULL
    END AS valid_complete_hour_minutes,
    30 * (LEAST(hc.first_half_forecast_non_null, 1)
          + LEAST(hc.second_half_forecast_non_null, 1))
        AS forecast_value_coverage_minutes,
    30 * (LEAST(hc.first_half_actual_non_null, 1)
          + LEAST(hc.second_half_actual_non_null, 1))
        AS actual_value_coverage_minutes,
    CASE
        WHEN hc.first_half_count = 1
         AND hc.second_half_count = 1
         AND hc.overlapping_row_count = 2
         AND NOT hc.has_cross_boundary_interval
         AND NOT hc.has_unexpected_interval
         AND cv.first_forecast IS NOT NULL
         AND cv.second_forecast IS NOT NULL
        THEN (cv.first_forecast + cv.second_forecast) / 2
        ELSE NULL
    END AS hourly_forecast,
    CASE
        WHEN hc.first_half_count = 1
         AND hc.second_half_count = 1
         AND hc.overlapping_row_count = 2
         AND NOT hc.has_cross_boundary_interval
         AND NOT hc.has_unexpected_interval
         AND cv.first_actual IS NOT NULL
         AND cv.second_actual IS NOT NULL
        THEN (cv.first_actual + cv.second_actual) / 2
        ELSE NULL
    END AS hourly_actual,
    CASE
        WHEN hc.first_half_count = 0 AND hc.second_half_count = 0
            THEN 'MISSING ENTIRE HOUR'
        WHEN hc.first_half_count = 0 OR hc.second_half_count = 0
            THEN 'MISSING HALF-HOUR'
        WHEN hc.first_half_count <> 1 OR hc.second_half_count <> 1
            THEN 'DUPLICATE HALF-HOUR'
        WHEN hc.has_cross_boundary_interval OR hc.has_unexpected_interval
            THEN 'UNEXPECTED OR CROSS-BOUNDARY INTERVAL'
        WHEN hc.overlapping_row_count <> 2
            THEN 'OVERLAP OR EXTRA INTERVAL'
        ELSE 'EXPECTED HALF-HOURS PRESENT'
    END AS interval_status,
    CASE
        WHEN hc.first_half_count = 1
         AND hc.second_half_count = 1
         AND hc.overlapping_row_count = 2
         AND NOT hc.has_cross_boundary_interval
         AND NOT hc.has_unexpected_interval
         AND cv.first_forecast IS NOT NULL
         AND cv.second_forecast IS NOT NULL
            THEN 'FORECAST COMPLETE'
        WHEN hc.first_half_count = 1 AND hc.second_half_count = 1
            THEN 'FORECAST VALUE INCOMPLETE OR INTERVAL INVALID'
        ELSE 'FORECAST VALUE INCOMPLETE'
    END AS forecast_status,
    CASE
        WHEN hc.first_half_count = 1
         AND hc.second_half_count = 1
         AND hc.overlapping_row_count = 2
         AND NOT hc.has_cross_boundary_interval
         AND NOT hc.has_unexpected_interval
         AND cv.first_actual IS NOT NULL
         AND cv.second_actual IS NOT NULL
            THEN 'ACTUAL COMPLETE'
        WHEN hc.first_half_count = 1 AND hc.second_half_count = 1
            THEN 'ACTUAL VALUE INCOMPLETE OR INTERVAL INVALID'
        ELSE 'ACTUAL VALUE INCOMPLETE'
    END AS actual_status
FROM hour_checks hc
JOIN carbon_values cv USING (hour_start)
ORDER BY hc.hour_start;


-- ============================================================
-- SECTION 5: ORIGINAL GENERATION INTERVALS AND DURATIONS
-- Inspect actual source intervals; do not assume half-hour periods.
-- ============================================================

WITH raw_window_settings AS (
    SELECT
        current_setting('app.t2_execution_approved', true) AS approved_flag,
        current_setting('app.t2_window_start', true) AS raw_window_start,
        current_setting('app.t2_window_end', true) AS raw_window_end
), parsed_window AS (
    SELECT
        approved_flag,
        CASE
            WHEN approved_flag = 'true'
             AND raw_window_start ~ '^[0-9]{4}-[0-9]{2}-[0-9]{2}[ T][0-9]{2}:[0-9]{2}(:[0-9]{2}(\.[0-9]+)?)?([+]00(:00)?|Z)$'
             AND pg_input_is_valid(raw_window_start, 'timestamp with time zone')
            THEN raw_window_start::timestamptz
            ELSE NULL::timestamptz
        END AS parsed_start,
        CASE
            WHEN approved_flag = 'true'
             AND raw_window_end ~ '^[0-9]{4}-[0-9]{2}-[0-9]{2}[ T][0-9]{2}:[0-9]{2}(:[0-9]{2}(\.[0-9]+)?)?([+]00(:00)?|Z)$'
             AND pg_input_is_valid(raw_window_end, 'timestamp with time zone')
            THEN raw_window_end::timestamptz
            ELSE NULL::timestamptz
        END AS parsed_end
    FROM raw_window_settings
), params AS (
    SELECT
        CASE
            WHEN parsed_start IS NOT NULL
             AND parsed_end IS NOT NULL
             AND parsed_end > parsed_start
             AND parsed_start = date_trunc('hour', parsed_start AT TIME ZONE 'UTC') AT TIME ZONE 'UTC'
             AND parsed_end = date_trunc('hour', parsed_end AT TIME ZONE 'UTC') AT TIME ZONE 'UTC'
            THEN parsed_start
            ELSE NULL::timestamptz
        END AS window_start,
        CASE
            WHEN parsed_start IS NOT NULL
             AND parsed_end IS NOT NULL
             AND parsed_end > parsed_start
             AND parsed_start = date_trunc('hour', parsed_start AT TIME ZONE 'UTC') AT TIME ZONE 'UTC'
             AND parsed_end = date_trunc('hour', parsed_end AT TIME ZONE 'UTC') AT TIME ZONE 'UTC'
            THEN parsed_end
            ELSE NULL::timestamptz
        END AS window_end
    FROM parsed_window
 )
SELECT
    gm.generation_id,
    ds.source_name,
    ft.fuel_code,
    gm.period_start AT TIME ZONE 'UTC' AS period_start_utc,
    gm.period_end AT TIME ZONE 'UTC' AS period_end_utc,
    EXTRACT(EPOCH FROM (gm.period_end - gm.period_start)) / 60
        AS duration_minutes,
    gm.percentage,
    gm.last_collected_at AT TIME ZONE 'UTC' AS last_collected_at_utc
FROM generation_mix gm
JOIN data_sources ds ON ds.source_id = gm.source_id
JOIN fuel_types ft ON ft.fuel_id = gm.fuel_id
CROSS JOIN params p
WHERE ds.source_name = 'carbon_intensity'
  AND p.window_start IS NOT NULL
  AND p.window_end IS NOT NULL
  AND gm.period_start < p.window_end
  AND gm.period_end > p.window_start
ORDER BY gm.period_start, ft.fuel_code;


-- ============================================================
-- SECTION 6: GENERATION HOURLY COVERAGE AND TIME-WEIGHTED
-- AGGREGATION BY FUEL
--
-- Coverage is measured only from actual source rows with a non-NULL
-- generation_id. Missing LEFT JOIN rows contribute zero summed and
-- union coverage minutes, zero overlap excess, and no overlap flag.
-- A missing fuel category keeps the hourly percentage NULL.
-- A complete hourly result requires 60 covered minutes and no overlap.
-- ============================================================

WITH raw_window_settings AS (
    SELECT
        current_setting('app.t2_execution_approved', true) AS approved_flag,
        current_setting('app.t2_window_start', true) AS raw_window_start,
        current_setting('app.t2_window_end', true) AS raw_window_end
), parsed_window AS (
    SELECT
        approved_flag,
        CASE
            WHEN approved_flag = 'true'
             AND raw_window_start ~ '^[0-9]{4}-[0-9]{2}-[0-9]{2}[ T][0-9]{2}:[0-9]{2}(:[0-9]{2}(\.[0-9]+)?)?([+]00(:00)?|Z)$'
             AND pg_input_is_valid(raw_window_start, 'timestamp with time zone')
            THEN raw_window_start::timestamptz
            ELSE NULL::timestamptz
        END AS parsed_start,
        CASE
            WHEN approved_flag = 'true'
             AND raw_window_end ~ '^[0-9]{4}-[0-9]{2}-[0-9]{2}[ T][0-9]{2}:[0-9]{2}(:[0-9]{2}(\.[0-9]+)?)?([+]00(:00)?|Z)$'
             AND pg_input_is_valid(raw_window_end, 'timestamp with time zone')
            THEN raw_window_end::timestamptz
            ELSE NULL::timestamptz
        END AS parsed_end
    FROM raw_window_settings
), params AS (
    SELECT
        CASE
            WHEN parsed_start IS NOT NULL
             AND parsed_end IS NOT NULL
             AND parsed_end > parsed_start
             AND parsed_start = date_trunc('hour', parsed_start AT TIME ZONE 'UTC') AT TIME ZONE 'UTC'
             AND parsed_end = date_trunc('hour', parsed_end AT TIME ZONE 'UTC') AT TIME ZONE 'UTC'
            THEN parsed_start
            ELSE NULL::timestamptz
        END AS window_start,
        CASE
            WHEN parsed_start IS NOT NULL
             AND parsed_end IS NOT NULL
             AND parsed_end > parsed_start
             AND parsed_start = date_trunc('hour', parsed_start AT TIME ZONE 'UTC') AT TIME ZONE 'UTC'
             AND parsed_end = date_trunc('hour', parsed_end AT TIME ZONE 'UTC') AT TIME ZONE 'UTC'
            THEN parsed_end
            ELSE NULL::timestamptz
        END AS window_end
    FROM parsed_window
),
hours AS (
    SELECT gs.hour_start
    FROM params p
    CROSS JOIN LATERAL generate_series(
        p.window_start,
        p.window_end - INTERVAL '1 hour',
        INTERVAL '1 hour'
    ) AS gs(hour_start)
    WHERE p.window_start IS NOT NULL
      AND p.window_end IS NOT NULL
      AND p.window_end > p.window_start
      AND p.window_start = date_trunc('hour', p.window_start AT TIME ZONE 'UTC')
                                      AT TIME ZONE 'UTC'
      AND p.window_end = date_trunc('hour', p.window_end AT TIME ZONE 'UTC')
                                    AT TIME ZONE 'UTC'
),
expected_fuels(fuel_code) AS (
    VALUES ('biomass'), ('coal'), ('imports'), ('gas'), ('nuclear'),
           ('other'), ('hydro'), ('solar'), ('wind')
),
source_rows AS (
    SELECT
        gm.generation_id,
        gm.fuel_id,
        ft.fuel_code,
        gm.period_start,
        gm.period_end,
        gm.percentage
    FROM generation_mix gm
    JOIN data_sources ds ON ds.source_id = gm.source_id
    JOIN fuel_types ft ON ft.fuel_id = gm.fuel_id
    CROSS JOIN params p
    WHERE ds.source_name = 'carbon_intensity'
      AND p.window_start IS NOT NULL
      AND p.window_end IS NOT NULL
      AND gm.period_start < p.window_end
      AND gm.period_end > p.window_start
),

hour_fuel AS (
    SELECT
        h.hour_start,
        ef.fuel_code,

        COUNT(sr.generation_id) AS interval_count,

        COUNT(sr.percentage) FILTER (
    WHERE sr.generation_id IS NOT NULL
) AS non_null_percentage_count,

        COALESCE(
            SUM(
                EXTRACT(EPOCH FROM (
                    LEAST(
                        sr.period_end,
                        h.hour_start + INTERVAL '1 hour'
                    )
                    - GREATEST(sr.period_start, h.hour_start)
                )) / 60
            ) FILTER (
                WHERE sr.generation_id IS NOT NULL
            ),
            0
        ) AS summed_covered_minutes,

        COALESCE((
            SELECT SUM(
                EXTRACT(EPOCH FROM (
                    upper(covered_range) - lower(covered_range)
                )) / 60
            )
            FROM unnest((
                SELECT range_agg(
                    tstzrange(
                        GREATEST(u.period_start, h.hour_start),
                        LEAST(
                            u.period_end,
                            h.hour_start + INTERVAL '1 hour'
                        ),
                        '[)'
                    )
                )
                FROM source_rows u
                WHERE u.fuel_id = ft.fuel_id
                  AND u.generation_id IS NOT NULL
                  AND u.period_start < h.hour_start + INTERVAL '1 hour'
                  AND u.period_end > h.hour_start
            )) AS ranges(covered_range)
        ), 0) AS union_covered_minutes,

        SUM(
            sr.percentage * (
                EXTRACT(EPOCH FROM (
                    LEAST(
                        sr.period_end,
                        h.hour_start + INTERVAL '1 hour'
                    )
                    - GREATEST(sr.period_start, h.hour_start)
                )) / 60
            )
        ) FILTER (
            WHERE sr.generation_id IS NOT NULL
        ) AS weighted_percentage_minutes,

        COALESCE(
            BOOL_OR(
                EXTRACT(EPOCH FROM (
                    sr.period_end - sr.period_start
                )) / 60 <> 30
            ) FILTER (
                WHERE sr.generation_id IS NOT NULL
            ),
            FALSE
        ) AS has_nonstandard_source_duration,

        EXISTS (
            SELECT 1
            FROM source_rows a
            JOIN source_rows b
              ON a.fuel_id = b.fuel_id
             AND a.generation_id < b.generation_id
             AND a.period_start < b.period_end
             AND b.period_start < a.period_end
            WHERE a.fuel_id = ft.fuel_id
              AND a.period_start < h.hour_start + INTERVAL '1 hour'
              AND a.period_end > h.hour_start
              AND b.period_start < h.hour_start + INTERVAL '1 hour'
              AND b.period_end > h.hour_start
        ) AS has_overlap

    FROM hours h

    CROSS JOIN expected_fuels ef

    LEFT JOIN fuel_types ft
      ON ft.fuel_code = ef.fuel_code

    LEFT JOIN source_rows sr
      ON sr.fuel_id = ft.fuel_id
     AND sr.period_start < h.hour_start + INTERVAL '1 hour'
     AND sr.period_end > h.hour_start
    GROUP BY
        h.hour_start,
        ef.fuel_code,
        ft.fuel_id
)

SELECT
    hour_start AT TIME ZONE 'UTC' AS hour_start_utc,
    fuel_code,
    interval_count,
    non_null_percentage_count,
    summed_covered_minutes,
    union_covered_minutes,

    GREATEST(
        summed_covered_minutes - union_covered_minutes,
        0
    ) AS overlap_excess_minutes,

    has_overlap,
    has_nonstandard_source_duration,

    CASE
        WHEN interval_count > 0
         AND union_covered_minutes = 60
         AND summed_covered_minutes = 60
         AND NOT has_overlap
         AND non_null_percentage_count = interval_count
         AND weighted_percentage_minutes IS NOT NULL
        THEN weighted_percentage_minutes / 60
        ELSE NULL
    END AS hourly_time_weighted_percentage,

    CASE
        WHEN interval_count = 0
            THEN 'MISSING FUEL INTERVALS'

        WHEN has_overlap
            THEN 'OVERLAPPING INTERVALS'

        WHEN union_covered_minutes <> 60
            THEN 'UNION COVERAGE NOT 60 MINUTES'

        WHEN summed_covered_minutes <> 60
            THEN 'SUMMED COVERAGE NOT 60 MINUTES'

        WHEN non_null_percentage_count <> interval_count
            THEN 'INCOMPLETE NON-NULL PERCENTAGE VALUES'

        WHEN weighted_percentage_minutes IS NULL
            THEN 'MISSING WEIGHTED NUMERATOR'

        WHEN has_nonstandard_source_duration
            THEN 'COMPLETE COVERAGE - NONSTANDARD DURATION; REVIEW'

        ELSE '60-MINUTE COVERAGE COMPLETE'
    END AS coverage_status

FROM hour_fuel
ORDER BY hour_start, fuel_code;
-- ============================================================
-- SECTION 7: GENERATION COVERAGE RISK AND FUEL PERCENTAGE
-- PER ORIGINAL INTERVAL
--
-- The hourly collector schedule does not prove that both
-- half-hour Generation intervals were captured. This query
-- measures stored interval coverage; it does not prove a
-- scheduler defect or authorize scheduler changes.
-- ============================================================

WITH raw_window_settings AS (
    SELECT
        current_setting('app.t2_execution_approved', true) AS approved_flag,
        current_setting('app.t2_window_start', true) AS raw_window_start,
        current_setting('app.t2_window_end', true) AS raw_window_end
), parsed_window AS (
    SELECT
        approved_flag,
        CASE
            WHEN approved_flag = 'true'
             AND raw_window_start ~ '^[0-9]{4}-[0-9]{2}-[0-9]{2}[ T][0-9]{2}:[0-9]{2}(:[0-9]{2}(\.[0-9]+)?)?([+]00(:00)?|Z)$'
             AND pg_input_is_valid(raw_window_start, 'timestamp with time zone')
            THEN raw_window_start::timestamptz
            ELSE NULL::timestamptz
        END AS parsed_start,
        CASE
            WHEN approved_flag = 'true'
             AND raw_window_end ~ '^[0-9]{4}-[0-9]{2}-[0-9]{2}[ T][0-9]{2}:[0-9]{2}(:[0-9]{2}(\.[0-9]+)?)?([+]00(:00)?|Z)$'
             AND pg_input_is_valid(raw_window_end, 'timestamp with time zone')
            THEN raw_window_end::timestamptz
            ELSE NULL::timestamptz
        END AS parsed_end
    FROM raw_window_settings
), params AS (
    SELECT
        CASE
            WHEN parsed_start IS NOT NULL
             AND parsed_end IS NOT NULL
             AND parsed_end > parsed_start
             AND parsed_start = date_trunc('hour', parsed_start AT TIME ZONE 'UTC') AT TIME ZONE 'UTC'
             AND parsed_end = date_trunc('hour', parsed_end AT TIME ZONE 'UTC') AT TIME ZONE 'UTC'
            THEN parsed_start
            ELSE NULL::timestamptz
        END AS window_start,
        CASE
            WHEN parsed_start IS NOT NULL
             AND parsed_end IS NOT NULL
             AND parsed_end > parsed_start
             AND parsed_start = date_trunc('hour', parsed_start AT TIME ZONE 'UTC') AT TIME ZONE 'UTC'
             AND parsed_end = date_trunc('hour', parsed_end AT TIME ZONE 'UTC') AT TIME ZONE 'UTC'
            THEN parsed_end
            ELSE NULL::timestamptz
        END AS window_end
    FROM parsed_window
),
expected_fuels(fuel_code) AS (
    VALUES ('biomass'), ('coal'), ('imports'), ('gas'), ('nuclear'),
           ('other'), ('hydro'), ('solar'), ('wind')
),
generation_rows AS (
    SELECT
        gm.period_start,
        gm.period_end,
        ft.fuel_code,
        gm.percentage
    FROM generation_mix gm
    JOIN data_sources ds ON ds.source_id = gm.source_id
    JOIN fuel_types ft ON ft.fuel_id = gm.fuel_id
    CROSS JOIN params p
    WHERE ds.source_name = 'carbon_intensity'
      AND p.window_start IS NOT NULL
      AND p.window_end IS NOT NULL
      AND gm.period_start < p.window_end
      AND gm.period_end > p.window_start
),
interval_keys AS (
    SELECT DISTINCT period_start, period_end
    FROM generation_rows
),
interval_summary AS (
    SELECT
        i.period_start,
        i.period_end,
        COUNT(gr.fuel_code) AS fuel_rows,
        COUNT(DISTINCT gr.fuel_code) AS distinct_fuels,
        COUNT(gr.percentage) AS non_null_percentage_count,
        SUM(gr.percentage) AS original_percentage_sum,
        ARRAY(
            SELECT e.fuel_code
            FROM expected_fuels e
            WHERE NOT EXISTS (
                SELECT 1 FROM generation_rows x
                WHERE x.period_start = i.period_start
                  AND x.period_end = i.period_end
                  AND x.fuel_code = e.fuel_code
            )
            ORDER BY e.fuel_code
        ) AS missing_fuel_codes,
        ARRAY(
            SELECT DISTINCT x.fuel_code
            FROM generation_rows x
            WHERE x.period_start = i.period_start
              AND x.period_end = i.period_end
              AND NOT EXISTS (
                  SELECT 1 FROM expected_fuels e
                  WHERE e.fuel_code = x.fuel_code
              )
            ORDER BY x.fuel_code
        ) AS unexpected_fuel_codes
    FROM interval_keys i
    LEFT JOIN generation_rows gr
      ON gr.period_start = i.period_start
     AND gr.period_end = i.period_end
    GROUP BY i.period_start, i.period_end
)
SELECT
    period_start AT TIME ZONE 'UTC' AS period_start_utc,
    period_end AT TIME ZONE 'UTC' AS period_end_utc,
    EXTRACT(EPOCH FROM (period_end - period_start)) / 60
        AS duration_minutes,
    fuel_rows,
    distinct_fuels,
    missing_fuel_codes,
    unexpected_fuel_codes,
    non_null_percentage_count,
    original_percentage_sum,
    original_percentage_sum - 100 AS deviation_percentage_points,
    CASE
        WHEN CARDINALITY(missing_fuel_codes) > 0
            THEN 'MISSING EXPECTED FUEL'
        WHEN CARDINALITY(unexpected_fuel_codes) > 0
            THEN 'UNEXPECTED FUEL'
        WHEN distinct_fuels <> 9 OR fuel_rows <> 9
            THEN 'FUEL CATEGORY COUNT REQUIRES REVIEW'
        WHEN non_null_percentage_count <> fuel_rows
            THEN 'NULL PERCENTAGE REQUIRES REVIEW'
        ELSE 'EXPECTED FUEL CATEGORIES PRESENT'
    END AS category_status,
    CASE
        WHEN CARDINALITY(missing_fuel_codes) > 0
          OR CARDINALITY(unexpected_fuel_codes) > 0
          OR distinct_fuels <> 9
          OR fuel_rows <> 9
            THEN 'DO NOT INTERPRET SUM AS COMPLETE MIX'
        ELSE 'REPORT ORIGINAL SUM AND DEVIATION; NO TOLERANCE APPLIED'
    END AS percentage_sum_review
FROM interval_summary
ORDER BY period_start, period_end;


-- ============================================================
-- SECTION 8: EXPECTED FUEL CATALOG AND CITY COMPLETENESS
-- Checks exact configured reference values, not historical
-- interval coverage.
-- ============================================================

WITH expected_fuels(fuel_code) AS (
    VALUES ('biomass'), ('coal'), ('imports'), ('gas'), ('nuclear'),
           ('other'), ('hydro'), ('solar'), ('wind')
),
expected_cities(city) AS (
    VALUES ('London'), ('Manchester'), ('Edinburgh')
)
SELECT
    'FUEL_CATALOG' AS catalog_type,
    COUNT(*) AS configured_rows,
    COUNT(DISTINCT fuel_code) AS distinct_values,
    ARRAY(
        SELECT e.fuel_code FROM expected_fuels e
        WHERE NOT EXISTS (
            SELECT 1 FROM fuel_types f WHERE f.fuel_code = e.fuel_code
        )
        ORDER BY e.fuel_code
    ) AS missing_values,
    ARRAY(
        SELECT DISTINCT f.fuel_code FROM fuel_types f
        WHERE NOT EXISTS (
            SELECT 1 FROM expected_fuels e WHERE e.fuel_code = f.fuel_code
        )
        ORDER BY f.fuel_code
    ) AS unexpected_values
FROM fuel_types
UNION ALL
SELECT
    'CITY_CATALOG',
    COUNT(*),
    COUNT(DISTINCT city),
    ARRAY(
        SELECT e.city FROM expected_cities e
        WHERE NOT EXISTS (
            SELECT 1 FROM locations l WHERE l.city = e.city
        )
        ORDER BY e.city
    ),
    ARRAY(
        SELECT DISTINCT l.city FROM locations l
        WHERE NOT EXISTS (
            SELECT 1 FROM expected_cities e WHERE e.city = l.city
        )
        ORDER BY l.city
    )
FROM locations;


-- ============================================================
-- SECTION 9: WEATHER AT H AND H+1, WITH FIELD-LEVEL NULLS
--
-- Wind at H is the approved analytical reference.
-- Sunshine at H+1 is CONDITIONALLY APPROVED for preceding hour [H,H+1).
-- Historical default-model identity remains UNVERIFIED; retain this limitation.
-- Do not shift the complete weather row. Sunshine use remains conditional
-- on the historical model-identity limitation being acknowledged.
-- last_collected_at is row update time, not per-field freshness.
-- Because ingestion preserves prior non-NULL fields with COALESCE,
-- a stored non-NULL metric is not proof it was present in the latest
-- API response. This query reports stored state only.
-- ============================================================

WITH raw_window_settings AS (
    SELECT
        current_setting('app.t2_execution_approved', true) AS approved_flag,
        current_setting('app.t2_window_start', true) AS raw_window_start,
        current_setting('app.t2_window_end', true) AS raw_window_end
), parsed_window AS (
    SELECT
        approved_flag,
        CASE
            WHEN approved_flag = 'true'
             AND raw_window_start ~ '^[0-9]{4}-[0-9]{2}-[0-9]{2}[ T][0-9]{2}:[0-9]{2}(:[0-9]{2}(\.[0-9]+)?)?([+]00(:00)?|Z)$'
             AND pg_input_is_valid(raw_window_start, 'timestamp with time zone')
            THEN raw_window_start::timestamptz
            ELSE NULL::timestamptz
        END AS parsed_start,
        CASE
            WHEN approved_flag = 'true'
             AND raw_window_end ~ '^[0-9]{4}-[0-9]{2}-[0-9]{2}[ T][0-9]{2}:[0-9]{2}(:[0-9]{2}(\.[0-9]+)?)?([+]00(:00)?|Z)$'
             AND pg_input_is_valid(raw_window_end, 'timestamp with time zone')
            THEN raw_window_end::timestamptz
            ELSE NULL::timestamptz
        END AS parsed_end
    FROM raw_window_settings
), params AS (
    SELECT
        CASE
            WHEN parsed_start IS NOT NULL
             AND parsed_end IS NOT NULL
             AND parsed_end > parsed_start
             AND parsed_start = date_trunc('hour', parsed_start AT TIME ZONE 'UTC') AT TIME ZONE 'UTC'
             AND parsed_end = date_trunc('hour', parsed_end AT TIME ZONE 'UTC') AT TIME ZONE 'UTC'
            THEN parsed_start
            ELSE NULL::timestamptz
        END AS window_start,
        CASE
            WHEN parsed_start IS NOT NULL
             AND parsed_end IS NOT NULL
             AND parsed_end > parsed_start
             AND parsed_start = date_trunc('hour', parsed_start AT TIME ZONE 'UTC') AT TIME ZONE 'UTC'
             AND parsed_end = date_trunc('hour', parsed_end AT TIME ZONE 'UTC') AT TIME ZONE 'UTC'
            THEN parsed_end
            ELSE NULL::timestamptz
        END AS window_end
    FROM parsed_window
),
hours AS (
    SELECT gs.hour_start
    FROM params p
    CROSS JOIN LATERAL generate_series(
        p.window_start,
        p.window_end - INTERVAL '1 hour',
        INTERVAL '1 hour'
    ) AS gs(hour_start)
    WHERE p.window_start IS NOT NULL
      AND p.window_end IS NOT NULL
      AND p.window_end > p.window_start
      AND p.window_start = date_trunc('hour', p.window_start AT TIME ZONE 'UTC')
                                      AT TIME ZONE 'UTC'
      AND p.window_end = date_trunc('hour', p.window_end AT TIME ZONE 'UTC')
                                    AT TIME ZONE 'UTC'
),
expected_cities(city) AS (
    VALUES ('London'), ('Manchester'), ('Edinburgh')
),
weather_source AS (
    SELECT
        wh.weather_id,
        wh.location_id,
        loc.city,
        wh.valid_at,
        wh.wind_speed_80m,
        wh.wind_direction_80m,
        wh.wind_speed_180m,
        wh.wind_direction_180m,
        wh.sunshine_duration_seconds,
        wh.last_collected_at
    FROM weather_hourly wh
    JOIN data_sources ds
      ON ds.source_id = wh.source_id
    JOIN locations loc
      ON loc.location_id = wh.location_id
    WHERE ds.source_name = 'open_meteo'
)
SELECT
    h.hour_start AT TIME ZONE 'UTC' AS hour_start_utc,
    ec.city,
    w.valid_at AT TIME ZONE 'UTC' AS wind_valid_at_utc,
    s.valid_at AT TIME ZONE 'UTC' AS sunshine_valid_at_utc,
    w.wind_speed_80m,
    w.wind_direction_80m,
    w.wind_speed_180m,
    w.wind_direction_180m,
    s.sunshine_duration_seconds,
    CASE WHEN w.weather_id IS NULL THEN 'MISSING WIND ROW'
         ELSE 'WIND ROW FOUND' END AS wind_row_status,
    CASE WHEN w.weather_id IS NULL THEN 'NO WIND ROW'
         WHEN w.wind_speed_80m IS NULL THEN 'WIND 80M SPEED NULL'
         ELSE 'WIND 80M SPEED PRESENT' END AS wind_80m_speed_status,
    CASE WHEN w.weather_id IS NULL THEN 'NO WIND ROW'
         WHEN w.wind_direction_80m IS NULL THEN 'WIND 80M DIRECTION NULL'
         ELSE 'WIND 80M DIRECTION PRESENT' END AS wind_80m_direction_status,
    CASE WHEN w.weather_id IS NULL THEN 'NO WIND ROW'
         WHEN w.wind_speed_180m IS NULL THEN 'WIND 180M SPEED NULL'
         ELSE 'WIND 180M SPEED PRESENT' END AS wind_180m_speed_status,
    CASE WHEN w.weather_id IS NULL THEN 'NO WIND ROW'
         WHEN w.wind_direction_180m IS NULL THEN 'WIND 180M DIRECTION NULL'
         ELSE 'WIND 180M DIRECTION PRESENT' END AS wind_180m_direction_status,
    CASE WHEN s.weather_id IS NULL THEN 'MISSING SUNSHINE H+1 ROW'
         WHEN s.sunshine_duration_seconds IS NULL THEN 'SUNSHINE VALUE NULL'
         ELSE 'SUNSHINE VALUE PRESENT' END AS sunshine_status,
    CASE WHEN s.sunshine_duration_seconds = 0 THEN 'VALID ZERO'
         WHEN s.sunshine_duration_seconds IS NULL THEN 'NULL OR MISSING'
         ELSE 'NONZERO VALUE' END AS sunshine_value_status,
    w.last_collected_at AT TIME ZONE 'UTC' AS wind_row_last_updated_utc,
    s.last_collected_at AT TIME ZONE 'UTC' AS sunshine_row_last_updated_utc
FROM hours h
CROSS JOIN expected_cities ec
LEFT JOIN locations l ON l.city = ec.city
LEFT JOIN weather_source w
  ON w.location_id = l.location_id
 AND w.valid_at = h.hour_start
LEFT JOIN weather_source s
  ON s.location_id = l.location_id
 AND s.valid_at = h.hour_start + INTERVAL '1 hour'
ORDER BY h.hour_start, ec.city;


-- ============================================================
-- SECTION 10: ANALYTICAL OUTPUT JOIN AND JOIN FANOUT VALIDATION
-- Rebuild the same exact-slot Carbon hour logic used in Section 4,
-- explicitly reject extra/overlapping Carbon intervals, then join the
-- national hourly result to the expected city spine and Weather at H/H+1.
-- Output grain: exactly one row per UTC hour-city.
-- Sunshine H+1 remains CONDITIONAL; historical model identity UNVERIFIED.

WITH raw_window_settings AS (
    SELECT
        current_setting('app.t2_execution_approved', true) AS approved_flag,
        current_setting('app.t2_window_start', true) AS raw_window_start,
        current_setting('app.t2_window_end', true) AS raw_window_end
),
parsed_window AS (
    SELECT
        approved_flag,
        CASE
            WHEN approved_flag = 'true'
             AND raw_window_start ~ '^[0-9]{4}-[0-9]{2}-[0-9]{2}[ T][0-9]{2}:[0-9]{2}(:[0-9]{2}(\.[0-9]+)?)?([+]00(:00)?|Z)$'
             AND pg_input_is_valid(raw_window_start, 'timestamp with time zone')
            THEN raw_window_start::timestamptz
            ELSE NULL::timestamptz
        END AS parsed_start,
        CASE
            WHEN approved_flag = 'true'
             AND raw_window_end ~ '^[0-9]{4}-[0-9]{2}-[0-9]{2}[ T][0-9]{2}:[0-9]{2}(:[0-9]{2}(\.[0-9]+)?)?([+]00(:00)?|Z)$'
             AND pg_input_is_valid(raw_window_end, 'timestamp with time zone')
            THEN raw_window_end::timestamptz
            ELSE NULL::timestamptz
        END AS parsed_end
    FROM raw_window_settings
),
params AS (
    SELECT
        CASE
            WHEN parsed_start IS NOT NULL
             AND parsed_end IS NOT NULL
             AND parsed_end > parsed_start
             AND parsed_start = date_trunc('hour', parsed_start AT TIME ZONE 'UTC') AT TIME ZONE 'UTC'
             AND parsed_end = date_trunc('hour', parsed_end AT TIME ZONE 'UTC') AT TIME ZONE 'UTC'
            THEN parsed_start
            ELSE NULL::timestamptz
        END AS window_start,
        CASE
            WHEN parsed_start IS NOT NULL
             AND parsed_end IS NOT NULL
             AND parsed_end > parsed_start
             AND parsed_start = date_trunc('hour', parsed_start AT TIME ZONE 'UTC') AT TIME ZONE 'UTC'
             AND parsed_end = date_trunc('hour', parsed_end AT TIME ZONE 'UTC') AT TIME ZONE 'UTC'
            THEN parsed_end
            ELSE NULL::timestamptz
        END AS window_end
    FROM parsed_window
),
window_state AS (
    SELECT
        CASE
            WHEN r.approved_flag IS DISTINCT FROM 'true'
                THEN 'NOT RUN - WINDOW NOT APPROVED'
            WHEN p.parsed_start IS NULL OR p.parsed_end IS NULL
                THEN 'NOT RUN - INVALID UTC WINDOW INPUT'
            WHEN p.parsed_end <= p.parsed_start
                THEN 'NOT RUN - INVALID WINDOW RANGE'
            WHEN p.parsed_start <> date_trunc('hour', p.parsed_start AT TIME ZONE 'UTC') AT TIME ZONE 'UTC'
              OR p.parsed_end <> date_trunc('hour', p.parsed_end AT TIME ZONE 'UTC') AT TIME ZONE 'UTC'
                THEN 'NOT RUN - WHOLE UTC HOURS REQUIRED'
            WHEN p.parsed_end - p.parsed_start < INTERVAL '1 hour'
                THEN 'NOT RUN - POSITIVE HOUR COUNT REQUIRED'
            ELSE 'VALID APPROVED UTC WINDOW'
        END AS status
    FROM raw_window_settings r
    CROSS JOIN parsed_window p
),

hours AS (
    SELECT gs.hour_start
    FROM params p
    CROSS JOIN LATERAL generate_series(
        p.window_start, p.window_end - INTERVAL '1 hour', INTERVAL '1 hour'
    ) AS gs(hour_start)
    WHERE p.window_start IS NOT NULL
      AND p.window_end IS NOT NULL
      AND p.window_end > p.window_start
      AND p.window_start = date_trunc(
              'hour', p.window_start AT TIME ZONE 'UTC'
          ) AT TIME ZONE 'UTC'
      AND p.window_end = date_trunc(
              'hour', p.window_end AT TIME ZONE 'UTC'
          ) AT TIME ZONE 'UTC'
      AND p.window_end - p.window_start >= INTERVAL '1 hour'
),
carbon_rows AS (
    SELECT ci.intensity_id, ci.period_start, ci.period_end,
           ci.forecast_value, ci.actual_value
    FROM carbon_intensity ci
    JOIN data_sources ds ON ds.source_id = ci.source_id
    CROSS JOIN params p
    WHERE ds.source_name = 'carbon_intensity'
      AND p.window_start IS NOT NULL
      AND ci.period_start < p.window_end
      AND ci.period_end > p.window_start
),
carbon_hour_checks AS (
    SELECT h.hour_start,
           COUNT(cr.intensity_id) AS intersecting_carbon_rows,
           COUNT(*) FILTER (WHERE cr.period_start = h.hour_start
                              AND cr.period_end = h.hour_start + INTERVAL '30 minutes') AS first_slot_rows,
           COUNT(*) FILTER (WHERE cr.period_start = h.hour_start + INTERVAL '30 minutes'
                              AND cr.period_end = h.hour_start + INTERVAL '1 hour') AS second_slot_rows,
           COUNT(*) FILTER (WHERE cr.intensity_id IS NOT NULL
                              AND NOT ((cr.period_start = h.hour_start AND cr.period_end = h.hour_start + INTERVAL '30 minutes')
                                    OR (cr.period_start = h.hour_start + INTERVAL '30 minutes' AND cr.period_end = h.hour_start + INTERVAL '1 hour'))) AS non_exact_or_extra_rows,
           MAX(cr.forecast_value) FILTER (WHERE cr.period_start = h.hour_start
                              AND cr.period_end = h.hour_start + INTERVAL '30 minutes') AS forecast_1,
           MAX(cr.forecast_value) FILTER (WHERE cr.period_start = h.hour_start + INTERVAL '30 minutes'
                              AND cr.period_end = h.hour_start + INTERVAL '1 hour') AS forecast_2,
           MAX(cr.actual_value) FILTER (WHERE cr.period_start = h.hour_start
                              AND cr.period_end = h.hour_start + INTERVAL '30 minutes') AS actual_1,
           MAX(cr.actual_value) FILTER (WHERE cr.period_start = h.hour_start + INTERVAL '30 minutes'
                              AND cr.period_end = h.hour_start + INTERVAL '1 hour') AS actual_2
    FROM hours h
    LEFT JOIN carbon_rows cr
      ON cr.period_start < h.hour_start + INTERVAL '1 hour'
     AND cr.period_end > h.hour_start
    GROUP BY h.hour_start
),
carbon_hour AS (
    SELECT hour_start,
           CASE WHEN first_slot_rows = 1 AND second_slot_rows = 1
                     AND non_exact_or_extra_rows = 0
                     AND intersecting_carbon_rows = 2
                     AND forecast_1 IS NOT NULL AND forecast_2 IS NOT NULL
                THEN (forecast_1 + forecast_2) / 2 END AS hourly_forecast,
           CASE WHEN first_slot_rows = 1 AND second_slot_rows = 1
                     AND non_exact_or_extra_rows = 0
                     AND intersecting_carbon_rows = 2
                     AND actual_1 IS NOT NULL AND actual_2 IS NOT NULL
                THEN (actual_1 + actual_2) / 2 END AS hourly_actual,
           first_slot_rows, second_slot_rows, non_exact_or_extra_rows,
           intersecting_carbon_rows
    FROM carbon_hour_checks
),
expected_cities(city) AS (VALUES ('London'), ('Manchester'), ('Edinburgh')),
weather_source AS (
    SELECT wh.weather_id, l.city, wh.valid_at,
           wh.wind_speed_80m, wh.wind_direction_80m,
           wh.wind_speed_180m, wh.wind_direction_180m,
           wh.sunshine_duration_seconds
    FROM weather_hourly wh
    JOIN data_sources ds ON ds.source_id = wh.source_id
                         AND ds.source_name = 'open_meteo'
    JOIN locations l ON l.location_id = wh.location_id
),
analytical_output AS (
    SELECT h.hour_start, ec.city,
           ch.hourly_forecast, ch.hourly_actual,
           ch.first_slot_rows, ch.second_slot_rows,
           ch.non_exact_or_extra_rows,
           w.weather_id AS wind_weather_id,
           w.wind_speed_80m, w.wind_direction_80m,
           w.wind_speed_180m, w.wind_direction_180m,
           sh.weather_id AS sunshine_weather_id,
           sh.sunshine_duration_seconds
    FROM hours h
    JOIN carbon_hour ch ON ch.hour_start = h.hour_start
    CROSS JOIN expected_cities ec
    LEFT JOIN weather_source w
      ON w.city = ec.city AND w.valid_at = h.hour_start
    LEFT JOIN weather_source sh
      ON sh.city = ec.city AND sh.valid_at = h.hour_start + INTERVAL '1 hour'
)


SELECT
    COUNT(*) AS combined_rows_after_join,

    COUNT(DISTINCT (hour_start, city))
        AS distinct_hour_city_keys,

    COUNT(*) - COUNT(DISTINCT (hour_start, city))
        AS duplicate_key_excess_rows,

    COUNT(*) FILTER (
        WHERE first_slot_rows = 1
          AND second_slot_rows = 1
          AND non_exact_or_extra_rows = 0
    ) AS rows_with_exact_complete_carbon_hour,

    COUNT(*) FILTER (
        WHERE hourly_forecast IS NOT NULL
    ) AS rows_with_hourly_forecast,

    COUNT(*) FILTER (
        WHERE hourly_actual IS NOT NULL
    ) AS rows_with_hourly_actual,

    COUNT(*) FILTER (
        WHERE wind_weather_id IS NOT NULL
    ) AS rows_with_wind_at_H,

    COUNT(*) FILTER (
        WHERE sunshine_weather_id IS NOT NULL
    ) AS rows_with_sunshine_at_H_plus_1,

    COUNT(*) FILTER (
        WHERE wind_weather_id IS NULL
    ) AS missing_wind_rows,

    COUNT(*) FILTER (
        WHERE sunshine_weather_id IS NULL
    ) AS missing_sunshine_rows,

    COUNT(*) FILTER (
        WHERE wind_weather_id IS NOT NULL
          AND wind_speed_80m IS NULL
    ) AS wind_rows_with_null_80m_speed,

    COUNT(*) FILTER (
        WHERE wind_weather_id IS NOT NULL
          AND wind_direction_80m IS NULL
    ) AS wind_rows_with_null_80m_direction,

    COUNT(*) FILTER (
        WHERE wind_weather_id IS NOT NULL
          AND wind_speed_180m IS NULL
    ) AS wind_rows_with_null_180m_speed,

    COUNT(*) FILTER (
        WHERE wind_weather_id IS NOT NULL
          AND wind_direction_180m IS NULL
    ) AS wind_rows_with_null_180m_direction,

    COUNT(*) FILTER (
        WHERE sunshine_weather_id IS NOT NULL
          AND sunshine_duration_seconds IS NULL
    ) AS sunshine_rows_with_null_value,

    COUNT(DISTINCT hour_start) AS analytical_hours,

    COUNT(DISTINCT city) AS represented_cities,

    (SELECT COUNT(*) FROM carbon_hour)
        AS national_carbon_hour_rows_before_city_join,

    (SELECT COUNT(*)
     FROM weather_source ws
     CROSS JOIN hours h
     WHERE ws.valid_at = h.hour_start)
        AS weather_wind_rows_before_join,

    (SELECT COUNT(*)
     FROM weather_source ws
     CROSS JOIN hours h
     WHERE ws.valid_at = h.hour_start + INTERVAL '1 hour')
        AS weather_sunshine_rows_before_join,

    (SELECT COUNT(*) FROM hours) AS expected_hours,

    (SELECT COUNT(*) FROM expected_cities) AS expected_cities,

  (SELECT status FROM window_state)
    AS window_execution_status,

    CASE
        WHEN (SELECT COUNT(*) FROM hours) = 0
        THEN 'NOT RUN - NO VALID APPROVED UTC WINDOW'

        WHEN COUNT(*) = 0
        THEN 'NOT RUN - NO ANALYTICAL ROWS'

        WHEN COUNT(*) =
             (SELECT COUNT(*) FROM hours)
             * (SELECT COUNT(*) FROM expected_cities)

         AND COUNT(*) = COUNT(DISTINCT (hour_start, city))

        THEN 'STRUCTURAL JOIN GRAIN PASSED'

        ELSE 'STRUCTURAL JOIN GRAIN FAILED'
    END AS analytical_join_status,

    CASE
        WHEN (SELECT COUNT(*) FROM hours) = 0
        THEN 'DATA COVERAGE NOT ASSESSED: INVALID WINDOW'

        WHEN COUNT(*) = 0
        THEN 'DATA COVERAGE NOT ASSESSED: NO ROWS'

        WHEN COUNT(*) <>
             (SELECT COUNT(*) FROM hours)
             * (SELECT COUNT(*) FROM expected_cities)
        THEN 'INCOMPLETE ANALYTICAL ROW SET'

        WHEN COUNT(*) FILTER (
            WHERE first_slot_rows = 1
              AND second_slot_rows = 1
              AND non_exact_or_extra_rows = 0
              AND hourly_forecast IS NOT NULL
        ) <> COUNT(*)
        THEN 'INCOMPLETE CARBON COVERAGE'

        WHEN COUNT(*) FILTER (
            WHERE wind_weather_id IS NOT NULL
        ) <> COUNT(*)

          OR COUNT(*) FILTER (
            WHERE sunshine_weather_id IS NOT NULL
        ) <> COUNT(*)
        THEN 'INCOMPLETE WEATHER ROW COVERAGE'

        WHEN COUNT(*) FILTER (
            WHERE wind_weather_id IS NOT NULL
              AND (
                  wind_speed_80m IS NULL
                  OR wind_direction_80m IS NULL
                  OR wind_speed_180m IS NULL
                  OR wind_direction_180m IS NULL
              )
        ) > 0

        OR COUNT(*) FILTER (
            WHERE sunshine_weather_id IS NOT NULL
              AND sunshine_duration_seconds IS NULL
        ) > 0

        THEN 'SOURCE ROWS PRESENT - NULL VALUES DETECTED'

        ELSE 'SOURCE ROW AND CHECKED VALUE COVERAGE COMPLETE'
    END AS analytical_data_coverage_status

FROM analytical_output;

-- SECTION 11: BEFORE/AFTER ROW COUNTS AND EXPECTED GRAIN
-- Structural expected counts are reported separately from
-- actual source-row counts. No test result is implied.
-- ============================================================

WITH raw_window_settings AS (
    SELECT
        current_setting('app.t2_execution_approved', true) AS approved_flag,
        current_setting('app.t2_window_start', true) AS raw_window_start,
        current_setting('app.t2_window_end', true) AS raw_window_end
),
parsed_window AS (
    SELECT
        approved_flag,
        CASE
            WHEN approved_flag = 'true'
             AND raw_window_start ~ '^[0-9]{4}-[0-9]{2}-[0-9]{2}[ T][0-9]{2}:[0-9]{2}(:[0-9]{2}(\.[0-9]+)?)?([+]00(:00)?|Z)$'
             AND pg_input_is_valid(raw_window_start, 'timestamp with time zone')
            THEN raw_window_start::timestamptz
            ELSE NULL::timestamptz
        END AS parsed_start,
        CASE
            WHEN approved_flag = 'true'
             AND raw_window_end ~ '^[0-9]{4}-[0-9]{2}-[0-9]{2}[ T][0-9]{2}:[0-9]{2}(:[0-9]{2}(\.[0-9]+)?)?([+]00(:00)?|Z)$'
             AND pg_input_is_valid(raw_window_end, 'timestamp with time zone')
            THEN raw_window_end::timestamptz
            ELSE NULL::timestamptz
        END AS parsed_end
    FROM raw_window_settings
),
params AS (
    SELECT
        CASE
            WHEN parsed_start IS NOT NULL
             AND parsed_end IS NOT NULL
             AND parsed_end > parsed_start
             AND parsed_start = date_trunc('hour', parsed_start AT TIME ZONE 'UTC') AT TIME ZONE 'UTC'
             AND parsed_end = date_trunc('hour', parsed_end AT TIME ZONE 'UTC') AT TIME ZONE 'UTC'
            THEN parsed_start
            ELSE NULL::timestamptz
        END AS window_start,
        CASE
            WHEN parsed_start IS NOT NULL
             AND parsed_end IS NOT NULL
             AND parsed_end > parsed_start
             AND parsed_start = date_trunc('hour', parsed_start AT TIME ZONE 'UTC') AT TIME ZONE 'UTC'
             AND parsed_end = date_trunc('hour', parsed_end AT TIME ZONE 'UTC') AT TIME ZONE 'UTC'
            THEN parsed_end
            ELSE NULL::timestamptz
        END AS window_end
    FROM parsed_window
),
window_state AS (
    SELECT
        CASE
            WHEN r.approved_flag IS DISTINCT FROM 'true'
                THEN 'NOT RUN - WINDOW NOT APPROVED'

            WHEN p.parsed_start IS NULL OR p.parsed_end IS NULL
                THEN 'NOT RUN - INVALID UTC WINDOW INPUT'

            WHEN p.parsed_end <= p.parsed_start
                THEN 'NOT RUN - INVALID WINDOW RANGE'

            WHEN p.parsed_start <>
                 date_trunc('hour', p.parsed_start AT TIME ZONE 'UTC')
                 AT TIME ZONE 'UTC'
              OR p.parsed_end <>
                 date_trunc('hour', p.parsed_end AT TIME ZONE 'UTC')
                 AT TIME ZONE 'UTC'
                THEN 'NOT RUN - WHOLE UTC HOURS REQUIRED'

            WHEN p.parsed_end - p.parsed_start < INTERVAL '1 hour'
                THEN 'NOT RUN - POSITIVE HOUR COUNT REQUIRED'

            ELSE 'VALID APPROVED UTC WINDOW'
        END AS status
    FROM raw_window_settings r
    CROSS JOIN parsed_window p
),
hours AS (
    SELECT gs.hour_start
    FROM params p
    CROSS JOIN LATERAL generate_series(
        p.window_start,
        p.window_end - INTERVAL '1 hour',
        INTERVAL '1 hour'
    ) AS gs(hour_start)
    WHERE p.window_start IS NOT NULL
      AND p.window_end IS NOT NULL
      AND p.window_end > p.window_start
      AND p.window_start = date_trunc('hour', p.window_start AT TIME ZONE 'UTC')
                                      AT TIME ZONE 'UTC'
      AND p.window_end = date_trunc('hour', p.window_end AT TIME ZONE 'UTC')
                                    AT TIME ZONE 'UTC'
),
counts AS (
    SELECT
        (SELECT COUNT(*) FROM hours) AS expected_hours,
        (SELECT COUNT(*) FROM locations) AS configured_city_count,
        (SELECT COUNT(*) FROM fuel_types) AS configured_fuel_count,
        9::bigint AS expected_fuel_count,
        3::bigint AS expected_city_count,
        (
            SELECT COUNT(*)
            FROM carbon_intensity ci
            JOIN data_sources ds ON ds.source_id = ci.source_id
            CROSS JOIN params p
            WHERE ds.source_name = 'carbon_intensity'
              AND p.window_start IS NOT NULL
              AND p.window_end IS NOT NULL
              AND ci.period_start < p.window_end
              AND ci.period_end > p.window_start
        ) AS carbon_raw_rows_in_window,
        (
            SELECT COUNT(*)
            FROM generation_mix gm
            JOIN data_sources ds ON ds.source_id = gm.source_id
            CROSS JOIN params p
            WHERE ds.source_name = 'carbon_intensity'
              AND p.window_start IS NOT NULL
              AND p.window_end IS NOT NULL
              AND gm.period_start < p.window_end
              AND gm.period_end > p.window_start
        ) AS generation_raw_rows_in_window,
        (
            SELECT COUNT(*)
            FROM weather_hourly wh
            JOIN data_sources ds ON ds.source_id = wh.source_id
            JOIN locations l ON l.location_id = wh.location_id
            CROSS JOIN params p
            WHERE ds.source_name = 'open_meteo'
              AND l.city IN ('London', 'Manchester', 'Edinburgh')
              AND p.window_start IS NOT NULL
              AND p.window_end IS NOT NULL
              AND wh.valid_at >= p.window_start
              AND wh.valid_at <= p.window_end
        ) AS weather_raw_rows_in_window
)
SELECT
    expected_hours,
    configured_city_count,
    configured_fuel_count,
    carbon_raw_rows_in_window,
    generation_raw_rows_in_window,
    weather_raw_rows_in_window,
    expected_hours AS expected_national_carbon_hour_rows,
    expected_hours * expected_fuel_count
        AS expected_hour_fuel_rows_for_nine_expected_fuels,
    (expected_hours + 1) * expected_city_count
        AS expected_weather_boundary_rows_for_three_expected_cities,
    expected_hours * expected_city_count
        AS expected_combined_carbon_weather_rows_for_three_expected_cities
FROM counts;


-- ============================================================
-- SECTION 12: GENERATION COMMON INTERVAL BOUNDARIES
--
-- Compare the clipped interval segments present for each expected
-- fuel within each UTC hour. Missing fuel intervals remain visible.
-- This check complements (does not replace) the overlap and coverage
-- checks in Section 6.
-- ============================================================

WITH raw_window_settings AS (
    SELECT
        current_setting('app.t2_execution_approved', true) AS approved_flag,
        current_setting('app.t2_window_start', true) AS raw_window_start,
        current_setting('app.t2_window_end', true) AS raw_window_end
), parsed_window AS (
    SELECT
        approved_flag,
        CASE
            WHEN approved_flag = 'true'
             AND raw_window_start ~ '^[0-9]{4}-[0-9]{2}-[0-9]{2}[ T][0-9]{2}:[0-9]{2}(:[0-9]{2}(\.[0-9]+)?)?([+]00(:00)?|Z)$'
             AND pg_input_is_valid(raw_window_start, 'timestamp with time zone')
            THEN raw_window_start::timestamptz
            ELSE NULL::timestamptz
        END AS parsed_start,
        CASE
            WHEN approved_flag = 'true'
             AND raw_window_end ~ '^[0-9]{4}-[0-9]{2}-[0-9]{2}[ T][0-9]{2}:[0-9]{2}(:[0-9]{2}(\.[0-9]+)?)?([+]00(:00)?|Z)$'
             AND pg_input_is_valid(raw_window_end, 'timestamp with time zone')
            THEN raw_window_end::timestamptz
            ELSE NULL::timestamptz
        END AS parsed_end
    FROM raw_window_settings
), params AS (
    SELECT
        CASE
            WHEN parsed_start IS NOT NULL
             AND parsed_end IS NOT NULL
             AND parsed_end > parsed_start
             AND parsed_start = date_trunc('hour', parsed_start AT TIME ZONE 'UTC') AT TIME ZONE 'UTC'
             AND parsed_end = date_trunc('hour', parsed_end AT TIME ZONE 'UTC') AT TIME ZONE 'UTC'
            THEN parsed_start
            ELSE NULL::timestamptz
        END AS window_start,
        CASE
            WHEN parsed_start IS NOT NULL
             AND parsed_end IS NOT NULL
             AND parsed_end > parsed_start
             AND parsed_start = date_trunc('hour', parsed_start AT TIME ZONE 'UTC') AT TIME ZONE 'UTC'
             AND parsed_end = date_trunc('hour', parsed_end AT TIME ZONE 'UTC') AT TIME ZONE 'UTC'
            THEN parsed_end
            ELSE NULL::timestamptz
        END AS window_end
    FROM parsed_window
),
hours AS (
    SELECT gs.hour_start
    FROM params p
    CROSS JOIN LATERAL generate_series(
        p.window_start,
        p.window_end - INTERVAL '1 hour',
        INTERVAL '1 hour'
    ) AS gs(hour_start)
    WHERE p.window_start IS NOT NULL
      AND p.window_end IS NOT NULL
      AND p.window_end > p.window_start
      AND p.window_start = date_trunc('hour', p.window_start AT TIME ZONE 'UTC')
                                      AT TIME ZONE 'UTC'
      AND p.window_end = date_trunc('hour', p.window_end AT TIME ZONE 'UTC')
                                    AT TIME ZONE 'UTC'
),
expected_fuels(fuel_code) AS (
    VALUES ('biomass'), ('coal'), ('imports'), ('gas'), ('nuclear'),
           ('other'), ('hydro'), ('solar'), ('wind')
),
source_rows AS (
    SELECT
        gm.generation_id,
        ft.fuel_code,
        gm.period_start,
        gm.period_end
    FROM generation_mix gm
    JOIN data_sources ds ON ds.source_id = gm.source_id
    JOIN fuel_types ft ON ft.fuel_id = gm.fuel_id
    CROSS JOIN params p
    WHERE ds.source_name = 'carbon_intensity'
      AND p.window_start IS NOT NULL
      AND p.window_end IS NOT NULL
      AND gm.period_start < p.window_end
      AND gm.period_end > p.window_start
),
clipped_intervals AS (
    SELECT
        h.hour_start,
        sr.fuel_code,
        GREATEST(sr.period_start, h.hour_start) AS clipped_start,
        LEAST(sr.period_end, h.hour_start + INTERVAL '1 hour') AS clipped_end
    FROM hours h
    JOIN source_rows sr
      ON sr.period_start < h.hour_start + INTERVAL '1 hour'
     AND sr.period_end > h.hour_start
),
fuel_hour_interval_sets AS (
    SELECT
        h.hour_start,
        ef.fuel_code,
        COUNT(DISTINCT (ci.clipped_start, ci.clipped_end))
            FILTER (WHERE ci.clipped_start IS NOT NULL) AS interval_count,
        COALESCE(
            ARRAY_AGG(
                DISTINCT (
                    ci.clipped_start::text || '/' || ci.clipped_end::text
                )
                ORDER BY (
                    ci.clipped_start::text || '/' || ci.clipped_end::text
                )
            ) FILTER (WHERE ci.clipped_start IS NOT NULL),
            ARRAY[]::text[]
        ) AS clipped_interval_segments
    FROM hours h
    CROSS JOIN expected_fuels ef
    LEFT JOIN clipped_intervals ci
      ON ci.hour_start = h.hour_start
     AND ci.fuel_code = ef.fuel_code
    GROUP BY h.hour_start, ef.fuel_code
),
hour_comparison AS (
    SELECT
        hour_start,
        COUNT(*) AS expected_fuel_count,
        COUNT(*) FILTER (WHERE interval_count = 0) AS fuels_with_no_intervals,
        COUNT(DISTINCT clipped_interval_segments) AS distinct_segment_sets,
        ARRAY_AGG(
            fuel_code || ':' || clipped_interval_segments::text
            ORDER BY fuel_code
        ) AS fuel_segment_sets
    FROM fuel_hour_interval_sets
    GROUP BY hour_start
)
SELECT
    hour_start AT TIME ZONE 'UTC' AS hour_start_utc,
    expected_fuel_count,
    fuels_with_no_intervals,
    distinct_segment_sets,
    fuel_segment_sets,
    CASE
        WHEN fuels_with_no_intervals > 0
            THEN 'MISSING FUEL INTERVAL SET'
        WHEN distinct_segment_sets = 1
            THEN 'COMMON INTERVAL SEGMENTS'
        ELSE 'INCONSISTENT FUEL INTERVAL SEGMENTS'
    END AS boundary_status
FROM hour_comparison
ORDER BY hour_start;


-- ============================================================

-- ============================================================
-- SYNTHETIC TEST SEPARATION (JORI REQUIREMENT)
-- Synthetic cases E01-E09 plus the missing-fuel regression case
-- must be maintained and executed in a separate standalone SQL file.
-- They are intentionally excluded from this live alignment-check file
-- so synthetic testing cannot depend on project tables or the live
-- database window, and this full alignment-check is not used as the
-- Synthetic Runtime test harness.
--
-- This file remains a preparation draft. Do not execute until explicit
-- Integration authorization, environment confirmation, and an approved
-- UTC window are provided.
-- ============================================================

-- SECTION 14: END OF ALIGNMENT-CHECK DRAFT
-- Read-only inspection only; no schema or stored-data modifications.
-- ROLLBACK closes the read-only transaction without persistence.
-- ============================================================

ROLLBACK;
