-- D5-R / R02 / V07 — Data Coverage
-- Revision: v03 author SQL and integration specification; R02 scope only.
-- Sources:
--   Day5_Shared_Data_Contract_v01.md, sections 1, 2, 3, 6 and 7.
--   Reema RR4 kit: references/schema/schema.sql and migrations 001–004.
--   Central M005–006 deployed mapping not independently verified.
--   Approved public schema: data_sources, locations, carbon_intensity,
--   weather_hourly. No private metadata or raw lineage is queried.
--
-- READ-ONLY: SELECT/CTE only. No DDL, DML, writer functions, API calls,
-- private schemas, quarantine payloads, credentials or administrative access.
--
-- Metabase parameters (Date/Time, UTC; required):
--   {{start_utc}} inclusive, whole-hour UTC boundary
--   {{end_utc}}   exclusive, whole-hour UTC boundary; > start and <= 48h later
--   {{city}}      optional Text/category filter; applies only to city rows
--   {{fuel_type}} optional Text/category filter; applies only to fuel rows
--
-- R02 coverage definitions:
--   expected_count: independently generated expected fact keys.
--   stored_count: expected keys with at least one matching stored fact row.
--   usable_count: expected keys with at least one matching non-NULL metric value.
--   missing_count: expected_count - stored_count.
--   unusable_or_missing_count: expected_count - usable_count.
--   coverage_pct: usable_count / expected_count * 100, rounded to 2 decimals.
--   coverage_status: N/A when expected_count=0; NO_DATA when stored_count=0;
--                    COMPLETE when usable_count=expected_count; otherwise PARTIAL.
--   A stored NULL is stored but unusable. A stored numeric zero is usable.
--   Stored NULL-value count is derivable as stored_count - usable_count;
--   missing-row count is reported separately as missing_count.
--
-- Grain is preserved independently:
--   Carbon: national UTC half-hour, Forecast and Actual are separate metrics.
--   Weather: city + UTC hour + metric; Sunshine for displayed hour H reads H+1.
--   Generation: national due interval + fuel; due-grid mapping is pending.
--
-- Generation boundary:
--   No approved author-readable Generation due-grid/safe aggregate mapping was
--   present in the reviewed inputs. Nine fuel rows are exposed with counts NULL
--   and coverage_status=PENDING_MAPPING. Do not infer due slots or fabricate a
--   48-hour expected grid. Integration must provide the approved due-grid/safe
--   aggregate mapping before Generation counts can be populated.
--
-- Scope: Carbon and Weather SQL reports REQUESTED_WINDOW_ONLY completeness,
-- not operational due coverage. Future Actual gaps must not be called overdue.
-- Central due eligibility for each dataset/metric is not supplied in the kit.
-- Do not publish requested-window ratios as due coverage. See specification below.
-- R03 Freshness/Outcome fields are intentionally excluded from this R02 query.
-- They belong in the separate R03 work item and must not be inferred here.

WITH
params AS (
    SELECT
        {{start_utc}}::timestamptz AS start_utc,
        {{end_utc}}::timestamptz   AS end_utc
),
valid_params AS (
    SELECT start_utc, end_utc
    FROM params
    WHERE start_utc < end_utc
      AND start_utc = date_trunc('hour', start_utc, 'UTC')
      AND end_utc = date_trunc('hour', end_utc, 'UTC')
      AND end_utc <= start_utc + INTERVAL '48 hours'
),
request_guard AS (
    -- Invalid parameters return no rows; a valid request may still expose
    -- an N/A row if a dataset's independently expected grid is empty.
    SELECT EXISTS (SELECT 1 FROM valid_params) AS request_is_valid
),

