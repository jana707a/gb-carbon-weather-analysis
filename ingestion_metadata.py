"""S3 runtime-linked declared lineage and durable rejected-input capture."""

from contextlib import contextmanager
from datetime import datetime, timezone
from decimal import Decimal
import json
import re
from uuid import uuid4

import psycopg
from psycopg.types.json import Jsonb

from validation_schemas import PayloadValidationError


VERSION = "s3-v1"
JOB = "hourly_ingestion"
PREREQUISITES = {"carbon": None, "generation": "carbon", "weather": "generation"}
SOURCES = {
    "carbon": ("carbon_intensity", "https://api.carbonintensity.org.uk/intensity/{from}/fw48h"),
    "generation": ("carbon_intensity", "https://api.carbonintensity.org.uk/generation/{from}/{to}"),
    "weather": ("open_meteo", "https://api.open-meteo.com/v1/forecast"),
}
PAYLOAD_FIELDS = frozenset("""
    data from to intensity forecast actual index generationmix fuel perc latitude longitude
    utc_offset_seconds hourly_units hourly time wind_speed_80m wind_direction_80m wind_speed_180m
    wind_direction_180m sunshine_duration
""".split())
LABELS = frozenset("""
    biomass coal imports gas nuclear other hydro solar wind very low moderate high veryhigh verylow km/h ° s
""".split())
SAFE_VALUE = re.compile(
    r"(?:-?\d{1,16}(?:\.\d{1,16})?|\d{4}-\d{2}-\d{2}T\d{2}:\d{2}"
    r"(?::\d{2}(?:\.\d{1,6})?)?(?:Z|[+-]\d{2}:\d{2})?)\Z", re.ASCII
)


def bounded_payload(raw):
    """Retain a projected JSON excerpt, redacting unknown keys and arbitrary text."""
    truncated = False
    budget = 6400

    def project(value, depth=0):
        nonlocal budget, truncated
        budget -= 24
        if depth > 7 or budget <= 0:
            truncated = True
            return {"omitted": True}
        if isinstance(value, dict):
            result = {}
            for key, item in value.items():
                if budget <= 0:
                    truncated = True
                    break
                if key in PAYLOAD_FIELDS:
                    budget -= len(key)
                    result[key] = project(item, depth + 1)
                else:
                    truncated = True
            return result
        if isinstance(value, list):
            result = []
            for item in value:
                if budget <= 0:
                    truncated = True
                    break
                result.append(project(item, depth + 1))
            return result
        if value is None or type(value) is bool:
            return value
        if type(value) is int and abs(value) <= 10**16:
            return value
        if type(value) in (Decimal, float, str):
            text = str(value)
            if text in LABELS or SAFE_VALUE.fullmatch(text):
                budget -= len(text)
                return text
        truncated = True
        return {"redacted_type": type(value).__name__}

    excerpt = project(raw)
    return {"excerpt": excerpt}, truncated


class QuarantineUnavailable(RuntimeError):
    """Rejected inputs could not be committed to their durable sink."""


