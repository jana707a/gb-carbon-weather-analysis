-- D5-R / R01 / V02 — Generation Mix Analytics
-- Revision: v04 — Jana review follow-up: national diagnostics and union coverage (2026-12-02)
-- Source: Day5_Shared_Data_Contract_v01.md sections 1, 3, 5, 6
-- Alignment references:
--   Delivery_Day4_Rital_T2_Jori_Reconciled.md sections 3, 6, 7, 12.
--   Pasted text (20261127-112153).txt, Section 12 — Common Interval Boundaries.
--   2026-12-02 joint Retal/Jori interpretation for exact coverage, diagnostic-only
--   common boundaries, nonstandard warnings, and exact nine-code fuel-set validation.
-- Read-only query. No persistent objects are created or modified.
--
-- Metabase variables (configure as Date/Time; UTC values):
--   {{start_utc}}  required, inclusive, whole-hour UTC boundary
--   {{end_utc}}    required, exclusive, whole-hour UTC boundary
--   {{fuel_type}}  optional Text/category variable; applied only in final SELECT
--
-- The accepted source-name convention in prior project references/samples is
-- data_sources.source_name = 'carbon_intensity'. If the approved merged source
-- mapping uses a different unique name, Integration must map that one value.
--
-- This query deliberately withholds share_pct unless:
--   * each expected fuel has exact continuous 60-minute timestamp coverage and
--     an exact INTERVAL duration of one hour;
--   * no gap or overlap exists within each fuel's clipped intervals;
--   * the exact expected nine-fuel set is present, with no additional fuel codes.
-- Common interval boundaries across fuels are diagnostic only, not a rejection gate.
-- Nonstandard source intervals are flagged but may qualify when coverage is exact.
-- Original percentages are preserved; no normalization is performed.