-- UTC hour and half-hour spines are independent of stored facts and session TZ.
hour_grid AS (
    SELECT series.hour_utc_wall AT TIME ZONE 'UTC' AS hour_utc
    FROM valid_params AS vp
    CROSS JOIN LATERAL generate_series(
        vp.start_utc AT TIME ZONE 'UTC',
        (vp.end_utc - INTERVAL '1 hour') AT TIME ZONE 'UTC',
        INTERVAL '1 hour'
    ) AS series(hour_utc_wall)
),
half_hour_grid AS (
    SELECT series.slot_start_wall AT TIME ZONE 'UTC' AS slot_start_utc
    FROM valid_params AS vp
    CROSS JOIN LATERAL generate_series(
        vp.start_utc AT TIME ZONE 'UTC',
        (vp.end_utc - INTERVAL '30 minutes') AT TIME ZONE 'UTC',
        INTERVAL '30 minutes'
    ) AS series(slot_start_wall)
),

-- The schema makes source_name UNIQUE. Aggregate to one row regardless, so
-- the expected grid is preserved even if a named source seed is absent.
carbon_source AS (
    SELECT
        COUNT(*)::bigint AS source_match_count,
        CASE WHEN COUNT(*) = 1 THEN MIN(source_id) ELSE NULL END AS source_id
    FROM public.data_sources
    WHERE source_name = 'carbon_intensity'
),
carbon_expected AS (
    SELECT
        slot_start_utc,
        slot_start_utc + INTERVAL '30 minutes' AS slot_end_utc
    FROM half_hour_grid
),
carbon_slot_quality AS (
    -- Collapse each expected half-hour to one key before counting. This keeps
    -- counts at expected-slot grain even if an unexpected duplicate fact exists.
    SELECT
        ce.slot_start_utc,
        COUNT(ci.intensity_id)::bigint AS matching_fact_rows,
        COUNT(ci.intensity_id) FILTER (
            WHERE ci.forecast_value IS NOT NULL
        )::bigint AS usable_forecast_fact_rows,
        COUNT(ci.intensity_id) FILTER (
            WHERE ci.actual_value IS NOT NULL
        )::bigint AS usable_actual_fact_rows
    FROM carbon_expected AS ce
    CROSS JOIN carbon_source AS cs
    LEFT JOIN public.carbon_intensity AS ci
      ON cs.source_match_count = 1
     AND ci.source_id = cs.source_id
     AND ci.period_start = ce.slot_start_utc
     AND ci.period_end = ce.slot_end_utc
    GROUP BY ce.slot_start_utc
),
carbon_counts AS (
    -- Aggregate without HAVING: an empty expected grid yields one row of zeros,
    -- allowing the status expression below to return N/A rather than no row.
    SELECT
        COUNT(*)::bigint AS expected_count,
        COUNT(*) FILTER (WHERE matching_fact_rows > 0)::bigint AS stored_count,
        COUNT(*) FILTER (WHERE usable_forecast_fact_rows > 0)::bigint
            AS usable_forecast_count,
        COUNT(*) FILTER (WHERE usable_actual_fact_rows > 0)::bigint
            AS usable_actual_count
    FROM carbon_slot_quality
),
carbon_quality AS (
    SELECT
        'carbon'::text AS dataset,
        'forecast'::text AS metric,
        'NATIONAL_UTC_HALF_HOUR'::text AS time_grain,
        NULL::text AS city,
        NULL::text AS fuel_code,
        c.expected_count,
        c.stored_count,
        c.usable_forecast_count AS usable_count,
        (c.expected_count - c.stored_count)::bigint AS missing_count,
        (c.expected_count - c.usable_forecast_count)::bigint
            AS unusable_or_missing_count,
        ROUND(
            100.0 * c.usable_forecast_count / NULLIF(c.expected_count, 0),
            2
        )::numeric AS coverage_pct,
        CASE
            WHEN c.expected_count = 0 THEN 'N/A'
            WHEN c.stored_count = 0 THEN 'NO_DATA'
            WHEN c.usable_forecast_count = c.expected_count THEN 'COMPLETE'
            ELSE 'PARTIAL'
        END::text AS coverage_status,
        CASE
            WHEN cs.source_match_count = 1 THEN 'MAPPED'
            WHEN cs.source_match_count = 0 THEN 'SOURCE_REFERENCE_MISSING'
            ELSE 'SOURCE_REFERENCE_AMBIGUOUS'
        END::text AS mapping_status
    FROM carbon_counts AS c
    CROSS JOIN carbon_source AS cs

    UNION ALL

    SELECT
        'carbon'::text,
        'actual'::text,
        'NATIONAL_UTC_HALF_HOUR'::text,
        NULL::text,
        NULL::text,
        c.expected_count,
        c.stored_count,
        c.usable_actual_count,
        (c.expected_count - c.stored_count)::bigint,
        (c.expected_count - c.usable_actual_count)::bigint,
        ROUND(
            100.0 * c.usable_actual_count / NULLIF(c.expected_count, 0),
            2
        )::numeric,
        CASE
            WHEN c.expected_count = 0 THEN 'N/A'
            WHEN c.stored_count = 0 THEN 'NO_DATA'
            WHEN c.usable_actual_count = c.expected_count THEN 'COMPLETE'
            ELSE 'PARTIAL'
        END::text,
        CASE
            WHEN cs.source_match_count = 1 THEN 'MAPPED'
            WHEN cs.source_match_count = 0 THEN 'SOURCE_REFERENCE_MISSING'
            ELSE 'SOURCE_REFERENCE_AMBIGUOUS'
        END::text
    FROM carbon_counts AS c
    CROSS JOIN carbon_source AS cs
),