class TaskRun:
    def __init__(self, config, run_id, dataset, endpoint, requested_start, requested_end, cycle_id):
        self.config = config
        self.cycle_id = cycle_id
        self.fetch_deadline = None
        self.fetch_count = 0
        self.partial = False
        self.run_id = run_id
        self.dataset = dataset
        self.endpoint = endpoint
        self.requested_start = requested_start
        self.requested_end = requested_end
        self.observed_at = None
        self.coverage = None
        self.provenance = []
        self.payload = None
        self.accepted = None

    def fetch_operation(self, now, budget):
        if self.fetch_deadline is None:
            self.fetch_deadline = now + budget
        self.fetch_count += 1
        return self.fetch_deadline, self.fetch_count

    def start_attempt(self, operation, attempt):
        provider = "Open-Meteo" if self.dataset == "weather" else "NESO"
        with psycopg.connect(**self.config) as conn:
            conn.execute(
                """
                INSERT INTO ingestion_meta.fetch_attempts (run_id, operation, attempt, provider)
                VALUES (%s, %s, %s, %s)
                """,
                (self.run_id, operation, attempt, provider),
            )

    def end_attempt(self, operation, attempt, outcome, status, reason, delay):
        with psycopg.connect(**self.config) as conn:
            conn.execute(
                """
                UPDATE ingestion_meta.fetch_attempts
                SET finished_at = clock_timestamp(), outcome = %s,
                    http_status = %s, reason = %s, delay_seconds = %s
                WHERE run_id = %s AND operation = %s AND attempt = %s
                """,
                (outcome, status, reason, delay, self.run_id, operation, attempt),
            )

    def received(self, payload, at=None):
        self.payload = payload
        self.observed_at = at if at is not None else datetime.now(timezone.utc)

    def quarantine(self, entries):
        projected = [(scope, reason, *bounded_payload(payload)) for scope, reason, payload in entries]
        if not projected:
            return
        try:
            with psycopg.connect(**self.config) as conn:
                with conn.cursor() as cursor:
                    cursor.executemany(
                        """
                        INSERT INTO ingestion_meta.quarantine (run_id, scope, reason, payload, truncated)
                        VALUES (%s, %s, %s, %s, %s)
                        """,
                        [
                            (self.run_id, scope, reason, Jsonb(payload), truncated)
                            for scope, reason, payload, truncated in projected
                        ],
                    )
        except psycopg.Error as exc:
            raise QuarantineUnavailable("Rejected evidence could not be committed") from exc

    def _finish(self, conn, status, inserted, updated, error=None):
        unchanged = self.accepted - inserted - updated if status == "success" else None
        observed = self.observed_at
        if observed is not None and (not isinstance(observed, datetime) or observed.utcoffset() is None):
            observed = None
        conn.execute(
            """
            UPDATE ingestion_meta.task_runs
            SET endpoint = %s, requested_start = %s, requested_end = %s,
                observed_at = %s, returned_coverage = %s, provenance = %s,
                accepted_count = %s, unchanged_rows = %s, quarantine_failed = %s
            WHERE run_id = %s
            """,
            (
                self.endpoint, self.requested_start, self.requested_end, observed,
                Jsonb(self.coverage) if self.coverage is not None else None,
                Jsonb(self.provenance) if self.provenance else None,
                self.accepted, unchanged, isinstance(error, QuarantineUnavailable), self.run_id,
            ),
        )
        # Diagnostic text is restricted to our controlled validation category or exception class.
        reason = None if error is None else (
            str(error) if isinstance(error, PayloadValidationError) else type(error).__name__
        )
        updated_run = conn.execute(
            """
            UPDATE public.ingestion_runs
            SET status = %s, finished_at = clock_timestamp(), inserted_rows = %s,
                updated_rows = %s, error_message = %s
            WHERE run_id = %s AND status = 'running'
            """,
            (status, inserted, updated, reason, self.run_id),
        )
        if updated_run.rowcount != 1:
            raise RuntimeError("Expected running ingestion status")

        outcome = "partial" if status == "success" and self.partial else status
        _outcome(conn, self.cycle_id, self.dataset, outcome, self.run_id, reason)


    def success(self, conn, accepted, inserted, updated):
        self.accepted = accepted
        if self.observed_at is None:
            raise RuntimeError("A successful run requires an observation timestamp")
        self._finish(conn, "success", inserted, updated)

    def fail(self, error):
        try:
            with psycopg.connect(**self.config) as conn:
                self._finish(conn, "failed", 0, 0, error)
        except Exception:
            error.add_note("Failed ingestion status could not be persisted")


def _outcome(conn, cycle_id, dataset, status, run_id, reason):
    conn.execute(
        """
        INSERT INTO ingestion_meta.task_outcomes (cycle_id, task_key, run_id, outcome, prerequisite, reason)
        VALUES (%s, %s, %s, %s, %s, %s)
        """,
        (cycle_id, dataset, run_id, status, PREREQUISITES[dataset], reason),
    )


def record_unrun_tasks(config, cycle_id, datasets, status, reason):
    if not datasets:
        return
    with psycopg.connect(**config) as conn:
        conn.execute(
            "INSERT INTO ingestion_meta.pipeline_cycles VALUES (%s, %s) ON CONFLICT DO NOTHING",
            (cycle_id, JOB),
        )
        for dataset in datasets:
            _outcome(conn, cycle_id, dataset, status, None, reason)


@contextmanager
def task_run(config, dataset, cycle_id=None, *, requested_start=None, requested_end=None):
    source, endpoint = SOURCES[dataset]
    cycle_id = cycle_id if cycle_id is not None else uuid4()
    with psycopg.connect(**config) as conn:
        conn.execute(
            "INSERT INTO ingestion_meta.pipeline_cycles VALUES (%s, %s) ON CONFLICT DO NOTHING",
            (cycle_id, JOB),
        )
        run_id, = conn.execute(
            """
            INSERT INTO public.ingestion_runs (source_id, status)
            SELECT source_id, 'running' FROM public.data_sources WHERE source_name = %s
            RETURNING run_id
            """,
            (source,),
        ).fetchone()
        conn.execute(
            """
            INSERT INTO ingestion_meta.task_runs
            (run_id, cycle_id, task_key, dataset, mapping_version, validation_version,
             endpoint, requested_start, requested_end)
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)
            """,
            (
                run_id, cycle_id, dataset, dataset, VERSION,
                "weather-pandera-v2" if dataset == "weather" else "s2-pandera-v1",
                endpoint, requested_start, requested_end,
            ),
        )

    run = TaskRun(config, run_id, dataset, endpoint, requested_start, requested_end, cycle_id)
    try:
        yield run
    except PayloadValidationError as error:
        try:
            run.quarantine([("batch", str(error), run.payload)])
        except QuarantineUnavailable as unavailable:
            run.fail(unavailable)
            raise unavailable from error
        run.fail(error)
        raise
    except Exception as error:
        run.fail(error)
        raise