WITH
params AS (
    SELECT
        {{start_utc}}::timestamptz AS start_utc,
        {{end_utc}}::timestamptz   AS end_utc
),
valid_params AS (
    SELECT *
    FROM params
    WHERE start_utc < end_utc
      AND start_utc = date_trunc('hour', start_utc, 'UTC')
      AND end_utc = date_trunc('hour', end_utc, 'UTC')
      AND end_utc <= start_utc + INTERVAL '48 hours'
),
expected_fuels(fuel_code) AS (
    VALUES
        ('biomass'::text),
        ('coal'::text),
        ('imports'::text),
        ('gas'::text),
        ('nuclear'::text),
        ('other'::text),
        ('hydro'::text),
        ('solar'::text),
        ('wind'::text)
),
fuel_reference AS (
    SELECT
        ef.fuel_code,
        ft.fuel_id,
        (ft.fuel_id IS NOT NULL) AS fuel_reference_present
    FROM expected_fuels ef
    LEFT JOIN fuel_types ft
      ON ft.fuel_code = ef.fuel_code
),
source_reference AS (
    SELECT
        COUNT(*)::integer AS matching_source_count,
        CASE
            WHEN COUNT(*) = 1 THEN (ARRAY_AGG(source_id))[1]
            ELSE NULL
        END AS source_id
    FROM data_sources
    WHERE source_name = 'carbon_intensity'
),
hour_grid AS (
    -- Generate the wall-clock hour spine in UTC explicitly, independent
    -- of the PostgreSQL session TimeZone and daylight-saving transitions.
    SELECT series.hour_utc_wall AT TIME ZONE 'UTC' AS hour_utc
    FROM valid_params vp
    CROSS JOIN LATERAL generate_series(
        vp.start_utc AT TIME ZONE 'UTC',
        (vp.end_utc - INTERVAL '1 hour') AT TIME ZONE 'UTC',
        INTERVAL '1 hour'
    ) AS series(hour_utc_wall)
),
hour_fuel_grid AS (
    SELECT
        h.hour_utc,
        h.hour_utc + INTERVAL '1 hour' AS hour_end_utc,
        fr.fuel_code,
        fr.fuel_id,
        fr.fuel_reference_present
    FROM hour_grid h
    CROSS JOIN fuel_reference fr
),
source_intervals AS (
    SELECT
        g.hour_utc,
        g.hour_end_utc,
        g.fuel_code,
        gm.generation_id,
        gm.period_start,
        gm.period_end,
        gm.percentage::numeric AS percentage,
        GREATEST(gm.period_start, g.hour_utc) AS clipped_start,
        LEAST(gm.period_end, g.hour_end_utc) AS clipped_end
    FROM hour_fuel_grid g
    CROSS JOIN source_reference sr
    JOIN generation_mix gm
      ON gm.source_id = sr.source_id
     AND gm.fuel_id = g.fuel_id
     AND gm.period_start < g.hour_end_utc
     AND gm.period_end > g.hour_utc
    WHERE sr.matching_source_count = 1
      AND g.fuel_reference_present
      AND gm.generation_id IS NOT NULL
      AND gm.period_start IS NOT NULL
      AND gm.period_end IS NOT NULL
      AND gm.period_end > gm.period_start
),
ordered_intervals AS (
    SELECT
        si.*,
        EXTRACT(EPOCH FROM (si.clipped_end - si.clipped_start))
            AS clipped_seconds,
        MAX(si.clipped_end) OVER (
            PARTITION BY si.hour_utc, si.fuel_code
            ORDER BY si.clipped_start, si.clipped_end, si.generation_id
            ROWS BETWEEN UNBOUNDED PRECEDING AND 1 PRECEDING
        ) AS previous_max_clipped_end
    FROM source_intervals si
    WHERE si.clipped_end > si.clipped_start
),
fuel_hour_stats AS (
    SELECT
        g.hour_utc,
        g.hour_end_utc,
        g.fuel_code,
        g.fuel_reference_present,
        COUNT(oi.generation_id)::integer AS interval_count,
        COALESCE(SUM(oi.clipped_seconds), 0)::numeric / 60.0
            AS summed_interval_minutes,
        COALESCE(
            SUM(oi.clipped_end - oi.clipped_start),
            INTERVAL '0 seconds'
        ) AS summed_interval_duration,
        range_agg(
            tstzrange(oi.clipped_start, oi.clipped_end, '[)')
        ) FILTER (WHERE oi.generation_id IS NOT NULL) AS covered_ranges,
        COALESCE(
            BOOL_OR(oi.previous_max_clipped_end > oi.clipped_start),
            FALSE
        ) AS has_overlap,
        COALESCE(
            BOOL_OR(oi.previous_max_clipped_end < oi.clipped_start),
            FALSE
        ) AS has_internal_gap,
        COALESCE(MIN(oi.clipped_start) = g.hour_utc, FALSE)
            AS coverage_starts_at_hour,
        COALESCE(MAX(oi.clipped_end) = g.hour_end_utc, FALSE)
            AS coverage_ends_at_hour,
        COUNT(*) FILTER (
            WHERE oi.generation_id IS NOT NULL
              AND oi.percentage IS NULL
        )::integer AS null_percentage_count,
        COALESCE(
            BOOL_OR(
                NOT (
                    (
                        oi.period_start = oi.hour_utc
                        AND oi.period_end = oi.hour_utc + INTERVAL '30 minutes'
                    )
                    OR
                    (
                        oi.period_start = oi.hour_utc + INTERVAL '30 minutes'
                        AND oi.period_end = oi.hour_end_utc
                    )
                )
            ) FILTER (WHERE oi.generation_id IS NOT NULL),
            FALSE
        ) AS nonstandard_interval_flag,
        ARRAY_AGG(
            DISTINCT tstzrange(oi.clipped_start, oi.clipped_end, '[)')
            ORDER BY tstzrange(oi.clipped_start, oi.clipped_end, '[)')
        ) FILTER (WHERE oi.generation_id IS NOT NULL) AS interval_signature,
        SUM(oi.percentage * oi.clipped_seconds)
            FILTER (
                WHERE oi.generation_id IS NOT NULL
                  AND oi.percentage IS NOT NULL
            ) AS weighted_numerator_seconds
    FROM hour_fuel_grid g
    LEFT JOIN ordered_intervals oi
      ON oi.hour_utc = g.hour_utc
     AND oi.fuel_code = g.fuel_code
    GROUP BY
        g.hour_utc,
        g.hour_end_utc,
        g.fuel_code,
        g.fuel_reference_present
),
fuel_hour_coverage AS (
    -- range_agg produces the exact union of the clipped timestamp ranges.
    -- Unnest and sum its disjoint components in a scalar lateral aggregate:
    -- no fact-row join fanout is introduced.
    SELECT
        fhs.*,
        COALESCE(union_coverage.covered_seconds, 0::numeric) / 60.0
            AS covered_minutes
    FROM fuel_hour_stats fhs
    CROSS JOIN LATERAL (
        SELECT
            COALESCE(
                SUM(
                    EXTRACT(
                        EPOCH FROM (
                            upper(covered_range) - lower(covered_range)
                        )
                    )
                ),
                0::numeric
            ) AS covered_seconds
        FROM unnest(
            COALESCE(fhs.covered_ranges, '{}'::tstzmultirange)
        ) AS union_parts(covered_range)
    ) union_coverage
),
fuel_hour_quality AS (
    SELECT
        fhs.*,
        (
            NOT fhs.coverage_starts_at_hour
            OR NOT fhs.coverage_ends_at_hour
            OR fhs.has_internal_gap
        ) AS has_gap,
        (
            fhs.fuel_reference_present
            AND fhs.interval_count > 0
            AND fhs.coverage_starts_at_hour
            AND fhs.coverage_ends_at_hour
            AND fhs.summed_interval_duration = INTERVAL '1 hour'
            AND NOT fhs.has_internal_gap
            AND NOT fhs.has_overlap
            AND fhs.null_percentage_count = 0
            AND fhs.weighted_numerator_seconds IS NOT NULL
        ) AS complete_hour
    FROM fuel_hour_coverage fhs
),
unexpected_fuel_keys AS (
    SELECT DISTINCT
        h.hour_utc,
        COALESCE(
            ft.fuel_code,
            'UNKNOWN_FUEL_ID:' || COALESCE(gm.fuel_id::text, 'NULL')
        ) AS unexpected_fuel_code
    FROM hour_grid h
    CROSS JOIN source_reference sr
    JOIN generation_mix gm
      ON gm.source_id = sr.source_id
     AND gm.period_start < h.hour_utc + INTERVAL '1 hour'
     AND gm.period_end > h.hour_utc
    LEFT JOIN fuel_types ft
      ON ft.fuel_id = gm.fuel_id
    WHERE sr.matching_source_count = 1
      AND gm.generation_id IS NOT NULL
      AND gm.period_start IS NOT NULL
      AND gm.period_end IS NOT NULL
      AND gm.period_end > gm.period_start
      AND (
          ft.fuel_code IS NULL
          OR NOT EXISTS (
              SELECT 1
              FROM expected_fuels ef
              WHERE ef.fuel_code = ft.fuel_code
          )
      )
),
unexpected_fuels_by_hour AS (
    SELECT
        hour_utc,
        COUNT(*)::integer AS unexpected_fuel_count,
        ARRAY_AGG(unexpected_fuel_code ORDER BY unexpected_fuel_code)
            AS unexpected_fuel_codes
    FROM unexpected_fuel_keys
    GROUP BY hour_utc
),
hour_mix_base AS (
    SELECT
        hour_utc,
        COUNT(*)::integer AS expected_fuel_count,
        COUNT(*) FILTER (WHERE fuel_reference_present)::integer
            AS referenced_fuel_count,
        COUNT(*) FILTER (WHERE complete_hour)::integer
            AS complete_fuel_count,
        COUNT(interval_signature)::integer AS signature_fuel_count,
        COUNT(
            DISTINCT COALESCE(interval_signature, ARRAY[]::tstzrange[])
        )::integer AS distinct_interval_sets,
        COALESCE(BOOL_OR(nonstandard_interval_flag), FALSE)
            AS any_nonstandard_source_interval
    FROM fuel_hour_quality
    GROUP BY hour_utc
),
hour_mix_quality AS (
    SELECT
        hmb.*,
        CASE
            WHEN hmb.signature_fuel_count < 9 THEN NULL
            ELSE hmb.distinct_interval_sets = 1
        END AS common_interval_boundaries_match,
        CASE
            WHEN hmb.signature_fuel_count < hmb.expected_fuel_count
                THEN 'MISSING FUEL INTERVAL SET'
            WHEN hmb.distinct_interval_sets = 1
                THEN 'COMMON INTERVAL SEGMENTS'
            ELSE 'INCONSISTENT FUEL INTERVAL SEGMENTS'
        END AS common_interval_boundary_status,
        COALESCE(uf.unexpected_fuel_count, 0)::integer
            AS unexpected_fuel_count,
        COALESCE(uf.unexpected_fuel_codes, ARRAY[]::text[])
            AS unexpected_fuel_codes,
        (
            hmb.expected_fuel_count = 9
            AND hmb.referenced_fuel_count = 9
            AND hmb.complete_fuel_count = 9
            AND COALESCE(uf.unexpected_fuel_count, 0) = 0
        ) AS fuel_set_complete
    FROM hour_mix_base hmb
    LEFT JOIN unexpected_fuels_by_hour uf
      ON uf.hour_utc = hmb.hour_utc
),
complete_mix_values AS (
    SELECT
        fhq.hour_utc,
        SUM(fhq.weighted_numerator_seconds)
            AS total_weighted_percentage_seconds
    FROM fuel_hour_quality fhq
    JOIN hour_mix_quality hmq
      ON hmq.hour_utc = fhq.hour_utc
    WHERE hmq.fuel_set_complete
    GROUP BY fhq.hour_utc
),
final_rows AS (
    SELECT
        fhq.hour_utc,
        fhq.fuel_code,
        CASE
            WHEN fhq.complete_hour
             AND hmq.expected_fuel_count = 9
             AND hmq.referenced_fuel_count = 9
             AND hmq.complete_fuel_count = 9
             AND hmq.fuel_set_complete
            THEN fhq.weighted_numerator_seconds / 3600.0
            ELSE NULL
        END AS share_pct,
        fhq.covered_minutes,
        fhq.summed_interval_minutes,
        fhq.complete_hour,
        fhq.has_gap,
        fhq.has_overlap,
        fhq.coverage_starts_at_hour,
        fhq.coverage_ends_at_hour,
        hmq.fuel_set_complete,
        hmq.common_interval_boundaries_match,
        hmq.common_interval_boundary_status,
        hmq.any_nonstandard_source_interval,
        hmq.distinct_interval_sets,
        hmq.unexpected_fuel_count,
        hmq.unexpected_fuel_codes,
        cmv.total_weighted_percentage_seconds / 3600.0 AS sum_pct,
        CASE
            WHEN cmv.total_weighted_percentage_seconds IS NULL THEN NULL
            ELSE ABS(
                cmv.total_weighted_percentage_seconds - 360000.0
            ) > 3600.0
        END AS sum_warning,
        CASE
            WHEN hmq.fuel_set_complete IS NOT TRUE THEN 'INCOMPLETE 9-FUEL SET'
            WHEN cmv.total_weighted_percentage_seconds IS NULL THEN 'SUM NOT AVAILABLE'
            WHEN ABS(
                cmv.total_weighted_percentage_seconds - 360000.0
            ) > 3600.0 THEN 'WARNING: SUM DEVIATES MORE THAN 1 PP'
            ELSE 'SUM WITHIN 1 PP'
        END AS generation_sum_status,
        fhq.interval_count,
        fhq.null_percentage_count,
        fhq.nonstandard_interval_flag,
        hmq.expected_fuel_count,
        hmq.referenced_fuel_count,
        hmq.complete_fuel_count,
        sr.matching_source_count
    FROM fuel_hour_quality fhq
    JOIN hour_mix_quality hmq
      ON hmq.hour_utc = fhq.hour_utc
    LEFT JOIN complete_mix_values cmv
      ON cmv.hour_utc = fhq.hour_utc
    CROSS JOIN source_reference sr
)
SELECT
    hour_utc,
    fuel_code,
    share_pct,
    covered_minutes,
    summed_interval_minutes,
    complete_hour,
    has_gap,
    has_overlap,
    coverage_starts_at_hour,
    coverage_ends_at_hour,
    fuel_set_complete,
    common_interval_boundaries_match,
    common_interval_boundary_status,
    any_nonstandard_source_interval,
    distinct_interval_sets,
    unexpected_fuel_count,
    unexpected_fuel_codes,
    sum_pct,
    sum_warning,
    generation_sum_status,
    interval_count,
    null_percentage_count,
    nonstandard_interval_flag,
    expected_fuel_count,
    referenced_fuel_count,
    complete_fuel_count,
    matching_source_count