-- Expected cities and metrics are fixed by the Shared Data Contract, not by
-- observed rows. locations.city and data_sources.source_name are UNIQUE.
expected_cities(city) AS (
    VALUES ('London'::text), ('Manchester'::text), ('Edinburgh'::text)
),
weather_metrics(metric, alignment_offset) AS (
    VALUES
        ('wind_speed_80m'::text, INTERVAL '0 hours'),
        ('wind_direction_80m'::text, INTERVAL '0 hours'),
        ('wind_speed_180m'::text, INTERVAL '0 hours'),
        ('wind_direction_180m'::text, INTERVAL '0 hours'),
        ('sunshine_duration_seconds'::text, INTERVAL '1 hour')
),
weather_dimensions AS (
    -- Dimension spine guarantees one output row per city/metric even if its
    -- expected time grid is empty; the resulting status is then N/A.
    SELECT ec.city, wm.metric, wm.alignment_offset
    FROM expected_cities AS ec
    CROSS JOIN weather_metrics AS wm
),
weather_source AS (
    SELECT
        COUNT(*)::bigint AS source_match_count,
        CASE WHEN COUNT(*) = 1 THEN MIN(source_id) ELSE NULL END AS source_id
    FROM public.data_sources
    WHERE source_name = 'open_meteo'
),
weather_expected AS (
    SELECT
        h.hour_utc,
        ec.city,
        wm.metric,
        wm.alignment_offset,
        loc.location_id
    FROM hour_grid AS h
    CROSS JOIN expected_cities AS ec
    CROSS JOIN weather_metrics AS wm
    LEFT JOIN public.locations AS loc
      ON loc.city = ec.city
),
weather_metric_rows AS (
    SELECT
        we.hour_utc,
        we.city,
        we.metric,
        w.weather_id,
        CASE we.metric
            WHEN 'wind_speed_80m' THEN w.wind_speed_80m::numeric
            WHEN 'wind_direction_80m' THEN w.wind_direction_80m::numeric
            WHEN 'wind_speed_180m' THEN w.wind_speed_180m::numeric
            WHEN 'wind_direction_180m' THEN w.wind_direction_180m::numeric
            WHEN 'sunshine_duration_seconds' THEN w.sunshine_duration_seconds::numeric
            ELSE NULL::numeric
        END AS metric_value
    FROM weather_expected AS we
    CROSS JOIN weather_source AS ws
    LEFT JOIN public.weather_hourly AS w
      ON ws.source_match_count = 1
     AND w.source_id = ws.source_id
     AND w.location_id = we.location_id
     AND w.valid_at = we.hour_utc + we.alignment_offset
),
weather_counts AS (
    SELECT
        city,
        metric,
        COUNT(*)::bigint AS expected_count,
        COUNT(weather_id)::bigint AS stored_count,
        COUNT(weather_id) FILTER (
            WHERE metric_value IS NOT NULL
        )::bigint AS usable_count
    FROM weather_metric_rows
    GROUP BY city, metric
),
weather_quality AS (
    SELECT
        'weather'::text AS dataset,
        wd.metric,
        CASE
            WHEN wd.metric = 'sunshine_duration_seconds'
                THEN 'CITY_UTC_HOUR_H_PLUS_1'
            ELSE 'CITY_UTC_HOUR_AT_H'
        END::text AS time_grain,
        wd.city::text AS city,
        NULL::text AS fuel_code,
        COALESCE(wc.expected_count, 0)::bigint AS expected_count,
        COALESCE(wc.stored_count, 0)::bigint AS stored_count,
        COALESCE(wc.usable_count, 0)::bigint AS usable_count,
        (COALESCE(wc.expected_count, 0) - COALESCE(wc.stored_count, 0))::bigint
            AS missing_count,
        (COALESCE(wc.expected_count, 0) - COALESCE(wc.usable_count, 0))::bigint
            AS unusable_or_missing_count,
        ROUND(
            100.0 * COALESCE(wc.usable_count, 0)
                / NULLIF(COALESCE(wc.expected_count, 0), 0),
            2
        )::numeric AS coverage_pct,
        CASE
            WHEN COALESCE(wc.expected_count, 0) = 0 THEN 'N/A'
            WHEN COALESCE(wc.stored_count, 0) = 0 THEN 'NO_DATA'
            WHEN wc.usable_count = wc.expected_count THEN 'COMPLETE'
            ELSE 'PARTIAL'
        END::text AS coverage_status,
        CASE
            WHEN ws.source_match_count = 1 AND NOT EXISTS (SELECT 1 FROM public.locations l WHERE l.city = wd.city) THEN 'LOCATION_REFERENCE_MISSING'
            WHEN ws.source_match_count = 1 THEN 'MAPPED'
            WHEN ws.source_match_count = 0 THEN 'SOURCE_REFERENCE_MISSING'
            ELSE 'SOURCE_REFERENCE_AMBIGUOUS'
        END::text AS mapping_status
    FROM weather_dimensions AS wd
    LEFT JOIN weather_counts AS wc
      ON wc.city = wd.city
     AND wc.metric = wd.metric
    CROSS JOIN weather_source AS ws
),

