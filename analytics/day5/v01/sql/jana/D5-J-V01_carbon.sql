-- D5-J J01 / V01 — GB national Carbon, latest stored Forecast and published Actual estimate.
-- $1 start_utc, $2 end_utc: required finite timestamptz; bind explicit UTC instants.
-- UTC whole hours, [start,end), 1–48 hours. Invalid typed range yields no rows.
-- Grain/key: one row per expected national hour_utc (timestamptz).
-- Metrics numeric gCO2/kWh; counts integer/bigint; *_pct numeric 0–100.
-- Status text; usable contribution arrays bigint[], ordered by half-hour slot.
-- Source: carbon_intensity via data_sources.source_name; T1/T2 §§4,10.
-- See 03_Validation for local PostgreSQL evidence. Metabase binding is pending.
WITH bound_params AS (
    SELECT $1::timestamptz AS start_utc, $2::timestamptz AS end_utc
),
params AS (
    SELECT start_utc, end_utc
    FROM bound_params
    WHERE isfinite(start_utc) AND isfinite(end_utc)
      AND start_utc = date_trunc('hour', start_utc, 'UTC')
      AND end_utc = date_trunc('hour', end_utc, 'UTC')
      AND end_utc > start_utc
      AND end_utc - start_utc <= INTERVAL '48 hours'
),
hours AS (
    SELECT h.hour_utc
    FROM params p
    CROSS JOIN LATERAL generate_series(
        p.start_utc, p.end_utc - INTERVAL '1 hour', INTERVAL '1 hour'
    ) AS h(hour_utc)
),
carbon_rows AS (
    SELECT c.intensity_id, c.period_start, c.period_end, c.forecast_value, c.actual_value
    FROM carbon_intensity c
    JOIN data_sources d ON d.source_id = c.source_id
    CROSS JOIN params p
    WHERE d.source_name = 'carbon_intensity'
      AND c.period_start < p.end_utc AND c.period_end > p.start_utc
),
carbon_slots AS (
    SELECT h.hour_utc, c.intensity_id, c.forecast_value, c.actual_value,
           CASE
               WHEN c.period_start = h.hour_utc
                AND c.period_end = h.hour_utc + INTERVAL '30 minutes' THEN 1
               WHEN c.period_start = h.hour_utc + INTERVAL '30 minutes'
                AND c.period_end = h.hour_utc + INTERVAL '1 hour' THEN 2
           END AS slot_no
    FROM hours h
    LEFT JOIN carbon_rows c
      ON c.period_start < h.hour_utc + INTERVAL '1 hour'
     AND c.period_end > h.hour_utc
),
carbon_checks AS (
    SELECT hour_utc,
           count(*) FILTER (WHERE slot_no = 1) AS first_slot_rows,
           count(*) FILTER (WHERE slot_no = 2) AS second_slot_rows,
           count(intensity_id) FILTER (WHERE slot_no IS NULL) AS unexpected_rows,
           count(forecast_value) FILTER (WHERE slot_no IS NOT NULL) AS forecast_nonnull,
           count(actual_value) FILTER (WHERE slot_no IS NOT NULL) AS actual_nonnull,
           avg(forecast_value) FILTER (WHERE slot_no IS NOT NULL) AS forecast_avg,
           avg(actual_value) FILTER (WHERE slot_no IS NOT NULL) AS actual_avg,
           array_agg(intensity_id ORDER BY slot_no) FILTER
               (WHERE slot_no IS NOT NULL AND forecast_value IS NOT NULL) AS forecast_ids,
           array_agg(intensity_id ORDER BY slot_no) FILTER
               (WHERE slot_no IS NOT NULL AND actual_value IS NOT NULL) AS actual_ids
    FROM carbon_slots
    GROUP BY hour_utc
),
carbon_classified AS (
    SELECT *,
           (first_slot_rows > 0)::int + (second_slot_rows > 0)::int AS stored_slots,
           unexpected_rows = 0 AND first_slot_rows <= 1 AND second_slot_rows <= 1
               AS slots_unambiguous
    FROM carbon_checks
),
carbon_hour AS (
    SELECT hour_utc,
           CASE WHEN slots_unambiguous AND forecast_nonnull = 2
                THEN forecast_avg END AS forecast_gco2_kwh,
           CASE WHEN slots_unambiguous AND actual_nonnull = 2
                THEN actual_avg END AS actual_gco2_kwh,
           2 AS expected_slots,
           stored_slots,
           CASE WHEN slots_unambiguous THEN forecast_nonnull ELSE 0 END AS forecast_usable_slots,
           CASE WHEN slots_unambiguous THEN actual_nonnull ELSE 0 END AS actual_usable_slots,
           unexpected_rows,
           CASE WHEN NOT slots_unambiguous THEN 'INVALID_INTERVAL_STRUCTURE'
                WHEN stored_slots = 0 THEN 'NO_EXACT_SLOTS'
                WHEN stored_slots = 1 THEN 'MISSING_HALF_HOUR'
                ELSE 'EXACT_SLOT_PAIR' END AS interval_status,
           CASE WHEN slots_unambiguous THEN forecast_ids END AS forecast_usable_intensity_ids,
           CASE WHEN slots_unambiguous THEN actual_ids END AS actual_usable_intensity_ids
    FROM carbon_classified
)
SELECT ch.*,
       /* Physical row presence is common to the two nullable metric fields. */
       expected_slots - stored_slots AS missing_slots,
       stored_slots - forecast_usable_slots AS forecast_stored_unusable_slots,
       stored_slots - actual_usable_slots AS actual_stored_unusable_slots,
       expected_slots - forecast_usable_slots AS forecast_unusable_or_missing_slots,
       expected_slots - actual_usable_slots AS actual_unusable_or_missing_slots,
       100.0 * stored_slots / NULLIF(expected_slots, 0) AS stored_coverage_pct,
       100.0 * forecast_usable_slots / NULLIF(expected_slots, 0) AS forecast_coverage_pct,
       100.0 * actual_usable_slots / NULLIF(expected_slots, 0) AS actual_coverage_pct,
       'LATEST_STORED_FORECAST'::text AS forecast_basis
FROM carbon_hour ch
ORDER BY hour_utc;
