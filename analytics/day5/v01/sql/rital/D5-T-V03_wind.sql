-- D5-T / V03 — Wind Speed & Direction
-- Output grain: one row per UTC hour x expected city.
-- Metabase variables: start_utc (required DateTime), end_utc (required DateTime),
-- city (optional Text). Supply offset-aware UTC values; range is [start_utc,end_utc).
-- Wind values are instantaneous model-forecast values at valid_at = H, not hourly averages.
-- Direction is returned as raw degrees; do not average angles arithmetically.
-- Physical relations are in public; every base relation is public-qualified.
-- Display window is bounded to at most 48 hours by the shared contract.
-- weather_id is retained for separate central lineage tracing, not chart aggregation.
-- last_collected_at is a row timestamp, not proof of latest successful observation.
-- Read-only SELECT. No writes, API calls, or persistent objects.

WITH
params_raw AS (
    SELECT
        CAST({{start_utc}} AS timestamptz) AS start_utc,
        CAST({{end_utc}} AS timestamptz) AS end_utc
),
params AS (
    SELECT start_utc, end_utc
    FROM params_raw
    WHERE start_utc IS NOT NULL
      AND end_utc IS NOT NULL
      AND end_utc > start_utc
      AND end_utc <= start_utc + INTERVAL '48 hours'
      AND start_utc = date_trunc('hour', start_utc AT TIME ZONE 'UTC') AT TIME ZONE 'UTC'
      AND end_utc = date_trunc('hour', end_utc AT TIME ZONE 'UTC') AT TIME ZONE 'UTC'
),
hours AS (
    SELECT gs.hour_start
    FROM params p
    CROSS JOIN LATERAL generate_series(
        p.start_utc,
        p.end_utc - INTERVAL '1 hour',
        INTERVAL '1 hour'
    ) AS gs(hour_start)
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
        wh.last_collected_at
    FROM public.weather_hourly wh
    JOIN public.data_sources ds
      ON ds.source_id = wh.source_id
     AND ds.source_name = 'open_meteo'
    JOIN public.locations loc
      ON loc.location_id = wh.location_id
)
SELECT
    h.hour_start AS hour_utc,
    ec.city,
    w.valid_at AS wind_valid_at_utc,
    w.weather_id AS wind_weather_id,
    w.wind_speed_80m AS wind80_kmh,
    w.wind_direction_80m AS direction80_deg,
    w.wind_speed_180m AS wind180_kmh,
    w.wind_direction_180m AS direction180_deg,
    w.last_collected_at AS weather_row_last_collected_at_utc,
    CASE
        WHEN w.weather_id IS NULL THEN 'MISSING WIND H ROW'
        ELSE 'WIND H ROW FOUND'
    END AS wind_row_status,
    CASE
        WHEN w.weather_id IS NULL THEN 'NO WIND ROW'
        WHEN w.wind_speed_80m IS NULL THEN 'WIND 80M SPEED NULL'
        ELSE 'WIND 80M SPEED PRESENT'
    END AS wind80_status,
    CASE
        WHEN w.weather_id IS NULL THEN 'NO WIND ROW'
        WHEN w.wind_direction_80m IS NULL THEN 'WIND 80M DIRECTION NULL'
        ELSE 'WIND 80M DIRECTION PRESENT'
    END AS direction80_status,
    CASE
        WHEN w.weather_id IS NULL THEN 'NO WIND ROW'
        WHEN w.wind_speed_180m IS NULL THEN 'WIND 180M SPEED NULL'
        ELSE 'WIND 180M SPEED PRESENT'
    END AS wind180_status,
    CASE
        WHEN w.weather_id IS NULL THEN 'NO WIND ROW'
        WHEN w.wind_direction_180m IS NULL THEN 'WIND 180M DIRECTION NULL'
        ELSE 'WIND 180M DIRECTION PRESENT'
    END AS direction180_status
FROM hours h
CROSS JOIN expected_cities ec
LEFT JOIN public.locations l
  ON l.city = ec.city
LEFT JOIN weather_source w
  ON w.location_id = l.location_id
 AND w.valid_at = h.hour_start
WHERE 1 = 1
[[AND ec.city = {{city}}]]
ORDER BY h.hour_start, ec.city;
