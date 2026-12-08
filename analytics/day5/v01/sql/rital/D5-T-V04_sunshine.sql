-- D5-T / V04 — Sunshine Duration
-- Output grain: one row per UTC hour x expected city.
-- Metabase variables: start_utc (required DateTime), end_utc (required DateTime),
-- city (optional Text). Supply offset-aware UTC values; visible range is [start_utc,end_utc).
-- For output hour H, read sunshine_duration_seconds from the weather row valid_at = H+1.
-- The H+1 boundary row is joined before the visible output range is applied, so the final
-- visible hour can use a row exactly at end_utc. Zero is valid; NULL/missing stays NULL.
-- Physical relations are in public; every base relation is public-qualified.
-- Display window is bounded to at most 48 hours by the shared contract.
-- sunshine_weather_id is retained for separate central lineage tracing, not chart aggregation.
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
        wh.sunshine_duration_seconds,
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
    h.hour_start + INTERVAL '1 hour' AS sunshine_for_hour_utc,
    s.valid_at AS sunshine_valid_at_utc,
    s.weather_id AS sunshine_weather_id,
    s.sunshine_duration_seconds AS sunshine_seconds,
    s.last_collected_at AS sunshine_row_last_collected_at_utc,
    CASE
        WHEN s.weather_id IS NULL THEN 'MISSING SUNSHINE H+1 ROW'
        WHEN s.sunshine_duration_seconds IS NULL THEN 'SUNSHINE VALUE NULL'
        ELSE 'SUNSHINE VALUE PRESENT'
    END AS sunshine_status,
    CASE
        WHEN s.weather_id IS NULL THEN 'MISSING H+1 ROW'
        WHEN s.sunshine_duration_seconds IS NULL THEN 'NULL VALUE'
        WHEN s.sunshine_duration_seconds = 0 THEN 'VALID ZERO'
        ELSE 'NONZERO VALUE'
    END AS sunshine_value_status
FROM hours h
CROSS JOIN expected_cities ec
LEFT JOIN public.locations l
  ON l.city = ec.city
LEFT JOIN weather_source s
  ON s.location_id = l.location_id
 AND s.valid_at = h.hour_start + INTERVAL '1 hour'
WHERE 1 = 1
[[AND ec.city = {{city}}]]
ORDER BY h.hour_start, ec.city;