-- Generation remains explicitly pending: no approved due-slot/safe aggregate
-- mapping is available to this author. Never substitute all dashboard hours.
expected_fuels(fuel_code) AS (
    VALUES
        ('biomass'::text), ('coal'::text), ('imports'::text),
        ('gas'::text), ('nuclear'::text), ('other'::text),
        ('hydro'::text), ('solar'::text), ('wind'::text)
),
generation_pending AS (
    SELECT
        'generation'::text AS dataset,
        'fuel_share'::text AS metric,
        'NATIONAL_DUE_INTERVAL_FUEL'::text AS time_grain,
        NULL::text AS city,
        ef.fuel_code,
        NULL::bigint AS expected_count,
        NULL::bigint AS stored_count,
        NULL::bigint AS usable_count,
        NULL::bigint AS missing_count,
        NULL::bigint AS unusable_or_missing_count,
        NULL::numeric AS coverage_pct,
        'PENDING_MAPPING'::text AS coverage_status,
        'PENDING_GENERATION_DUE_GRID_AND_SAFE_AGGREGATE_MAPPING'::text
            AS mapping_status
    FROM expected_fuels AS ef
    WHERE EXISTS (SELECT 1 FROM hour_grid)
),

quality_output AS (
    SELECT * FROM carbon_quality
    UNION ALL
    SELECT * FROM weather_quality
    UNION ALL
    SELECT * FROM generation_pending
)
SELECT
    qo.dataset,
    qo.metric,
    qo.time_grain,
    qo.city,
    qo.fuel_code,
    qo.expected_count,
    CASE WHEN qo.mapping_status = 'MAPPED' THEN qo.stored_count END AS stored_count,
    CASE WHEN qo.mapping_status = 'MAPPED' THEN qo.usable_count END AS usable_count,
    CASE WHEN qo.mapping_status = 'MAPPED' THEN qo.missing_count END AS missing_count,
    CASE WHEN qo.mapping_status = 'MAPPED' THEN qo.unusable_or_missing_count END AS unusable_or_missing_count,
    CASE WHEN qo.mapping_status = 'MAPPED' THEN qo.coverage_pct END AS coverage_pct,
    CASE WHEN qo.mapping_status = 'MAPPED' THEN qo.coverage_status
         WHEN qo.dataset = 'generation' THEN 'PENDING_MAPPING'
         ELSE 'UNAVAILABLE' END AS coverage_status,
    qo.mapping_status,
    CASE WHEN qo.dataset = 'generation' THEN 'DUE_PENDING'
         ELSE 'REQUESTED_WINDOW_ONLY' END::text AS coverage_basis
