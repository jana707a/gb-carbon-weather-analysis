\set ON_ERROR_STOP on
BEGIN ISOLATION LEVEL REPEATABLE READ READ ONLY;
SET LOCAL statement_timeout = '5s';
SET LOCAL TIME ZONE 'UTC';

WITH slot AS (
    SELECT :'trigger_utc'::timestamptz AS trigger_utc, :'deadline_utc'::timestamptz AS deadline_utc
), cycles AS (
    SELECT t.cycle_id
    FROM ingestion_meta.task_runs t
    JOIN public.ingestion_runs r USING (run_id)
    CROSS JOIN slot s
    WHERE t.task_key = 'carbon' AND r.started_at >= s.trigger_utc AND r.started_at < s.deadline_utc
), selected AS (
    SELECT cycle_id FROM cycles WHERE (SELECT count(*) FROM cycles) = 1
), runs AS (
    SELECT t.run_id, t.task_key, t.cycle_id, r.status, r.started_at, r.finished_at, t.accepted_count,
           r.inserted_rows, r.updated_rows, t.unchanged_rows, t.quarantine_failed
    FROM selected
    JOIN ingestion_meta.task_runs t USING (cycle_id)
    JOIN public.ingestion_runs r USING (run_id)
), quarantine AS (
    SELECT q.rejection_id, q.run_id, q.scope, q.carbon_operation, q.carbon_attempt, q.rejected_at
    FROM runs JOIN ingestion_meta.quarantine q USING (run_id)
    ORDER BY q.rejection_id LIMIT 257
)
SELECT jsonb_build_object(
    'database',current_database(), 'login',session_user, 'deployment_id',p.deployment_id,
    'transaction_read_only',current_setting('transaction_read_only'),
    'transaction_isolation',current_setting('transaction_isolation'),
    'statement_timeout',current_setting('statement_timeout'),
    'read_at',statement_timestamp(), 'trigger_utc',s.trigger_utc, 'deadline_utc',s.deadline_utc,
    'history_enabled',p.history_enabled, 'active_cycle',p.active_cycle,
    'latch_clear',p.active_cycle IS NULL AND p.active_pid IS NULL AND p.active_login IS NULL AND p.anchor IS NULL,
    'cycle_match_count',(SELECT count(*) FROM cycles),
    'cycle_id',(SELECT cycle_id FROM selected),
    'runs',coalesce((SELECT jsonb_agg(to_jsonb(r) ORDER BY run_id) FROM runs r),'[]'::jsonb),
    'outcomes',coalesce((SELECT jsonb_agg(jsonb_build_object(
        'run_id',o.run_id,'task_key',o.task_key,'cycle_id',o.cycle_id,'outcome',o.outcome,'recorded_at',o.recorded_at)
        ORDER BY o.task_key) FROM selected JOIN ingestion_meta.task_outcomes o USING(cycle_id)),'[]'::jsonb),
    'carbon_operations',coalesce((SELECT jsonb_agg(jsonb_build_object(
        'run_id',o.run_id,'operation',o.operation,'status',o.status,'accepted_attempt',o.accepted_attempt)
        ORDER BY o.run_id,o.operation) FROM runs JOIN carbon_private.operations o USING(run_id)),'[]'::jsonb),
    'attempts',coalesce((SELECT jsonb_agg(jsonb_build_object(
        'run_id',a.run_id,'operation',a.operation,'attempt',a.attempt,'weather_location_id',a.weather_location_id,
        'city',l.city,'state',a.outcome,'http_status',a.http_status,'call_at',a.call_at,'receipt_at',a.receipt_at,
        'response_sha256',a.response_sha256,'started_at',a.started_at,'finished_at',a.finished_at)
        ORDER BY a.run_id,a.operation,a.attempt)
        FROM runs JOIN ingestion_meta.fetch_attempts a USING(run_id)
        LEFT JOIN public.locations l ON l.location_id = a.weather_location_id),'[]'::jsonb),
    'receipts',coalesce((SELECT jsonb_agg(to_jsonb(r) ORDER BY r.run_id,r.operation,r.attempt) FROM (
        SELECT r.run_id,r.operation,r.attempt,r.receipt_sha256,'carbon' AS dataset
        FROM runs JOIN carbon_private.lineage_receipts r USING(run_id)
        UNION ALL
        SELECT r.run_id,r.operation,r.attempt,r.receipt_sha256,t.task_key
        FROM runs t JOIN dataset_lineage_private.receipts r USING(run_id)
    ) r),'[]'::jsonb),
    'quarantine',coalesce((SELECT jsonb_agg(to_jsonb(q) ORDER BY q.rejection_id) FROM quarantine q),'[]'::jsonb)
)
FROM carbon_private.policy p CROSS JOIN slot s WHERE p.singleton;
COMMIT;
