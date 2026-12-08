WITH params AS (
    SELECT {{start_utc}}::timestamptz AS start_utc, {{end_utc}}::timestamptz AS end_utc
),
selected_slots AS (
    SELECT s.*
    FROM ingestion_meta.day5_v07_cycle_status AS s
    JOIN params AS p ON s.slot_utc >= p.start_utc AND s.slot_utc < p.end_utc
    WHERE s.dataset = 'generation'
),
slot_counts AS (
    SELECT count(*) AS selected_slots,
           count(*) FILTER (WHERE due_status IN ('CONFIRMED_ZERO_DUE', 'CONFIRMED_REQUEST_WINDOW')) AS confirmed_slots,
           count(*) FILTER (WHERE due_status = 'PENDING_MAPPING') AS pending_slots
    FROM selected_slots
),
due_hours AS (
    SELECT DISTINCT due.hour_utc
    FROM selected_slots AS s
    CROSS JOIN params AS p
    CROSS JOIN LATERAL generate_series(
        greatest(s.due_start_utc, p.start_utc),
        least(s.due_end_utc, p.end_utc) - interval '1 hour',
        interval '1 hour'
    ) AS due(hour_utc)
    WHERE s.due_status = 'CONFIRMED_REQUEST_WINDOW'
),
owner_generation AS (
    {{generation_hour_fuel}}
),
approved_fuels(fuel_code) AS (
    VALUES ('biomass'), ('coal'), ('imports'), ('gas'), ('nuclear'), ('other'), ('hydro'), ('solar'), ('wind')
),
counts AS (
    SELECT f.fuel_code, count(h.hour_utc) AS expected,
           count(h.hour_utc) FILTER (WHERE g.interval_count > 0) AS stored,
           count(h.hour_utc) FILTER (WHERE g.share_pct IS NOT NULL) AS usable
    FROM approved_fuels AS f
    LEFT JOIN due_hours AS h ON true
    LEFT JOIN owner_generation AS g USING (hour_utc, fuel_code)
    GROUP BY f.fuel_code
)
SELECT c.fuel_code,
       CASE WHEN s.confirmed_slots = 0 THEN 'PENDING_MAPPING'
            WHEN s.pending_slots > 0 THEN 'CONFIRMED_SLOTS_ONLY'
            ELSE 'ALL_SELECTED_SLOTS_CONFIRMED' END AS coverage_basis,
       s.confirmed_slots, s.pending_slots,
       CASE WHEN s.confirmed_slots > 0 THEN c.expected END AS expected_count,
       CASE WHEN s.confirmed_slots > 0 THEN c.stored END AS stored_count,
       CASE WHEN s.confirmed_slots > 0 THEN c.usable END AS usable_count,
       CASE WHEN s.confirmed_slots > 0 THEN c.expected - c.stored END AS missing_count,
       CASE WHEN s.confirmed_slots > 0 THEN c.stored - c.usable END AS stored_unusable_count,
       CASE WHEN s.confirmed_slots > 0 THEN c.expected - c.usable END AS unusable_or_missing_count,
       CASE WHEN s.confirmed_slots > 0 THEN 100.0 * c.usable / nullif(c.expected, 0) END AS coverage_pct,
       CASE WHEN s.confirmed_slots = 0 THEN 'PENDING_MAPPING'
            WHEN c.expected = 0 THEN 'N/A'
            WHEN c.stored = 0 THEN 'NO_DATA'
            WHEN c.usable = c.expected THEN 'COMPLETE'
            ELSE 'PARTIAL' END AS coverage_status
FROM counts AS c
CROSS JOIN slot_counts AS s
WHERE s.selected_slots > 0
[[AND c.fuel_code = {{fuel_type}}]]
ORDER BY c.fuel_code;