FROM quality_output AS qo
CROSS JOIN request_guard AS rg
WHERE rg.request_is_valid
-- National Carbon/Generation rows remain visible when a City filter is selected.
[[AND (qo.city = {{city}} OR qo.city IS NULL)]]
-- Carbon/Weather rows remain visible when a Fuel filter is selected.
-- Generation is filtered only after the nine-fuel expected dimension is formed.
[[AND (qo.fuel_code = {{fuel_type}} OR qo.fuel_code IS NULL)]]
ORDER BY qo.dataset, qo.metric, qo.city NULLS FIRST, qo.fuel_code NULLS FIRST;

-- Output contract (static; PostgreSQL parse/runtime confirmation NOT RUN):
-- Output columns and types:
--   dataset                    text
--   metric                     text
--   time_grain                 text
--   city                       text, nullable
--   fuel_code                  text, nullable
--   expected_count             bigint, nullable for pending or unavailable mapping
--   stored_count               bigint, nullable for pending or unavailable mapping
--   usable_count               bigint, nullable for pending or unavailable mapping
--   missing_count              bigint, nullable for pending or unavailable mapping
--   unusable_or_missing_count  bigint, nullable for pending or unavailable mapping
--   coverage_pct               numeric, NULL for Expected=0 / pending or unavailable mapping
--   coverage_status            text
--   mapping_status             text
--   coverage_basis             text
--
-- Optional filters:
--   Date Range is applied to the independent UTC grids.
--   City filters only city-level Weather rows; national Carbon/Generation rows
--   remain visible and their denominators are unchanged.
--   Fuel Type filters only Generation rows; Carbon/Weather rows remain visible.
--
-- Logical key: (dataset, metric, time_grain, city, fuel_code).
-- Grain: one row per dataset/metric/grain and applicable city/fuel dimension.
-- Units: counts are expected fact keys; coverage_pct is percent (0–100).
-- Expected result cardinality for a valid non-empty window:
--   Carbon: 2 rows (Forecast, Actual), each expected_count = 2 * UTC hours.
--   Weather: 15 rows (5 metrics * 3 cities), each expected_count = UTC hours.
--   Generation: 9 rows (one per fuel), counts PENDING until approved due mapping.
--   Total output rows: 26 without City/Fuel filters.
--   City only: 16 rows; Fuel only: 18 rows; both: 8 rows.
-- Coverage status:
--   Expected=0 -> N/A and coverage_pct=NULL.
--   Expected>0, Stored=0 -> NO_DATA.
--   Usable=Expected -> COMPLETE.
--   Otherwise -> PARTIAL.
-- Sunshine hour H is matched to source valid_at=H+1, same city/location/source.
-- A zero metric value is usable; a NULL metric is stored but unusable; an absent
-- fact row is missing. Carbon duplicate fact matches are collapsed to one
-- expected half-hour key before counts are calculated.
-- Generation is PENDING_MAPPING, not zero and not N/A, until Integration supplies
-- the approved due grid and safe aggregate mapping (including NOT_DUE handling).
-- This query implements R02 coverage only. It does not implement R03 freshness,
-- outcome, last-change or successful-run indicators.
-- It does not implement SQL-01A forecast as-of selection or Generation hourly
-- weighted share; it supplies V07 coverage only.
-- Expected/actual execution evidence: NOT RUN; validation follows code approval.


