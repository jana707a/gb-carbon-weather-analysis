-- Approval required. Run once with psql as the existing Day 5 bootstrap owner.
-- Inputs: deployment_id (private), first_slot_utc, slot_count, generation_cutover_utc.
\set ON_ERROR_STOP on
BEGIN;
SET LOCAL lock_timeout = '2s';
SET LOCAL statement_timeout = '15s';
SET LOCAL TIME ZONE 'UTC';
SET LOCAL search_path = pg_catalog;

SELECT current_database() = 'gbcw_day5_project'
       AND current_user = 'gbcw_day5_bootstrap'
       AND EXISTS (
           SELECT 1 FROM carbon_private.policy
           WHERE singleton AND deployment_id = :'deployment_id'::uuid
             AND NOT history_enabled AND active_cycle IS NULL
       )
       AND :'slot_count'::int BETWEEN 1 AND 6
       AND isfinite(:'generation_cutover_utc'::timestamptz)
       AND :'generation_cutover_utc'::timestamptz =
           date_trunc('hour', :'generation_cutover_utc'::timestamptz, 'UTC')
       AND :'first_slot_utc'::timestamptz =
           :'generation_cutover_utc'::timestamptz + interval '10 minutes'
       AS v07_target_ok
\gset
\if :v07_target_ok
\else
DO $$ BEGIN RAISE EXCEPTION 'Wrong V07 deployment, active policy, or unsupported approved schedule'; END $$;
\endif

CREATE VIEW ingestion_meta.day5_v07_cycle_status
WITH (security_barrier = true, security_invoker = false)
AS
WITH slots AS (
    SELECT slot_utc,
           date_trunc('hour', slot_utc, 'UTC') AS anchor_utc,
           greatest(:'generation_cutover_utc'::timestamptz,
                    date_trunc('hour', slot_utc, 'UTC') - interval '3 hours') AS due_start
    FROM generate_series(
        :'first_slot_utc'::timestamptz,
        :'first_slot_utc'::timestamptz + (:'slot_count'::int - 1) * interval '1 hour',
        interval '1 hour'
    ) AS schedule(slot_utc)
),
candidate_cycles AS (
    SELECT s.slot_utc, t.cycle_id,
           count(*) OVER (PARTITION BY s.slot_utc) AS matches
    FROM slots AS s
    JOIN public.ingestion_runs AS r
      ON r.started_at >= s.slot_utc AND r.started_at < s.slot_utc + interval '5 minutes'
    JOIN ingestion_meta.task_runs AS t USING (run_id)
    JOIN ingestion_meta.pipeline_cycles AS c USING (cycle_id)
    JOIN carbon_private.operations AS op ON op.run_id = t.run_id AND op.operation = 1
    WHERE t.task_key = 'carbon' AND t.dataset = 'carbon'
      AND c.job_key = 'hourly_ingestion'
      AND op.requested_start = s.anchor_utc
      AND op.requested_end = s.anchor_utc + interval '48 hours'
),
closed_cycles AS (
    SELECT cc.slot_utc, cc.cycle_id
    FROM candidate_cycles AS cc
    WHERE cc.matches = 1
      AND NOT EXISTS (SELECT 1 FROM carbon_private.policy AS p WHERE p.active_cycle = cc.cycle_id)
      AND (SELECT count(*) FROM ingestion_meta.task_outcomes AS o
           WHERE o.cycle_id = cc.cycle_id) = 3
),
cycle_data AS (
    SELECT s.slot_utc, d.dataset, o.outcome, o.reason, s.anchor_utc, s.due_start,
           t.requested_start, t.requested_end,
           CASE WHEN r.status = 'success' THEN r.finished_at END AS success_finish,
           CASE WHEN r.inserted_rows > 0 OR r.updated_rows > 0 OR EXISTS (
               SELECT 1 FROM carbon_private.operations AS op
               WHERE d.dataset = 'carbon' AND op.run_id = r.run_id AND op.snapshot_inserts > 0
           ) THEN r.finished_at END AS change_finish
    FROM slots AS s
    CROSS JOIN (VALUES ('carbon'), ('generation'), ('weather')) AS d(dataset)
    LEFT JOIN closed_cycles AS c USING (slot_utc)
    LEFT JOIN ingestion_meta.task_outcomes AS o ON o.cycle_id = c.cycle_id AND o.task_key = d.dataset
    LEFT JOIN ingestion_meta.task_runs AS t
      ON t.run_id = o.run_id AND t.cycle_id = c.cycle_id AND t.dataset = d.dataset AND t.task_key = d.dataset
    LEFT JOIN public.ingestion_runs AS r ON r.run_id = t.run_id
),
mapped AS (
    SELECT *,
           CASE WHEN dataset <> 'generation' THEN NULL
                WHEN outcome = 'not_due' AND reason = 'cutover_has_no_closed_hours'
                  AND due_start = anchor_utc THEN 'CONFIRMED_ZERO_DUE'
                WHEN due_start < anchor_utc AND requested_start = due_start AND requested_end = anchor_utc
                  AND outcome IN ('success', 'partial', 'failed') THEN 'CONFIRMED_REQUEST_WINDOW'
                ELSE 'PENDING_MAPPING'
           END AS due_status
    FROM cycle_data
)
SELECT slot_utc, dataset, outcome,
       max(success_finish) OVER through_slot AS last_successful_run_utc,
       max(change_finish) OVER through_slot AS last_change_run_finished_utc,
       due_status,
       CASE WHEN due_status IN ('CONFIRMED_ZERO_DUE', 'CONFIRMED_REQUEST_WINDOW') THEN due_start END AS due_start_utc,
       CASE WHEN due_status IN ('CONFIRMED_ZERO_DUE', 'CONFIRMED_REQUEST_WINDOW') THEN anchor_utc END AS due_end_utc
FROM mapped
WINDOW through_slot AS (PARTITION BY dataset ORDER BY slot_utc ROWS UNBOUNDED PRECEDING);

REVOKE ALL ON ingestion_meta.day5_v07_cycle_status FROM PUBLIC, gbcw_day5_bi;
GRANT SELECT ON ingestion_meta.day5_v07_cycle_status TO gbcw_day5_bi;
DO $$
BEGIN
    IF EXISTS (
        SELECT 1
        FROM pg_class AS v
        CROSS JOIN LATERAL aclexplode(v.relacl) AS acl
        WHERE v.oid = 'ingestion_meta.day5_v07_cycle_status'::regclass
          AND acl.grantee <> v.relowner
          AND (acl.grantee <> 'gbcw_day5_bi'::regrole
               OR acl.privilege_type <> 'SELECT' OR acl.is_grantable)
    ) THEN
        RAISE EXCEPTION 'Unexpected default ACL on the V07 view';
    END IF;
END
$$;
COMMIT;
