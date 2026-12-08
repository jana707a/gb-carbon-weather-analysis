-- D5-J J03 / V01 — GB national Carbon Actual trailing mean.
-- $1 start_utc, $2 end_utc: required finite timestamptz; bind explicit UTC instants.
-- UTC whole hours, [start,end), 1–48 hours. Invalid typed range yields no rows.
-- Grain/key: one row per display hour_utc (timestamptz).
-- hourly_actual and actual_moving_average_3h numeric gCO2/kWh;
-- complete_hours_in_window bigint (0–3).
-- Source: accepted SQL-01B; national carbon_intensity via named data_sources lookup.
-- Two hours of input lookback; protected session settings stay with the original.
-- See 03_Validation for local PostgreSQL evidence. Metabase binding is pending.
WITH bound_params AS (
    SELECT $1::timestamptz AS start_utc, $2::timestamptz AS end_utc
),
params AS (
    SELECT start_utc AS window_start, end_utc AS window_end
    FROM bound_params
    WHERE isfinite(start_utc) AND isfinite(end_utc)
      AND start_utc = date_trunc('hour', start_utc, 'UTC')
      AND end_utc = date_trunc('hour', end_utc, 'UTC')
      AND end_utc > start_utc
      AND end_utc - start_utc <= INTERVAL '48 hours'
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
    hour_start AS hour_utc,
    hourly_actual,
    complete_hours_in_window,
    CASE WHEN complete_hours_in_window = 3 THEN window_actual END AS actual_moving_average_3h
FROM windowed_actual
WHERE hour_start >= window_start
ORDER BY hour_start;