FROM final_rows
WHERE TRUE
[[AND fuel_code = {{fuel_type}}]]
ORDER BY hour_utc, fuel_code;

-- Interpretation:
-- * covered_minutes is the duration of the UNION of clipped timestamp ranges,
--   calculated with range_agg and the exact lengths of its disjoint multirange
--   components. summed_interval_minutes is the sum of individual clipped durations.
--   Overlaps therefore contribute once to covered_minutes and repeatedly to
--   summed_interval_minutes. Neither value is rounded for the completeness gate.
-- * Exact summed_interval_duration must equal INTERVAL '1 hour'; timestamp boundary
--   continuity, no-gap and no-overlap checks remain independently required.
-- * Exact hourly completeness is established from timestamps: the first
--   clipped interval starts at hour_utc, the last ends at hour_end_utc,
--   every adjacent interval is exactly contiguous, no overlap exists, and the
--   sum of clipped interval durations equals INTERVAL '1 hour' exactly. A gap
--   of even one timestamp precision unit remains incomplete.
-- * weighted_numerator_seconds / 3600 computes the duration-weighted share
--   only after exact continuous 3600-second coverage is established.
-- * nonstandard_interval_flag is the per-fuel diagnostic: TRUE if any source
--   interval for that fuel is not exactly one of the two standard UTC half-hour
--   slots (duration != 30 minutes or boundaries are not aligned).
-- * any_nonstandard_source_interval is BOOL_OR across all nine expected fuels
--   at the national UTC-hour grain, calculated before the optional Fuel filter.
--   Both are diagnostic warnings only and neither is a rejection gate.
-- * interval_signature uses DISTINCT clipped timestamp ranges. Empty interval
--   sets are represented as empty tstzrange arrays when counting distinct sets;
--   therefore distinct_interval_sets includes the empty signature.
-- * common_interval_boundary_status is derived from the existing signature
--   diagnostics: MISSING FUEL INTERVAL SET when fewer than nine nonempty fuel
--   signatures exist; COMMON INTERVAL SEGMENTS when all nine exist and their
--   distinct-set count is one; otherwise INCONSISTENT FUEL INTERVAL SEGMENTS.
--   common_interval_boundaries_match remains the nullable Boolean companion.
--   Both are diagnostic only; differing boundaries do not independently reject
--   individually complete fuel coverage.
-- * unexpected_fuel_count / unexpected_fuel_codes identify extra or unmapped
--   fuel codes present in generation_mix for the hour. Any such code makes
--   fuel_set_complete FALSE and withholds all nine expected share_pct values;
--   source rows are not changed or deleted.
-- * fuel_set_complete and any_nonstandard_source_interval are calculated at
--   the national UTC-hour grain before the optional Fuel filter. The national
--   nonstandard flag is BOOL_OR across the nine expected fuel rows.
-- * fuel_set_complete requires exactly nine expected/referenced/complete fuels
--   and zero unexpected fuel codes, evaluated before the optional Fuel filter.
-- * sum_pct and sum_warning remain NULL unless the exact nine-fuel set is
--   complete. sum_pct is derived from total_weighted_percentage_seconds / 3600.
--   sum_warning compares the un-divided numerator with 360000 percentage-seconds
--   using a strict > 3600 threshold; exact 99% and 101% totals do not warn.
--   No normalization is performed.
-- * A legitimate source percentage of zero remains zero; missing data remains
--   NULL. This is a query artifact, not PostgreSQL runtime PASS evidence.

