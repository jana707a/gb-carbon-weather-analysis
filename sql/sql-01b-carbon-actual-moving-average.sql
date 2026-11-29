-- SQL-01B: national Carbon Actual trailing three-hour mean, in gCO2/kWh.
-- Execute inside an authorized READ ONLY transaction. SET LOCAL
-- app.sql01b_execution_approved = 'true' and app.sql01b_window_start/end
-- to explicit whole-hour UTC values such as '2030-01-02T22:00Z'.
-- The display range is [start, end). Calculate before applying that range.
WITH settings AS (
    SELECT
        current_setting('app.sql01b_execution_approved', true) AS approved,
        current_setting('app.sql01b_window_start', true) AS raw_start,
        current_setting('app.sql01b_window_end', true) AS raw_end
),
parsed AS (
    SELECT
        CASE
            WHEN approved = 'true'
             AND raw_start ~ '^[0-9]{4}-[0-9]{2}-[0-9]{2}[ T][0-9]{2}:00(:00)?(Z|\+00:00)$'
             AND pg_input_is_valid(raw_start, 'timestamp with time zone')
            THEN raw_start::timestamptz
        END AS window_start,
        CASE
            WHEN approved = 'true'
             AND raw_end ~ '^[0-9]{4}-[0-9]{2}-[0-9]{2}[ T][0-9]{2}:00(:00)?(Z|\+00:00)$'
             AND pg_input_is_valid(raw_end, 'timestamp with time zone')
            THEN raw_end::timestamptz
        END AS window_end
    FROM settings
),
params AS (
    SELECT window_start, window_end
    FROM parsed
    WHERE window_end > window_start
),
hours AS (
    SELECT p.window_start, h.hour_start
    FROM params p
    CROSS JOIN LATERAL generate_series(
        p.window_start - INTERVAL '2 hours',
        p.window_end - INTERVAL '1 hour',
        INTERVAL '1 hour'
    ) AS h(hour_start)
),
national_rows AS (
    SELECT c.intensity_id, c.period_start, c.period_end, c.actual_value
    FROM carbon_intensity c
    JOIN data_sources d ON d.source_id = c.source_id
    CROSS JOIN params p
    WHERE d.source_name = 'carbon_intensity'
      AND c.period_start < p.window_end
      AND c.period_end > p.window_start - INTERVAL '2 hours'
),
hourly AS (
    SELECT
        h.window_start,
        h.hour_start,
        CASE
            -- As in T2, two exact half-hours are required, and any additional
            -- row intersecting this hour invalidates its structural completeness.
            WHEN COUNT(c.intensity_id) = 2
             AND COUNT(c.actual_value) FILTER (WHERE
                c.period_start = h.hour_start AND c.period_end = h.hour_start + INTERVAL '30 minutes'
             ) = 1
             AND COUNT(c.actual_value) FILTER (WHERE
                c.period_start = h.hour_start + INTERVAL '30 minutes'
                AND c.period_end = h.hour_start + INTERVAL '1 hour'
             ) = 1
            THEN AVG(c.actual_value)
        END AS hourly_actual
    FROM hours h
    LEFT JOIN national_rows c
      ON c.period_start < h.hour_start + INTERVAL '1 hour'
     AND c.period_end > h.hour_start
    GROUP BY h.window_start, h.hour_start
),
windowed_actual AS (
    SELECT
        window_start,
        hour_start,
        hourly_actual,
        COUNT(hourly_actual) OVER three_hours AS complete_hours_in_window,
        AVG(hourly_actual) OVER three_hours AS window_actual
    FROM hourly
    WINDOW three_hours AS (ORDER BY hour_start ROWS BETWEEN 2 PRECEDING AND CURRENT ROW)
)
SELECT
    hour_start AT TIME ZONE 'UTC' AS hour_start_utc,
    hourly_actual,
    complete_hours_in_window,
    CASE WHEN complete_hours_in_window = 3 THEN window_actual END AS actual_moving_average_3h
FROM windowed_actual
WHERE hour_start >= window_start
ORDER BY hour_start;
