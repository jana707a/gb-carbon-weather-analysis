WITH params AS (
    SELECT {{start_utc}}::timestamptz AS start_utc, {{end_utc}}::timestamptz AS end_utc
),
selected_slots AS (
    SELECT s.*
    FROM ingestion_meta.day5_v07_cycle_status AS s
    JOIN params AS p ON s.slot_utc >= p.start_utc AND s.slot_utc < p.end_utc
)
SELECT slot_utc, dataset, coalesce(upper(outcome), 'PENDING') AS outcome,
       last_successful_run_utc, last_change_run_finished_utc,
       due_status, due_start_utc, due_end_utc
FROM selected_slots
ORDER BY slot_utc, dataset;