-- R02 INTEGRATION SPECIFICATION (binding contract sections 2, 3, 6).
-- Proposed logical inputs only, NOT existing database objects or new grants:
--   dimension: dataset, metric, time_grain, city/fuel (nullable as applicable).
--   due_keys: independently approved eligible valid-time keys for each dimension
--     in [start,end), with interval start/end or displayed hour as applicable.
--   safe_key_quality: one row per due key, stored boolean, usable boolean;
--     usable implies stored. Unknown eligibility/mapping is PENDING, not empty.
-- Carbon: separate Forecast and Actual half-hour keys; exact period bounds.
--   Apply approved eligibility separately, including Actual publication timing.
-- Weather: one displayed hour per city/metric; wind at H, sunshine at H+1.
--   Eligibility must include the required aligned source input.
-- Generation: one approved due interval (start,end) per fuel, national source.
--   Expected = count of distinct approved due intervals for each of nine fuels;
--   never assume all display hours or fixed interval length without approval.
--   Stored = count of due interval/fuel keys with matching generation_mix row.
--   Usable = count of stored keys with non-null valid percentage and complete
--   common interval mix across all nine known fuels, checked before fuel filter.
--   No normalization; >1 percentage-point sum deviation is a separate warning.
--   Hourly analytical completeness additionally requires full continuous 60 min
--   without overlap and duration weighting (R01); do not equate interval counts
--   with hourly counts. Zero percentage is valid, missing fuel is not zero.
-- All datasets: anchor aggregation on dimensions, LEFT JOIN approved due keys,
--   then LEFT JOIN unique safe key quality. COUNT(non-null due key) = Expected;
--   COUNT(due key) FILTER (WHERE stored) = Stored;
--   COUNT(due key) FILTER (WHERE usable) = Usable.
--   Missing = Expected - Stored; unusable_or_missing = Expected - Usable.
--   Coverage = 100.0 * Usable / NULLIF(Expected,0).
--   With confirmed empty due set, retain dimension row: all counts 0,
--   coverage NULL, status N/A (NOT_DUE where approved). With unknown due set,
--   counts and ratio NULL, status PENDING_MAPPING. With missing reference,
--   status UNAVAILABLE, not a genuine zero. Expected>0 and Stored=0: NO_DATA.
--   Q1: 4/3/2 -> missing 1, unusable_or_missing 2, coverage 50%;
--   confirmed zero due -> 0/0/0, NULL ratio, N/A. Expected only; NOT RUN.
-- Current requested-window grids are nonempty for valid requests; their N/A
-- branch is defensive, not proof of operational zero-due execution.
-- Integration blocker: approved per-metric eligibility/due keys and safe
-- Generation key-quality projection (or equivalent aggregate), with source
-- mapping and NOT_DUE semantics. No private metadata access requested.
-- Central runtime and due mapping remain pending; no operational PASS claimed.
