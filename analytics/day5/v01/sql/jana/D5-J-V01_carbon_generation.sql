-- D5-J J04 / V01 — National Carbon and fixed wind share context.
-- $1 start_utc, $2 end_utc: required finite timestamptz; bind explicit UTC instants.
-- UTC whole hours, [start,end), 1–48 hours. Invalid typed range yields no rows.
-- Grain/key: one row per expected national hour_utc (timestamptz).
-- Carbon paired series numeric gCO2/kWh; share_pct/sum_pct numeric percentage,
-- covered_minutes numeric; counts bigint; coverage numeric 0–100; flags boolean;
-- fuel_code and statuses text. Window summaries repeat and are nonadditive.
-- Carbon from T1/T2 §§4,10; duration weights and mix diagnostics from T1/T2 §§6,7,12.
-- Uses carbon_intensity, data_sources, generation_mix and fuel_types.
-- Fixed wind diagnostics: covered_minutes and summed_interval_minutes (numeric), has_gap,
-- has_overlap, has_nonstandard_source_duration and has_nonstandard_source_interval (boolean).
-- National diagnostics: expected/complete/unexpected fuel and signature counts (bigint),
-- unexpected_fuel_codes and missing_expected_fuel_reference_codes (text[]),
-- source_available and any_nonstandard_source_interval (boolean).
-- common_interval_segments is NULL with missing signatures, and otherwise reports equality.
-- common_interval_boundary_status is text and does not gate eligibility.
-- No City/Fuel parameter. Latest Forecast and Actual have independent eligibility.
-- v03 local synthetic evidence is scoped in 03_Validation. Metabase binding is pending.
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
           avg(actual_value) FILTER (WHERE slot_no IS NOT NULL) AS actual_avg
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
                THEN actual_avg END AS actual_gco2_kwh
    FROM carbon_classified
),
expected_fuels(fuel_code) AS (
    VALUES ('biomass'), ('coal'), ('imports'), ('gas'), ('nuclear'),
           ('other'), ('hydro'), ('solar'), ('wind')
),
generation_rows AS (
    SELECT g.period_start, g.period_end, g.percentage, f.fuel_code
    FROM generation_mix g
    JOIN data_sources d ON d.source_id = g.source_id
    JOIN fuel_types f ON f.fuel_id = g.fuel_id
    CROSS JOIN params p
    WHERE d.source_name = 'carbon_intensity'
      AND g.period_start < p.end_utc AND g.period_end > p.start_utc
),
generation_segments AS (
    SELECT h.hour_utc, g.fuel_code, g.percentage,
           g.period_end - g.period_start AS source_duration,
           g.period_start <> date_bin(INTERVAL '30 minutes', g.period_start,
                                      TIMESTAMPTZ '2000-01-01 00:00:00+00')
             OR g.period_end <> date_bin(INTERVAL '30 minutes', g.period_end,
                                        TIMESTAMPTZ '2000-01-01 00:00:00+00')
               AS off_half_hour_grid,
           tstzrange(greatest(g.period_start, h.hour_utc),
                     least(g.period_end, h.hour_utc + INTERVAL '1 hour'), '[)') AS segment
    FROM hours h
    JOIN generation_rows g
      ON g.period_start < h.hour_utc + INTERVAL '1 hour'
     AND g.period_end > h.hour_utc
),
fuel_intervals AS (
    SELECT hour_utc, fuel_code,
           bool_or(source_duration <> INTERVAL '30 minutes') AS has_nonstandard_source_duration,
           bool_or(source_duration <> INTERVAL '30 minutes' OR off_half_hour_grid)
               AS has_nonstandard_source_interval,
           range_agg(segment) AS covered_ranges,
           array_agg(DISTINCT segment ORDER BY segment) AS boundary_set,
           sum(extract(epoch FROM upper(segment) - lower(segment))) AS summed_seconds,
           sum(percentage * extract(epoch FROM upper(segment) - lower(segment))) AS weighted_seconds,
           count(percentage) = count(*) AS all_values_present
    FROM generation_segments
    GROUP BY hour_utc, fuel_code
),
fuel_coverage AS (
    SELECT h.hour_utc, e.fuel_code,
           coalesce(u.covered_seconds, 0) / 60 AS covered_minutes,
           coalesce(i.summed_seconds, 0) / 60 AS summed_interval_minutes,
           coalesce(u.covered_seconds, 0) < 3600 AS has_gap,
           coalesce(i.summed_seconds, 0) > coalesce(u.covered_seconds, 0) AS has_overlap,
           coalesce(i.boundary_set, ARRAY[]::tstzrange[]) AS boundary_set,
           coalesce(i.has_nonstandard_source_duration, false) AS has_nonstandard_source_duration,
           coalesce(i.has_nonstandard_source_interval, false) AS has_nonstandard_source_interval,
           CASE WHEN u.covered_seconds = 3600 AND i.summed_seconds = 3600
                     AND i.all_values_present
                THEN i.weighted_seconds END AS eligible_weighted_seconds
    FROM hours h
    CROSS JOIN expected_fuels e
    LEFT JOIN fuel_intervals i USING (hour_utc, fuel_code)
    LEFT JOIN LATERAL (
        SELECT sum(extract(epoch FROM upper(r.segment) - lower(r.segment))) AS covered_seconds
        FROM unnest(i.covered_ranges) AS r(segment)
    ) u ON TRUE
),
unknown_fuel_hours AS (
    SELECT i.hour_utc, count(*) AS unexpected_fuel_count,
           array_agg(i.fuel_code ORDER BY i.fuel_code) AS unexpected_fuel_codes
    FROM fuel_intervals i
    WHERE NOT EXISTS (SELECT 1 FROM expected_fuels e WHERE e.fuel_code = i.fuel_code)
    GROUP BY i.hour_utc
),
reference_checks AS (
    SELECT EXISTS (SELECT 1 FROM data_sources WHERE source_name = 'carbon_intensity')
               AS source_available,
           ARRAY(
               SELECT e.fuel_code FROM expected_fuels e
               WHERE NOT EXISTS (SELECT 1 FROM fuel_types f WHERE f.fuel_code = e.fuel_code)
               ORDER BY e.fuel_code
           ) AS missing_expected_fuel_reference_codes
),
mix_checks AS (
    SELECT c.hour_utc, count(*) AS expected_fuel_count,
           count(c.eligible_weighted_seconds) AS complete_fuel_count,
           sum(c.eligible_weighted_seconds) AS mix_weighted_seconds,
           count(DISTINCT c.boundary_set) AS distinct_interval_segment_sets,
           count(*) FILTER (WHERE cardinality(c.boundary_set) = 0) AS fuels_with_no_intervals,
           bool_or(c.has_nonstandard_source_interval) AS any_nonstandard_source_interval
    FROM fuel_coverage c
    GROUP BY c.hour_utc
),
mix_quality AS (
    SELECT m.*, coalesce(u.unexpected_fuel_count, 0) AS unexpected_fuel_count,
           coalesce(u.unexpected_fuel_codes, ARRAY[]::text[]) AS unexpected_fuel_codes,
           m.complete_fuel_count = m.expected_fuel_count AND u.hour_utc IS NULL AS fuel_set_complete
    FROM mix_checks m
    LEFT JOIN unknown_fuel_hours u USING (hour_utc)
),
generation_hour_fuel AS (
    SELECT c.hour_utc, c.fuel_code,
           CASE WHEN m.fuel_set_complete THEN c.eligible_weighted_seconds / 3600 END AS share_pct,
           c.covered_minutes, c.eligible_weighted_seconds IS NOT NULL AS complete_hour,
           m.fuel_set_complete, m.unexpected_fuel_count > 0 AS has_unknown_fuel,
           CASE WHEN m.fuels_with_no_intervals = 0 THEN m.distinct_interval_segment_sets = 1 END
               AS common_interval_segments,
           CASE WHEN m.fuel_set_complete THEN m.mix_weighted_seconds / 3600 END AS sum_pct,
           -- Compare before dividing to preserve the strict threshold exactly.
           CASE WHEN m.fuel_set_complete THEN abs(m.mix_weighted_seconds - 360000) > 3600 END
               AS sum_warning,
           c.has_nonstandard_source_duration, c.summed_interval_minutes, c.has_gap, c.has_overlap,
           c.has_nonstandard_source_interval, m.any_nonstandard_source_interval,
           m.expected_fuel_count, m.complete_fuel_count, m.unexpected_fuel_count,
           m.unexpected_fuel_codes, m.fuels_with_no_intervals, m.distinct_interval_segment_sets,
           CASE WHEN m.fuels_with_no_intervals > 0 THEN 'MISSING FUEL INTERVAL SET'
                WHEN m.distinct_interval_segment_sets = 1 THEN 'COMMON INTERVAL SEGMENTS'
                ELSE 'INCONSISTENT FUEL INTERVAL SEGMENTS' END AS common_interval_boundary_status,
           r.source_available, r.missing_expected_fuel_reference_codes
    FROM fuel_coverage c
    JOIN mix_quality m USING (hour_utc)
    CROSS JOIN reference_checks r
),
paired_hours AS (
    SELECT g.*,
           CASE WHEN g.share_pct IS NOT NULL THEN c.actual_gco2_kwh END AS paired_actual_gco2_kwh,
           CASE WHEN g.share_pct IS NOT NULL THEN c.forecast_gco2_kwh END
               AS paired_latest_forecast_gco2_kwh
    FROM carbon_hour c
    JOIN generation_hour_fuel g ON g.hour_utc = c.hour_utc AND g.fuel_code = 'wind'
),
pair_counts AS (
    SELECT p.*,
           count(*) OVER () AS expected_hours,
           count(paired_actual_gco2_kwh) OVER () AS actual_pair_count,
           count(paired_latest_forecast_gco2_kwh) OVER () AS forecast_pair_count
    FROM paired_hours p
)
SELECT p.*,
       paired_actual_gco2_kwh IS NOT NULL AS actual_pair_eligible,
       paired_latest_forecast_gco2_kwh IS NOT NULL AS forecast_pair_eligible,
       100.0 * actual_pair_count / NULLIF(expected_hours, 0) AS actual_pair_coverage_pct,
       100.0 * forecast_pair_count / NULLIF(expected_hours, 0) AS forecast_pair_coverage_pct,
       CASE WHEN actual_pair_count = 0 THEN 'NO_DATA'
            WHEN actual_pair_count < expected_hours THEN 'INSUFFICIENT_COVERAGE'
            ELSE 'COMPLETE_COVERAGE' END AS actual_pair_status,
       CASE WHEN forecast_pair_count = 0 THEN 'NO_DATA'
            WHEN forecast_pair_count < expected_hours THEN 'INSUFFICIENT_COVERAGE'
            ELSE 'COMPLETE_COVERAGE' END AS forecast_pair_status,
       CASE WHEN actual_pair_count = 0 THEN 'NO_ELIGIBLE_PAIRS'
            WHEN actual_pair_count = 1 THEN 'SINGLE_PAIR_NO_RELIABLE_CONCLUSION'
            ELSE 'DESCRIPTIVE_ONLY' END AS actual_pair_interpretation,
       CASE WHEN forecast_pair_count = 0 THEN 'NO_ELIGIBLE_PAIRS'
            WHEN forecast_pair_count = 1 THEN 'SINGLE_PAIR_NO_RELIABLE_CONCLUSION'
            ELSE 'DESCRIPTIVE_ONLY' END AS forecast_pair_interpretation
FROM pair_counts p
ORDER BY hour_utc;