-- Output contract (PostgreSQL inferred types; runtime confirmation pending):
-- Logical alias: generation_hour_fuel; grain: national UTC hour / expected fuel.
-- Logical key: (hour_utc, fuel_code).
-- hour_utc: timestamptz; fuel_code: text.
-- share_pct, sum_pct: numeric (percentage, not fraction, MW or MWh).
-- sum_warning: boolean, computed from the raw weighted numerator before division.
-- generation_sum_status: text status driven by the same strict numerator comparison.
-- covered_minutes: numeric (minutes; union coverage per fuel/hour).
-- summed_interval_minutes: numeric (minutes; sum of individual clipped durations).
-- complete_hour, has_gap, has_overlap, coverage_starts_at_hour,
-- coverage_ends_at_hour, fuel_set_complete, common_interval_boundaries_match,
-- sum_warning, nonstandard_interval_flag, any_nonstandard_source_interval: boolean.
-- common_interval_boundary_status, generation_sum_status: text.
-- interval_count, null_percentage_count, expected_fuel_count,
-- referenced_fuel_count, complete_fuel_count, distinct_interval_sets,
-- unexpected_fuel_count, matching_source_count: integer.
-- unexpected_fuel_codes: text[].
-- Expected cardinality: H * 9 rows without Fuel Type filter; H rows for
-- one valid expected fuel code, where H is the number of UTC hours in [start,end).
-- Unexpected source fuel codes are surfaced in hour-level diagnostic arrays,
-- not silently added to the nine-code serving grain or removed from source data.
-- Assumes unique fuel reference per code (central schema verification pending).
-- Incomplete hours retain grid rows; invalid date parameters yield zero rows.
-- For 48 valid hours: 432 rows unfiltered or 48 for one valid fuel.
-- Cardinality and types are static expectations, not observed runtime results.
