-- D5-J J02 / V01 — Fixed-cutoff forecast evaluation, self-contained PostgreSQL SELECT.
-- $1 start_utc, $2 end_utc: required finite timestamptz; bind explicit UTC instants.
-- UTC whole hours, [start,end), 1–48 hours. Invalid typed range yields no rows.
-- $3 evaluation_cutoff: required finite timestamptz, <= start_utc; no default.
-- Grain/key: one row per expected_key_id (text) / exact (period_start, period_end),
-- national carbon_intensity source; uses data_sources, carbon_intensity and snapshots.
-- Preserves SQL-01A output types/names: instants timestamptz, IDs/counts bigint
-- except source_id smallint and expected_key_id text, validity boolean, metrics
-- numeric gCO2/kWh, lead time numeric seconds, coverage/cohort_coverage numeric
-- fractions, and statuses/cohort bands text. Adds pair_coverage_pct numeric 0–100
-- display_mae_gco2_kwh numeric and interpretation_status text. Summary columns repeat per key and are nonadditive.
-- Embedded approved SQL-01A: parameter mapping and nesting documented in 05_Integration_Notes.md.
-- See 03_Validation for local PostgreSQL evidence. Metabase binding is pending.
WITH bound_params AS (
    SELECT $1::timestamptz AS start_utc, $2::timestamptz AS end_utc,
           $3::timestamptz AS evaluation_cutoff
),
params AS (
    SELECT start_utc, end_utc, evaluation_cutoff
    FROM bound_params
    WHERE isfinite(start_utc) AND isfinite(end_utc)
      AND start_utc = date_trunc('hour', start_utc, 'UTC')
      AND end_utc = date_trunc('hour', end_utc, 'UTC')
      AND isfinite(evaluation_cutoff) AND evaluation_cutoff <= start_utc
      AND end_utc > start_utc
      AND end_utc - start_utc <= INTERVAL '48 hours'
),
expected_keys AS (
    SELECT p.start_utc, p.end_utc, p.evaluation_cutoff,
           jsonb_agg(
               jsonb_build_object(
                   'key_id', to_char(h.period_start AT TIME ZONE 'UTC', 'YYYY-MM-DD"T"HH24:MI"Z"'),
                   'period_start', h.period_start,
                   'period_end', h.period_start + INTERVAL '30 minutes'
               ) ORDER BY h.period_start
           ) AS manifest
    FROM params p
    CROSS JOIN LATERAL generate_series(
        p.start_utc, p.end_utc - INTERVAL '30 minutes', INTERVAL '30 minutes'
    ) AS h(period_start)
    GROUP BY p.start_utc, p.end_utc, p.evaluation_cutoff
),
evaluation_input AS (
    SELECT 'carbon_intensity'::text AS source_name, manifest AS expected_keys,
           evaluation_cutoff, start_utc AS cohort_window_start, end_utc AS cohort_window_end
    FROM expected_keys
),
asof_result AS (
    -- T-R4 / SQL-01A independent cohort candidate.
-- READ ONLY: SELECT/CTEs only. Not centrally approved or executed.
-- Parameters:
--   $1 text      exact data_sources.source_name; must be 'carbon_intensity'
--   $2 jsonb     non-empty array of {key_id, period_start, period_end, reference_baseline_value?}
--   $3 timestamptz explicit evaluation cutoff
--   $4 timestamptz cohort window start (inclusive)
--   $5 timestamptz cohort window end (exclusive)
-- The expected-key manifest is supplied independently of stored facts so missing
-- facts remain in the coverage denominator. Each key is exact source + half-open
-- valid interval. Snapshot selection is latest collected_at STRICTLY BEFORE cutoff.
-- Integration-approved rule: cutoff must be <= period_start.
-- collected_at is collection/receipt time, never provider issue time.
-- Current carbon_intensity.actual_value is not historical Actual-as-of.
-- v02: exact nonnegative ratio rounding to 12 decimal places (half up);
-- div((2*n*10^12+d),2*d)*10^-12 avoids double rounding of division/avg.

WITH params AS (
    SELECT source_name, expected_keys, evaluation_cutoff, cohort_window_start, cohort_window_end
    FROM evaluation_input
),
source_identity AS (
    SELECT ds.source_id, ds.source_name
    FROM data_sources ds
    CROSS JOIN params p
    WHERE ds.source_name = p.source_name
      AND p.source_name = 'carbon_intensity'
),
input_keys AS (
    SELECT e.ordinality::bigint AS expected_row_no,
           e.item->>'key_id' AS expected_key_id,
           (e.item->>'period_start')::timestamptz AS period_start,
           (e.item->>'period_end')::timestamptz AS period_end,
           (e.item->>'reference_baseline_value')::numeric AS reference_baseline_value
    FROM params p
    CROSS JOIN LATERAL jsonb_array_elements(p.expected_keys)
         WITH ORDINALITY AS e(item, ordinality)
),
key_checks AS (
    SELECT k.*,
           count(*) OVER (PARTITION BY k.expected_key_id) AS key_id_occurrences,
           count(*) OVER (PARTITION BY k.period_start, k.period_end) AS natural_key_occurrences
    FROM input_keys k
),
per_key AS (
    SELECT k.expected_row_no,
           k.expected_key_id,
           p.source_name,
           si.source_id,
           k.period_start,
           k.period_end,
           p.evaluation_cutoff,
           k.key_id_occurrences,
           k.natural_key_occurrences,
           k.reference_baseline_value,
           ci.intensity_id,
           ci.actual_value AS actual_value_currently_stored,
           fs.snapshot_id AS selected_snapshot_id,
           fs.collected_at AS selected_snapshot_collected_at,
           fs.forecast_value AS selected_forecast_value,
           CASE
             WHEN p.source_name IS DISTINCT FROM 'carbon_intensity' OR si.source_id IS NULL
               THEN 'INVALID_OR_UNKNOWN_SOURCE'
             WHEN p.evaluation_cutoff IS NULL
               THEN 'INVALID_CUTOFF'
             WHEN p.cohort_window_start IS NULL OR p.cohort_window_end IS NULL
                  OR p.cohort_window_end <= p.cohort_window_start
               THEN 'INVALID_COHORT_BOUNDS'
             WHEN k.expected_key_id IS NULL OR btrim(k.expected_key_id) = ''
               THEN 'INVALID_EXPECTED_KEY_ID'
             WHEN k.period_start IS NULL OR k.period_end IS NULL OR k.period_end <= k.period_start
               THEN 'INVALID_VALID_INTERVAL'
             WHEN NOT (k.period_start >= p.cohort_window_start
                      AND k.period_start < p.cohort_window_end
                      AND k.period_end <= p.cohort_window_end)
               THEN 'OUTSIDE_HALF_OPEN_COHORT_WINDOW'
             WHEN k.key_id_occurrences > 1 OR k.natural_key_occurrences > 1
               THEN 'DUPLICATE_EXPECTED_KEY'
             WHEN p.evaluation_cutoff > k.period_start
               THEN 'CUTOFF_AFTER_VALID_START'
             WHEN ci.intensity_id IS NULL
               THEN 'NO_EXACT_FACT'
             WHEN fs.snapshot_id IS NULL
               THEN 'NO_PRE_CUTOFF_SNAPSHOT'
             WHEN fs.forecast_value IS NULL
               THEN 'LATEST_PRE_CUTOFF_FORECAST_NULL'
             WHEN ci.actual_value IS NULL
               THEN 'FORECAST_SELECTED_ACTUAL_NULL'
             ELSE 'MATCHED_CURRENT_ACTUAL_PAIR'
           END AS analytical_status
    FROM key_checks k
    CROSS JOIN params p
    LEFT JOIN source_identity si ON TRUE
    LEFT JOIN carbon_intensity ci
      ON ci.source_id = si.source_id
     AND ci.period_start = k.period_start
     AND ci.period_end = k.period_end
    LEFT JOIN LATERAL (
        SELECT s.snapshot_id, s.collected_at, s.forecast_value
        FROM carbon_forecast_snapshots s
        WHERE s.intensity_id = ci.intensity_id
          AND s.collected_at < p.evaluation_cutoff
        ORDER BY s.collected_at DESC, s.snapshot_id DESC
        LIMIT 1
    ) fs ON TRUE
),
classified_base AS (
    SELECT p.*,
           CASE WHEN p.analytical_status = 'MATCHED_CURRENT_ACTUAL_PAIR'
                THEN abs(p.selected_forecast_value - p.actual_value_currently_stored)
                ELSE NULL END AS absolute_error_gco2_kwh,
           CASE WHEN p.analytical_status = 'MATCHED_CURRENT_ACTUAL_PAIR'
                     AND p.reference_baseline_value IS NOT NULL
                THEN abs(p.reference_baseline_value - p.actual_value_currently_stored)
                ELSE NULL END AS baseline_absolute_error_gco2_kwh,
           CASE WHEN p.selected_snapshot_collected_at IS NOT NULL
                THEN extract(epoch FROM (p.period_start - p.selected_snapshot_collected_at))
                ELSE NULL END AS collection_based_lead_time_proxy_seconds
    FROM per_key p
),
classified AS (
    SELECT b.*,
           CASE
             WHEN b.collection_based_lead_time_proxy_seconds >= 0
                  AND b.collection_based_lead_time_proxy_seconds < 3600 THEN '0_to_1h'
             WHEN b.collection_based_lead_time_proxy_seconds >= 3600
                  AND b.collection_based_lead_time_proxy_seconds < 21600 THEN '1_to_6h'
             WHEN b.collection_based_lead_time_proxy_seconds >= 21600
                  AND b.collection_based_lead_time_proxy_seconds < 86400 THEN '6_to_24h'
             WHEN b.collection_based_lead_time_proxy_seconds >= 86400
                  AND b.collection_based_lead_time_proxy_seconds <= 172800 THEN '24_to_48h'
             WHEN b.collection_based_lead_time_proxy_seconds > 172800 THEN 'OUTSIDE_PROPOSED_BANDS'
             ELSE NULL
           END AS lead_time_cohort_candidate
    FROM classified_base b
),
summary AS (
    SELECT count(*)::bigint AS expected_input_row_count,
           count(DISTINCT (period_start, period_end))::bigint AS expected_distinct_key_count,
           count(*) FILTER (WHERE analytical_status = 'MATCHED_CURRENT_ACTUAL_PAIR')::bigint
               AS matched_pair_count,
           count(*) FILTER (WHERE analytical_status <> 'MATCHED_CURRENT_ACTUAL_PAIR')::bigint
               AS excluded_sample_count,
           count(*) FILTER (WHERE analytical_status IN ('INVALID_OR_UNKNOWN_SOURCE','INVALID_CUTOFF',
               'INVALID_COHORT_BOUNDS','INVALID_EXPECTED_KEY_ID','INVALID_VALID_INTERVAL',
               'OUTSIDE_HALF_OPEN_COHORT_WINDOW','DUPLICATE_EXPECTED_KEY','CUTOFF_AFTER_VALID_START'))::bigint
               AS invalid_input_key_count,
           div(2 * (sum(absolute_error_gco2_kwh) FILTER (WHERE analytical_status = 'MATCHED_CURRENT_ACTUAL_PAIR')) * 1000000000000::numeric + (count(absolute_error_gco2_kwh) FILTER (WHERE analytical_status = 'MATCHED_CURRENT_ACTUAL_PAIR')), 2 * NULLIF((count(absolute_error_gco2_kwh) FILTER (WHERE analytical_status = 'MATCHED_CURRENT_ACTUAL_PAIR'))::numeric, 0)) * 0.000000000001::numeric AS mae_gco2_kwh,
           count(*) FILTER (WHERE baseline_absolute_error_gco2_kwh IS NOT NULL)::bigint
               AS baseline_matched_pair_count,
           div(2 * (sum(baseline_absolute_error_gco2_kwh) FILTER (WHERE baseline_absolute_error_gco2_kwh IS NOT NULL)) * 1000000000000::numeric + (count(baseline_absolute_error_gco2_kwh) FILTER (WHERE baseline_absolute_error_gco2_kwh IS NOT NULL)), 2 * NULLIF((count(baseline_absolute_error_gco2_kwh) FILTER (WHERE baseline_absolute_error_gco2_kwh IS NOT NULL))::numeric, 0)) * 0.000000000001::numeric AS baseline_mae_gco2_kwh
    FROM classified
),
lead_time_cohort_summary AS (
    SELECT lead_time_cohort_candidate,
           count(*)::bigint AS cohort_expected_selected_snapshot_count,
           count(*) FILTER (WHERE analytical_status = 'MATCHED_CURRENT_ACTUAL_PAIR')::bigint
               AS cohort_matched_pair_count,
           count(*) FILTER (WHERE analytical_status <> 'MATCHED_CURRENT_ACTUAL_PAIR')::bigint
               AS cohort_excluded_sample_count,
           count(*) FILTER (WHERE baseline_absolute_error_gco2_kwh IS NOT NULL)::bigint
               AS cohort_baseline_matched_pair_count,
           div(2 * (sum(absolute_error_gco2_kwh) FILTER (WHERE analytical_status = 'MATCHED_CURRENT_ACTUAL_PAIR')) * 1000000000000::numeric + (count(absolute_error_gco2_kwh) FILTER (WHERE analytical_status = 'MATCHED_CURRENT_ACTUAL_PAIR')), 2 * NULLIF((count(absolute_error_gco2_kwh) FILTER (WHERE analytical_status = 'MATCHED_CURRENT_ACTUAL_PAIR'))::numeric, 0)) * 0.000000000001::numeric AS cohort_mae_gco2_kwh,
           div(2 * (sum(baseline_absolute_error_gco2_kwh) FILTER (WHERE baseline_absolute_error_gco2_kwh IS NOT NULL)) * 1000000000000::numeric + (count(baseline_absolute_error_gco2_kwh) FILTER (WHERE baseline_absolute_error_gco2_kwh IS NOT NULL)), 2 * NULLIF((count(baseline_absolute_error_gco2_kwh) FILTER (WHERE baseline_absolute_error_gco2_kwh IS NOT NULL))::numeric, 0)) * 0.000000000001::numeric AS cohort_baseline_mae_gco2_kwh
    FROM classified
    WHERE lead_time_cohort_candidate IS NOT NULL
      AND analytical_status NOT IN ('INVALID_OR_UNKNOWN_SOURCE','INVALID_CUTOFF',
          'INVALID_COHORT_BOUNDS','INVALID_EXPECTED_KEY_ID','INVALID_VALID_INTERVAL',
          'OUTSIDE_HALF_OPEN_COHORT_WINDOW','DUPLICATE_EXPECTED_KEY','CUTOFF_AFTER_VALID_START')
    GROUP BY lead_time_cohort_candidate
)
SELECT c.expected_row_no,
       c.expected_key_id,
       c.source_name,
       c.source_id,
       c.period_start,
       c.period_end,
       c.evaluation_cutoff,
       (SELECT cohort_window_start FROM params) AS cohort_window_start,
       (SELECT cohort_window_end FROM params) AS cohort_window_end,
       c.intensity_id,
       c.selected_snapshot_id,
       c.selected_snapshot_collected_at,
       c.selected_forecast_value,
       c.actual_value_currently_stored,
       c.reference_baseline_value,
       c.analytical_status,
       c.absolute_error_gco2_kwh,
       c.baseline_absolute_error_gco2_kwh,
       c.collection_based_lead_time_proxy_seconds,
       c.lead_time_cohort_candidate,
       l.cohort_expected_selected_snapshot_count,
       l.cohort_matched_pair_count,
       l.cohort_excluded_sample_count,
       div(2 * l.cohort_matched_pair_count::numeric * 1000000000000::numeric + l.cohort_expected_selected_snapshot_count, 2 * NULLIF(l.cohort_expected_selected_snapshot_count::numeric, 0)) * 0.000000000001::numeric AS cohort_coverage,
       l.cohort_mae_gco2_kwh,
       l.cohort_baseline_matched_pair_count,
       l.cohort_baseline_mae_gco2_kwh,
       s.expected_input_row_count,
       s.expected_distinct_key_count,
       s.matched_pair_count,
       s.excluded_sample_count,
       s.invalid_input_key_count,
       (s.invalid_input_key_count = 0) AS cohort_valid,
       CASE WHEN s.invalid_input_key_count = 0
            THEN div(2 * s.matched_pair_count::numeric * 1000000000000::numeric + s.expected_distinct_key_count, 2 * NULLIF(s.expected_distinct_key_count::numeric, 0)) * 0.000000000001::numeric
            ELSE NULL END AS coverage,
       s.mae_gco2_kwh,
       s.baseline_matched_pair_count,
       s.baseline_mae_gco2_kwh,
       'APPROVED_COLLECTION_AGE_PROXY_BINS_NOT_PROVIDER_ISSUE_TIME'::text AS lead_time_cohort_status,
       'NOT_SPECIFIED_BY_APPROVED_ACCEPTANCE_SOURCE'::text AS minimum_sample_threshold_status,
       'NOT_IN_SCHEMA_REQUIRES_PREDECLARED_EXTERNAL_BASELINE'::text AS reference_baseline_status,
       'COLLECTION_TIME_PROXY_NOT_PROVIDER_ISSUE_TIME'::text AS lead_time_semantics,
       'CURRENT_STORED_ACTUAL_NOT_HISTORICAL_AS_OF'::text AS actual_temporal_semantics
FROM classified c
CROSS JOIN summary s
LEFT JOIN lead_time_cohort_summary l ON l.lead_time_cohort_candidate = c.lead_time_cohort_candidate
ORDER BY c.expected_row_no
)
SELECT a.*,
       100 * a.coverage AS pair_coverage_pct,
       CASE WHEN a.cohort_valid AND a.matched_pair_count > 1
            THEN a.mae_gco2_kwh END AS display_mae_gco2_kwh,
       CASE WHEN NOT a.cohort_valid THEN 'INVALID_COHORT'
            WHEN a.matched_pair_count = 0 THEN 'NO_ELIGIBLE_PAIRS'
            WHEN a.matched_pair_count = 1 THEN 'SINGLE_PAIR_NO_RELIABLE_CONCLUSION'
            ELSE 'DESCRIPTIVE_ONLY_REVIEW_SAMPLE_AND_COVERAGE'
       END AS interpretation_status
FROM asof_result a
ORDER BY a.expected_row_no;
