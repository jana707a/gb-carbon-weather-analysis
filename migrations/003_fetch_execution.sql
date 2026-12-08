-- S4 version 003. Apply after S3 metadata and grants.
BEGIN;
CREATE TABLE ingestion_meta.fetch_attempts (
    run_id BIGINT NOT NULL REFERENCES ingestion_meta.task_runs(run_id),
    operation SMALLINT NOT NULL CHECK (operation > 0),
    attempt SMALLINT NOT NULL CHECK (attempt IN (1, 2)),
    provider TEXT NOT NULL CHECK (provider IN ('NESO', 'Open-Meteo')),
    started_at TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp(),
    finished_at TIMESTAMPTZ,
    http_status INTEGER,
    outcome TEXT NOT NULL DEFAULT 'started'
        CHECK (outcome IN ('started','received','retry','deferred','exhausted','permanent','budget_exceeded')),
    reason TEXT,
    delay_seconds DOUBLE PRECISION CHECK (delay_seconds >= 0),
    PRIMARY KEY (run_id, operation, attempt)
);
CREATE TABLE ingestion_meta.task_outcomes (
    cycle_id UUID NOT NULL REFERENCES ingestion_meta.pipeline_cycles(cycle_id),
    task_key TEXT NOT NULL CHECK (task_key IN ('carbon','generation','weather')),
    run_id BIGINT UNIQUE REFERENCES ingestion_meta.task_runs(run_id),
    outcome TEXT NOT NULL CHECK (outcome IN ('success','partial','failed','skipped','not_due')),
    prerequisite TEXT,
    reason TEXT,
    recorded_at TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp(),
    PRIMARY KEY (cycle_id, task_key),
    CHECK ((run_id IS NULL) = (outcome IN ('skipped','not_due')))
);
REVOKE ALL ON ingestion_meta.fetch_attempts, ingestion_meta.task_outcomes FROM PUBLIC;
GRANT SELECT, INSERT, UPDATE ON ingestion_meta.fetch_attempts TO gb_collector;
GRANT INSERT ON ingestion_meta.task_outcomes TO gb_collector;
COMMIT;
