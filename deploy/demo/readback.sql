\set ON_ERROR_STOP on
BEGIN ISOLATION LEVEL REPEATABLE READ READ ONLY;
SET LOCAL statement_timeout = '5s';
SET LOCAL TIME ZONE 'UTC';

WITH slot AS (
    SELECT :'trigger_utc'::timestamptz AS triggered_at,
           :'deadline_utc'::timestamptz AS deadline_at
), candidate_cycles AS (
    SELECT DISTINCT t.cycle_id
    FROM ingestion_meta.task_runs t
    JOIN public.ingestion_runs r USING (run_id)
    CROSS JOIN slot s
    WHERE t.task_key = 'carbon'
      AND r.started_at >= s.triggered_at AND r.started_at < s.deadline_at
), tasks AS (
    SELECT o.task_key, o.outcome, o.reason, o.run_id, r.status, r.started_at, r.finished_at,
           r.inserted_rows, r.updated_rows, t.unchanged_rows, t.requested_start, t.requested_end,
           t.accepted_count, t.quarantine_failed, t.endpoint, r.source_id, source.source_name, t.observed_at
    FROM candidate_cycles
    JOIN ingestion_meta.task_outcomes o USING (cycle_id)
    LEFT JOIN public.ingestion_runs r USING (run_id)
    LEFT JOIN ingestion_meta.task_runs t USING (run_id)
    LEFT JOIN public.data_sources source ON source.source_id = r.source_id
), dispatches AS (
    SELECT t.task_key, f.run_id, f.operation, f.attempt, l.city, f.weather_location_id, f.provider,
           f.started_at, f.finished_at, f.call_at, f.receipt_at, f.outcome, f.http_status, f.response_sha256
    FROM tasks t
    JOIN ingestion_meta.fetch_attempts f USING (run_id)
    LEFT JOIN public.locations l ON l.location_id = f.weather_location_id
), receipt_documents AS (
    SELECT t.task_key, r.run_id, r.operation, r.attempt, r.receipt_sha256, r.document
    FROM tasks t JOIN carbon_private.lineage_receipts r USING (run_id)
    UNION ALL
    SELECT t.task_key, r.run_id, r.operation, r.attempt, r.receipt_sha256, r.document
    FROM tasks t JOIN dataset_lineage_private.receipts r USING (run_id)
), effects AS (
    SELECT r.task_key, r.run_id, r.operation, r.attempt, item.doc,
           coalesce(item.doc->>'fact_id', item.doc->>'intensity_id')::bigint AS fact_id
    FROM receipt_documents r
    CROSS JOIN LATERAL jsonb_array_elements(r.document->'records') AS item(doc)
), field_effects AS (
    SELECT e.*, f.doc AS field_doc, f.doc->>'field' AS field
    FROM effects e
    CROSS JOIN LATERAL jsonb_array_elements(e.doc->'fields') AS f(doc)
), assignments AS (
    SELECT f.* FROM field_effects f
    WHERE f.field_doc->>'decision' IN ('ASSIGNED_ON_INSERT','EFFECTIVE_CHANGE')
), receipt_fields AS (
    SELECT a.task_key, a.run_id, a.operation, a.attempt,
           count(*) FILTER (WHERE a.doc->'new'->>a.field IS NOT NULL) AS assigned_nonnull,
           bool_and(CASE WHEN a.task_key = 'carbon' THEN EXISTS (
               SELECT 1 FROM carbon_private.lineage_origins o
               JOIN public.carbon_intensity c USING (intensity_id)
               WHERE to_jsonb(c)->a.field IS NOT DISTINCT FROM a.doc->'new'->a.field
                 AND (o.intensity_id,o.field,o.run_id,o.operation,o.attempt)
                     = (a.fact_id,a.field,a.run_id,a.operation,a.attempt)
           ) ELSE EXISTS (
               SELECT 1 FROM dataset_lineage_private.origins o
               LEFT JOIN public.generation_mix g ON o.dataset = 'generation' AND g.generation_id = o.fact_id
               LEFT JOIN public.weather_hourly w ON o.dataset = 'weather' AND w.weather_id = o.fact_id
               WHERE (CASE WHEN o.dataset = 'generation' THEN to_jsonb(g)->a.field
                           WHEN o.dataset = 'weather' THEN to_jsonb(w)->a.field END)
                     IS NOT DISTINCT FROM a.doc->'new'->a.field
                 AND (o.dataset,o.fact_id,o.field,o.run_id,o.operation,o.attempt)
                     = (a.task_key,a.fact_id,a.field,a.run_id,a.operation,a.attempt)
           ) END) AS assignments_match_origins
    FROM assignments a
    GROUP BY a.task_key, a.run_id, a.operation, a.attempt
), receipt_stats AS (
    SELECT task_key, run_id, operation, attempt,
           count(*) AS records,
           count(*) FILTER (WHERE doc->>'outcome' = 'INSERT') AS inserted,
           count(*) FILTER (WHERE doc->>'outcome' = 'UPDATE') AS updated,
           count(*) FILTER (WHERE doc->>'outcome' = 'NO_OP') AS unchanged,
           count(*) FILTER (WHERE doc->>'snapshot_outcome' = 'INSERTED') AS snapshot_inserts
    FROM effects GROUP BY task_key, run_id, operation, attempt
), receipts AS (
    SELECT r.task_key, r.run_id, r.operation, r.attempt, r.receipt_sha256,
           encode(sha256(convert_to(r.document::text,'UTF8')),'hex') AS recomputed_receipt_sha256,
           r.document->'version' AS version, r.document->>'status' AS status,
           jsonb_build_object(
               'run_id', r.document->'binding'->'run_id',
               'operation', r.document->'binding'->'operation',
               'attempt', r.document->'binding'->'attempt',
               'cycle_id', r.document->'binding'->'cycle_id',
               'deployment_id', r.document->'binding'->'deployment_id',
               'response_sha256', r.document->'binding'->'response_sha256',
               'dataset', r.document->'binding'->'dataset',
               'location_id', r.document->'binding'->'location_id',
               'source_id', r.document->'binding'->'source_id',
               'received_at', r.document->'binding'->'received_at',
               'collected_at', r.document->'binding'->'collected_at',
               'mode', r.document->'binding'->'mode'
           ) AS binding,
           coalesce(s.records,0) AS records, coalesce(s.inserted,0) AS inserted,
           coalesce(s.updated,0) AS updated, coalesce(s.unchanged,0) AS unchanged,
           coalesce(s.snapshot_inserts,0) AS snapshot_inserts,
           coalesce(f.assigned_nonnull,0) AS assigned_nonnull,
           coalesce(f.assignments_match_origins,true) AS assignments_match_origins
    FROM receipt_documents r
    LEFT JOIN receipt_stats s USING (task_key,run_id,operation,attempt)
    LEFT JOIN receipt_fields f USING (task_key,run_id,operation,attempt)
), eligible_generation AS (
    SELECT to_char(g.period_start, 'YYYY-MM-DD"T"HH24:MI:SS"Z"') AS "from",
           to_char(g.period_end, 'YYYY-MM-DD"T"HH24:MI:SS"Z"') AS "to",
           f.fuel_code AS fuel, g.percentage, g.generation_id,
           o.run_id AS origin_run_id, o.operation AS origin_operation, o.attempt AS origin_attempt,
           x.run_id AS observation_run_id, x.operation AS observation_operation,
           x.attempt AS observation_attempt, x.doc->>'outcome' AS row_effect,
           x.field_doc->>'decision' AS field_effect, x.field_doc->>'source_path' AS source_path,
           x.doc->'new'->'percentage' AS observed_percentage
    FROM tasks t
    JOIN public.generation_mix g
      ON g.source_id = t.source_id AND g.period_start >= t.requested_start AND g.period_end <= t.requested_end
    JOIN public.fuel_types f USING (fuel_id)
    LEFT JOIN dataset_lineage_private.origins o
      ON o.dataset = 'generation' AND o.fact_id = g.generation_id AND o.field = 'percentage'
    LEFT JOIN field_effects x
      ON x.task_key = 'generation' AND x.fact_id = g.generation_id AND x.field = 'percentage'
    WHERE t.task_key = 'generation'
)
SELECT jsonb_build_object(
    'database', current_database(), 'login', session_user,
    'deployment_id', p.deployment_id, 'history_enabled', p.history_enabled,
    'latch_clear', p.active_cycle IS NULL AND p.active_pid IS NULL
                   AND p.active_login IS NULL AND p.anchor IS NULL,
    'read_at', statement_timestamp(), 'trigger_utc', s.triggered_at, 'deadline_utc', s.deadline_at,
    'cycle_ids', coalesce((SELECT jsonb_agg(cycle_id) FROM candidate_cycles), '[]'::jsonb),
    'history_operation', (SELECT o.status FROM tasks t JOIN carbon_private.operations o USING (run_id)
                          WHERE t.task_key = 'carbon' AND o.operation = 2),
    'outcomes', coalesce((SELECT jsonb_agg(to_jsonb(t) ORDER BY task_key) FROM tasks t), '[]'::jsonb),
    'dispatches', coalesce((SELECT jsonb_agg(to_jsonb(d) ORDER BY run_id,operation,attempt)
                            FROM dispatches d), '[]'::jsonb),
    'receipts', coalesce((SELECT jsonb_agg(to_jsonb(r) ORDER BY run_id,operation) FROM receipts r), '[]'::jsonb),
    'generation_rows', coalesce((SELECT jsonb_agg(to_jsonb(g) ORDER BY "from", fuel)
                                 FROM eligible_generation g), '[]'::jsonb)
)
FROM carbon_private.policy p CROSS JOIN slot s WHERE p.singleton;
COMMIT;
