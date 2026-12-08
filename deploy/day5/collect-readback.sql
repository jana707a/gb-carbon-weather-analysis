BEGIN ISOLATION LEVEL REPEATABLE READ READ ONLY;

WITH slot AS (
    SELECT :'slot'::timestamptz AS start_at
), ids AS (
    SELECT DISTINCT t.cycle_id
    FROM ingestion_meta.task_runs t JOIN public.ingestion_runs r USING (run_id)
    CROSS JOIN slot
    WHERE r.started_at >= slot.start_at AND r.started_at < slot.start_at + interval '5 minutes'
), outcomes AS (
    SELECT o.task_key, o.outcome, o.reason, o.run_id, r.status, r.finished_at,
           r.inserted_rows, r.updated_rows, t.requested_start, t.requested_end,
           t.accepted_count, t.returned_coverage, t.quarantine_failed
    FROM ids JOIN ingestion_meta.task_outcomes o USING (cycle_id)
    LEFT JOIN public.ingestion_runs r USING (run_id)
    LEFT JOIN ingestion_meta.task_runs t USING (run_id)
), attempts AS (
    SELECT t.task_key, a.run_id, a.operation, a.attempt, l.city, a.provider,
           a.call_at, a.receipt_at, a.outcome, a.http_status
    FROM ids JOIN ingestion_meta.task_runs t USING (cycle_id)
    JOIN ingestion_meta.fetch_attempts a USING (run_id)
    LEFT JOIN public.locations l ON l.location_id = a.weather_location_id
), receipts AS (
    SELECT t.task_key, r.run_id, r.operation, r.attempt, r.receipt_sha256
    FROM ids JOIN ingestion_meta.task_runs t USING (cycle_id)
    JOIN carbon_private.lineage_receipts r USING (run_id)
    UNION ALL
    SELECT t.task_key, r.run_id, r.operation, r.attempt, r.receipt_sha256
    FROM ids JOIN ingestion_meta.task_runs t USING (cycle_id)
    JOIN dataset_lineage_private.receipts r USING (run_id)
), carbon_hours AS (
    SELECT h.hour,
           count(c.intensity_id) AS stored,
           count(c.forecast_value) AS forecast,
           count(c.actual_value) AS actual
    FROM slot
    CROSS JOIN LATERAL generate_series(
        date_trunc('hour', slot.start_at, 'UTC'),
        date_trunc('hour', slot.start_at, 'UTC') + interval '47 hours', interval '1 hour'
    ) AS h(hour)
    LEFT JOIN public.carbon_intensity c ON c.source_id = (SELECT source_id FROM public.data_sources WHERE source_name='carbon_intensity')
      AND c.period_start IN (h.hour, h.hour + interval '30 minutes')
      AND c.period_end = c.period_start + interval '30 minutes'
    GROUP BY h.hour
), closed_hours AS (
    SELECT h.hour
    FROM slot CROSS JOIN LATERAL generate_series(
        '2026-12-03T08:00Z'::timestamptz,
        date_trunc('hour',slot.start_at,'UTC') - interval '1 hour',
        interval '1 hour'
    ) h(hour)
), generation_fuels AS (
    SELECT h.hour, g.fuel_id,
           sum(least(g.period_end,h.hour+interval '1 hour') - greatest(g.period_start,h.hour)) AS minutes_total,
           range_agg(tstzrange(greatest(g.period_start,h.hour),least(g.period_end,h.hour+interval '1 hour'),'[)')) AS span
    FROM closed_hours h JOIN public.generation_mix g
      ON g.period_start < h.hour+interval '1 hour' AND g.period_end > h.hour
     AND g.source_id = (SELECT source_id FROM public.data_sources WHERE source_name='carbon_intensity')
    GROUP BY h.hour,g.fuel_id
), usable_generation AS (
    SELECT hour FROM generation_fuels
    GROUP BY hour
    HAVING count(*)=9 AND bool_and(minutes_total=interval '1 hour'
       AND span=tstzmultirange(tstzrange(hour,hour+interval '1 hour','[)')))
), pairs AS (
    SELECT l.city, count(g.hour) FILTER (WHERE w.wind_speed_80m IS NOT NULL) AS wind_80_pairs,
           count(g.hour) FILTER (WHERE w.wind_speed_180m IS NOT NULL) AS wind_180_pairs,
           count(g.hour) FILTER (WHERE n.sunshine_duration_seconds IS NOT NULL) AS sunshine_pairs
    FROM public.locations l CROSS JOIN public.data_sources s
    LEFT JOIN usable_generation g ON TRUE
    LEFT JOIN public.weather_hourly w ON w.location_id=l.location_id AND w.source_id=s.source_id AND w.valid_at=g.hour
    LEFT JOIN public.weather_hourly n ON n.location_id=l.location_id AND n.source_id=s.source_id
        AND n.valid_at=g.hour+interval '1 hour'
    WHERE s.source_name='open_meteo'
    GROUP BY l.city
), weather AS (
    SELECT l.city, count(w.weather_id) AS stored, count(w.wind_speed_80m) AS wind_80,
           count(w.wind_speed_180m) AS wind_180, count(w.wind_direction_80m) AS direction_80,
           count(w.wind_direction_180m) AS direction_180, count(w.sunshine_duration_seconds) AS sunshine
    FROM public.locations l CROSS JOIN public.data_sources s CROSS JOIN slot
    LEFT JOIN public.weather_hourly w ON w.location_id=l.location_id AND w.source_id=s.source_id
       AND w.valid_at >=date_trunc('hour',slot.start_at,'UTC')
       AND w.valid_at <date_trunc('hour',slot.start_at,'UTC')+interval '48 hours'
    WHERE s.source_name='open_meteo'
    GROUP BY l.city
)
SELECT jsonb_build_object(
    'cycle_ids', coalesce((SELECT jsonb_agg(cycle_id) FROM ids),'[]'::jsonb),
    'history_operation', (SELECT status FROM ids JOIN ingestion_meta.task_runs t USING (cycle_id)
        JOIN carbon_private.operations o USING (run_id) WHERE t.task_key='carbon' AND o.operation=2 LIMIT 1),
    'outcomes', coalesce((SELECT jsonb_agg(to_jsonb(o) ORDER BY task_key) FROM outcomes o),'[]'::jsonb),
    'attempts', coalesce((SELECT jsonb_agg(to_jsonb(a) ORDER BY run_id,operation,attempt) FROM attempts a),'[]'::jsonb),
    'receipts', coalesce((SELECT jsonb_agg(to_jsonb(r) ORDER BY run_id,operation) FROM receipts r),'[]'::jsonb),
    'carbon', (SELECT jsonb_build_object('expected_half_hours',96,'stored_half_hours',sum(stored),
        'forecast_usable_half_hours',sum(forecast),'actual_usable_half_hours',sum(actual),
        'forecast_complete_hours',count(*) FILTER (WHERE forecast=2),
        'actual_complete_hours',count(*) FILTER (WHERE actual=2)) FROM carbon_hours),
    'generation', jsonb_build_object('expected_closed_hours',(SELECT count(*) FROM closed_hours),
        'usable_closed_hours',(SELECT count(*) FROM usable_generation)),
    'weather', (SELECT jsonb_agg(to_jsonb(w) ORDER BY city) FROM weather w),
    'pairs', (SELECT jsonb_agg(to_jsonb(p) ORDER BY city) FROM pairs p)
);

COMMIT;
