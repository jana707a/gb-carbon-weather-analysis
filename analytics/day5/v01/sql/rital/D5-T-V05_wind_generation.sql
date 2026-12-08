-- D5-T / V05 — Wind vs Wind Generation
-- Output grain: one row per UTC hour x city (one national Wind share repeated by city intentionally).
-- Metabase variables: start_utc/end_utc (required DateTime, offset-aware UTC), city (optional Text).
-- National Wind share is calculated once per hour from all nine fuels BEFORE the city join/filter.
-- A complete fixed-fuel pair requires all nine expected fuels, each with exact 60-minute continuous
-- coverage, no overlap, and non-NULL percentages. Coverage is checked with INTERVAL arithmetic;
-- no decimal-minute tolerance is allowed. Nonstandard duration or half-hour-boundary alignment is
-- flagged but does not reject an otherwise T2-eligible hour. Common interval boundaries are diagnostic only.
-- Weather wind is read at H. Do not sum national shares across cities.
-- Physical relations are in public; every base relation is public-qualified.
-- Display window is bounded to at most 48 hours by the shared contract.
-- Contributing generation_id values are retained as an array for separate central lineage tracing.
-- The lineage array comes from generation_source (inner-joined to fuel_types); unmapped/NULL fuel IDs
-- are surfaced by unexpected_fuels but cannot appear in this array under that join. The approved schema
-- declares fuel_id NOT NULL with a foreign key, so such rows are nonconforming-schema diagnostics only.
-- Weather IDs are retained separately; lineage fields must not multiply chart rows.
-- Common interval-boundary comparison is exposed as a diagnostic only, matching T2 Section 12;
-- Segment signatures use DISTINCT clipped ranges; the empty array is counted as a distinct set.
-- Missing interval sets remain a separate diagnostic and force common_interval_boundaries=NULL.
-- Overlap is diagnosed independently by the exact per-fuel overlap predicate; signatures do not gate eligibility.
-- differing per-fuel boundaries do not independently reject complete per-fuel 60-minute coverage.
-- Read-only SELECT; query-local CTEs only.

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
expected_fuels(fuel_code) AS (
    VALUES
        ('biomass'), ('coal'), ('imports'), ('gas'), ('nuclear'),
        ('other'), ('hydro'), ('solar'), ('wind')
),
generation_source AS (
    SELECT
        gm.generation_id,
        gm.fuel_id,
        ft.fuel_code,
        gm.period_start,
        gm.period_end,
        gm.percentage
    FROM public.generation_mix gm
    JOIN public.data_sources ds
      ON ds.source_id = gm.source_id
     AND ds.source_name = 'carbon_intensity'
    JOIN public.fuel_types ft
      ON ft.fuel_id = gm.fuel_id
    CROSS JOIN params p
    WHERE gm.period_start < p.end_utc
      AND gm.period_end > p.start_utc
),
hour_fuel_metrics AS (
    SELECT
        h.hour_start,
        ef.fuel_code,
        COUNT(gs.generation_id) AS interval_count,
        COUNT(gs.percentage) AS non_null_percentage_count,
        COALESCE(
            SUM(
                LEAST(gs.period_end, h.hour_start + INTERVAL '1 hour')
                - GREATEST(gs.period_start, h.hour_start)
            ) FILTER (WHERE gs.generation_id IS NOT NULL),
            INTERVAL '0 seconds'
        ) AS summed_covered_duration,
        COALESCE((
            SELECT SUM(upper(r.covered_range) - lower(r.covered_range))
            FROM unnest((
                SELECT range_agg(
                    tstzrange(
                        GREATEST(u.period_start, h.hour_start),
                        LEAST(u.period_end, h.hour_start + INTERVAL '1 hour'),
                        '[)'
                    )
                )
                FROM generation_source u
                WHERE u.fuel_id = ft.fuel_id
                  AND u.generation_id IS NOT NULL
                  AND u.period_start < h.hour_start + INTERVAL '1 hour'
                  AND u.period_end > h.hour_start
            )) AS r(covered_range)
        ), INTERVAL '0 seconds') AS union_covered_duration,
        SUM(
            gs.percentage * EXTRACT(EPOCH FROM (
                LEAST(gs.period_end, h.hour_start + INTERVAL '1 hour')
                - GREATEST(gs.period_start, h.hour_start)
            ))
        ) FILTER (WHERE gs.generation_id IS NOT NULL)
            AS weighted_percentage_seconds,
        COALESCE(
            BOOL_OR(
                (gs.period_end - gs.period_start) <> INTERVAL '30 minutes'
                OR gs.period_start <> date_bin(
                    INTERVAL '30 minutes',
                    gs.period_start,
                    TIMESTAMPTZ '2000-01-01 00:00:00+00'
                )
                OR gs.period_end <> date_bin(
                    INTERVAL '30 minutes',
                    gs.period_end,
                    TIMESTAMPTZ '2000-01-01 00:00:00+00'
                )
            ) FILTER (WHERE gs.generation_id IS NOT NULL),
            FALSE
        ) AS has_nonstandard_source_interval,
        EXISTS (
            SELECT 1
            FROM generation_source a
            JOIN generation_source b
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
    LEFT JOIN public.fuel_types ft
      ON ft.fuel_code = ef.fuel_code
    LEFT JOIN generation_source gs
      ON gs.fuel_id = ft.fuel_id
     AND gs.period_start < h.hour_start + INTERVAL '1 hour'
     AND gs.period_end > h.hour_start
    GROUP BY h.hour_start, ef.fuel_code, ft.fuel_id
),
hour_fuel AS (
    SELECT
        *,
        CASE
            WHEN interval_count > 0
             AND union_covered_duration = INTERVAL '1 hour'
             AND summed_covered_duration = INTERVAL '1 hour'
             AND NOT has_overlap
             AND non_null_percentage_count = interval_count
             AND weighted_percentage_seconds IS NOT NULL
            THEN weighted_percentage_seconds / 3600.0
            ELSE NULL
        END AS hourly_time_weighted_percentage,
        CASE
            WHEN interval_count = 0 THEN 'MISSING FUEL INTERVALS'
            WHEN has_overlap THEN 'OVERLAPPING INTERVALS'
            WHEN union_covered_duration <> INTERVAL '1 hour'
                THEN 'UNION COVERAGE NOT 60 MINUTES'
            WHEN summed_covered_duration <> INTERVAL '1 hour'
                THEN 'SUMMED COVERAGE NOT 60 MINUTES'
            WHEN non_null_percentage_count <> interval_count
                THEN 'INCOMPLETE NON-NULL PERCENTAGE VALUES'
            WHEN weighted_percentage_seconds IS NULL
                THEN 'MISSING WEIGHTED NUMERATOR'
            WHEN has_nonstandard_source_interval
                THEN 'COMPLETE COVERAGE - NONSTANDARD INTERVAL; REVIEW'
            ELSE '60-MINUTE COVERAGE COMPLETE'
        END AS coverage_status
    FROM hour_fuel_metrics
),
unexpected_fuels AS (
    -- Inspect generation_mix directly with LEFT JOIN so unmapped/NULL fuel_id
    -- rows are surfaced as unexpected rather than disappearing in generation_source.
    SELECT
        h.hour_start,
        COUNT(DISTINCT COALESCE(
            ft.fuel_code,
            'UNKNOWN_FUEL_ID:' || COALESCE(gm.fuel_id::text, 'NULL')
        ))::integer AS unexpected_fuel_count,
        ARRAY_AGG(DISTINCT COALESCE(
            ft.fuel_code,
            'UNKNOWN_FUEL_ID:' || COALESCE(gm.fuel_id::text, 'NULL')
        ) ORDER BY COALESCE(
            ft.fuel_code,
            'UNKNOWN_FUEL_ID:' || COALESCE(gm.fuel_id::text, 'NULL')
        )) AS unexpected_fuel_codes
    FROM hours h
    JOIN public.generation_mix gm
      ON gm.period_start < h.hour_start + INTERVAL '1 hour'
     AND gm.period_end > h.hour_start
    JOIN public.data_sources ds
      ON ds.source_id = gm.source_id
     AND ds.source_name = 'carbon_intensity'
    LEFT JOIN public.fuel_types ft
      ON ft.fuel_id = gm.fuel_id
    WHERE gm.period_start IS NOT NULL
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
    GROUP BY h.hour_start
),
clipped_generation_intervals AS (
    SELECT
        h.hour_start,
        gs.generation_id,
        gs.fuel_code,
        GREATEST(gs.period_start, h.hour_start) AS clipped_start,
        LEAST(gs.period_end, h.hour_start + INTERVAL '1 hour') AS clipped_end
    FROM hours h
    JOIN generation_source gs
      ON gs.period_start < h.hour_start + INTERVAL '1 hour'
     AND gs.period_end > h.hour_start
    WHERE gs.generation_id IS NOT NULL
),
fuel_hour_interval_sets AS (
    SELECT
        h.hour_start,
        ef.fuel_code,
        COUNT(DISTINCT (ci.clipped_start, ci.clipped_end))
            FILTER (WHERE ci.generation_id IS NOT NULL) AS interval_count,
        COALESCE(
            ARRAY_AGG(
                DISTINCT tstzrange(ci.clipped_start, ci.clipped_end, '[)')
                ORDER BY tstzrange(ci.clipped_start, ci.clipped_end, '[)')
            ) FILTER (WHERE ci.generation_id IS NOT NULL),
            ARRAY[]::tstzrange[]
        ) AS clipped_interval_segments
    FROM hours h
    CROSS JOIN expected_fuels ef
    LEFT JOIN clipped_generation_intervals ci
      ON ci.hour_start = h.hour_start
     AND ci.fuel_code = ef.fuel_code
    GROUP BY h.hour_start, ef.fuel_code
),
hour_interval_boundary_counts AS (
    SELECT
        hour_start,
        COUNT(*) FILTER (WHERE interval_count = 0) AS fuels_with_no_intervals,
        -- Count all nine signatures, including the empty array for a fuel
        -- with no intervals. This follows T2 Section 12; missing-set status
        -- remains separately exposed and common-boundary result remains NULL.
        COUNT(DISTINCT clipped_interval_segments) AS distinct_segment_sets
    FROM fuel_hour_interval_sets
    GROUP BY hour_start
),
hour_interval_boundary_quality AS (
    SELECT
        hour_start,
        fuels_with_no_intervals,
        distinct_segment_sets,
        CASE
            WHEN fuels_with_no_intervals > 0 THEN NULL
            ELSE distinct_segment_sets = 1
        END AS common_interval_boundaries,
        CASE
            WHEN fuels_with_no_intervals > 0 THEN 'MISSING FUEL INTERVAL SET'
            WHEN distinct_segment_sets = 1 THEN 'COMMON INTERVAL SEGMENTS'
            ELSE 'INCONSISTENT FUEL INTERVAL SEGMENTS'
        END AS common_interval_boundary_status
    FROM hour_interval_boundary_counts
),
generation_hour_quality_base AS (
    SELECT
        hf.hour_start,
        COUNT(*) AS expected_fuel_count,
        COUNT(*) FILTER (WHERE hf.hourly_time_weighted_percentage IS NOT NULL)
            AS complete_fuel_count,
        BOOL_AND(hf.hourly_time_weighted_percentage IS NOT NULL)
            AND COALESCE(uf.unexpected_fuel_count, 0) = 0
            AS fuel_set_complete,
        COALESCE(uf.unexpected_fuel_count, 0) AS unexpected_fuel_count,
        COALESCE(uf.unexpected_fuel_codes, ARRAY[]::text[])
            AS unexpected_fuel_codes,
        CASE
            WHEN BOOL_AND(hf.hourly_time_weighted_percentage IS NOT NULL)
             AND COALESCE(uf.unexpected_fuel_count, 0) = 0
            THEN SUM(hf.weighted_percentage_seconds)
            ELSE NULL
        END AS sum_weighted_percentage_seconds,
        BOOL_OR(hf.has_nonstandard_source_interval) AS any_nonstandard_source_interval
    FROM hour_fuel hf
    LEFT JOIN unexpected_fuels uf
      ON uf.hour_start = hf.hour_start
    GROUP BY
        hf.hour_start,
        uf.unexpected_fuel_count,
        uf.unexpected_fuel_codes
),
generation_hour_quality AS (
    SELECT
        *,
        sum_weighted_percentage_seconds / 3600.0 AS sum_pct,
        CASE
            WHEN sum_weighted_percentage_seconds IS NULL THEN NULL
            ELSE ABS(sum_weighted_percentage_seconds - 360000) > 3600
        END AS generation_sum_warning
    FROM generation_hour_quality_base
),
generation_hour_lineage AS (
    SELECT
        h.hour_start,
        COALESCE(
            ARRAY_AGG(DISTINCT gs.generation_id ORDER BY gs.generation_id)
                FILTER (WHERE gs.generation_id IS NOT NULL),
            ARRAY[]::bigint[]
        ) AS contributing_generation_ids
    FROM hours h
    LEFT JOIN generation_source gs
      ON gs.period_start < h.hour_start + INTERVAL '1 hour'
     AND gs.period_end > h.hour_start
    GROUP BY h.hour_start
),
fixed_generation AS (
    SELECT
        hf.hour_start,
        ghl.contributing_generation_ids,
        CASE
            WHEN q.fuel_set_complete THEN hf.hourly_time_weighted_percentage
            ELSE NULL
        END AS national_wind_share_pct,
        q.fuel_set_complete,
        q.expected_fuel_count,
        q.complete_fuel_count,
        q.unexpected_fuel_count,
        q.unexpected_fuel_codes,
        q.sum_pct AS generation_sum_pct,
        CASE
            WHEN q.fuel_set_complete IS NOT TRUE THEN 'INCOMPLETE 9-FUEL SET'
            WHEN q.generation_sum_warning IS TRUE THEN 'WARNING: SUM DEVIATES MORE THAN 1 PP'
            ELSE 'SUM WITHIN 1 PP'
        END AS generation_sum_status,
        q.generation_sum_warning,
        q.any_nonstandard_source_interval,
        hb.common_interval_boundaries,
        hb.common_interval_boundary_status,
        hb.distinct_segment_sets AS distinct_interval_segment_sets,
        hf.coverage_status AS fixed_fuel_coverage_status,
        hf.interval_count AS fixed_fuel_interval_count
    FROM hour_fuel hf
    JOIN generation_hour_quality q
      ON q.hour_start = hf.hour_start
    JOIN generation_hour_lineage ghl
      ON ghl.hour_start = hf.hour_start
    LEFT JOIN hour_interval_boundary_quality hb
      ON hb.hour_start = hf.hour_start
    WHERE hf.fuel_code = 'wind'
),
weather_source AS (
    SELECT
        wh.weather_id,
        wh.location_id,
        l.city,
        wh.valid_at,
        wh.wind_speed_80m,
        wh.wind_direction_80m,
        wh.wind_speed_180m,
        wh.wind_direction_180m
    FROM public.weather_hourly wh
    JOIN public.data_sources ds
      ON ds.source_id = wh.source_id
     AND ds.source_name = 'open_meteo'
    JOIN public.locations l
      ON l.location_id = wh.location_id
),
paired_rows AS (
    SELECT
        h.hour_start,
        ec.city,
        g.national_wind_share_pct,
        g.contributing_generation_ids,
        g.fuel_set_complete,
        g.expected_fuel_count,
        g.complete_fuel_count,
        g.unexpected_fuel_count,
        g.unexpected_fuel_codes,
        g.generation_sum_pct,
        g.generation_sum_status,
        g.generation_sum_warning,
        g.common_interval_boundaries,
        g.common_interval_boundary_status,
        g.distinct_interval_segment_sets,
        g.any_nonstandard_source_interval,
        g.fixed_fuel_coverage_status,
        g.fixed_fuel_interval_count,
        w.weather_id AS wind_weather_id,
        w.valid_at AS wind_valid_at_utc,
        w.wind_speed_80m AS wind80_kmh,
        w.wind_direction_80m AS direction80_deg,
        w.wind_speed_180m AS wind180_kmh,
        w.wind_direction_180m AS direction180_deg
    FROM hours h
    CROSS JOIN expected_cities ec
    LEFT JOIN fixed_generation g
      ON g.hour_start = h.hour_start
    LEFT JOIN public.locations loc
      ON loc.city = ec.city
    LEFT JOIN weather_source w
      ON w.location_id = loc.location_id
     AND w.valid_at = h.hour_start
),
scored AS (
    SELECT
        *,
        (
            fuel_set_complete IS TRUE
            AND national_wind_share_pct IS NOT NULL
            AND wind80_kmh IS NOT NULL
        ) AS pair_eligible_80m,
        (
            fuel_set_complete IS TRUE
            AND national_wind_share_pct IS NOT NULL
            AND wind180_kmh IS NOT NULL
        ) AS pair_eligible_180m,
        CASE
            WHEN wind_weather_id IS NULL THEN 'MISSING WIND H ROW'
            ELSE 'WIND H ROW FOUND'
        END AS wind_row_status,
        CASE
            WHEN wind_weather_id IS NULL THEN 'NO WIND ROW'
            WHEN wind80_kmh IS NULL THEN 'WIND 80M SPEED NULL'
            ELSE 'WIND 80M SPEED PRESENT'
        END AS wind80_status,
        CASE
            WHEN wind_weather_id IS NULL THEN 'NO WIND ROW'
            WHEN wind180_kmh IS NULL THEN 'WIND 180M SPEED NULL'
            ELSE 'WIND 180M SPEED PRESENT'
        END AS wind180_status,
        CASE
            WHEN fuel_set_complete IS NOT TRUE THEN 'GENERATION MIX INCOMPLETE'
            WHEN national_wind_share_pct IS NULL THEN 'NATIONAL WIND SHARE UNAVAILABLE'
            WHEN wind_weather_id IS NULL THEN 'MISSING WIND H ROW'
            WHEN wind80_kmh IS NULL THEN 'WIND 80M SPEED NULL'
            ELSE 'VALID PAIR'
        END AS pair_status_80m,
        CASE
            WHEN fuel_set_complete IS NOT TRUE THEN 'GENERATION MIX INCOMPLETE'
            WHEN national_wind_share_pct IS NULL THEN 'NATIONAL WIND SHARE UNAVAILABLE'
            WHEN wind_weather_id IS NULL THEN 'MISSING WIND H ROW'
            WHEN wind180_kmh IS NULL THEN 'WIND 180M SPEED NULL'
            ELSE 'VALID PAIR'
        END AS pair_status_180m
    FROM paired_rows
)
SELECT
    hour_start AS hour_utc,
    city,
    'NATIONAL' AS generation_share_scope,
    national_wind_share_pct,
    contributing_generation_ids,
    wind_valid_at_utc,
    wind80_kmh,
    direction80_deg,
    wind180_kmh,
    direction180_deg,
    fuel_set_complete,
    expected_fuel_count,
    complete_fuel_count,
    unexpected_fuel_count,
    unexpected_fuel_codes,
    generation_sum_pct,
    generation_sum_status,
    generation_sum_warning,
    any_nonstandard_source_interval,
    common_interval_boundaries,
    common_interval_boundary_status,
    distinct_interval_segment_sets,
    fixed_fuel_coverage_status,
    fixed_fuel_interval_count,
    wind_weather_id,
    wind_row_status,
    wind80_status,
    wind180_status,
    pair_status_80m,
    pair_status_180m,
    pair_eligible_80m,
    pair_eligible_180m,
    COUNT(*) FILTER (WHERE pair_eligible_80m) OVER (PARTITION BY city)
        AS valid_pair_count_80m,
    COUNT(*) FILTER (WHERE pair_eligible_180m) OVER (PARTITION BY city)
        AS valid_pair_count_180m,
    COUNT(*) OVER (PARTITION BY city) AS expected_pair_count_per_city,
    ROUND(
        100.0 * COUNT(*) FILTER (WHERE pair_eligible_80m) OVER (PARTITION BY city)
        / NULLIF(COUNT(*) OVER (PARTITION BY city), 0),
        2
    ) AS pair_coverage_80m_pct,
    ROUND(
        100.0 * COUNT(*) FILTER (WHERE pair_eligible_180m) OVER (PARTITION BY city)
        / NULLIF(COUNT(*) OVER (PARTITION BY city), 0),
        2
    ) AS pair_coverage_180m_pct
FROM scored
WHERE 1 = 1
[[AND city = {{city}}]]
ORDER BY hour_start, city;
