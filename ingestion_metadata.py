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


@contextmanager
def transaction(config, session=None):
    """Use a short transaction on the existing cycle session when supplied."""
    if session is None:
        with psycopg.connect(**config) as conn:
            yield conn
    else:
        with session.transaction():
            yield session


class TaskRun:
    def __init__(self, config, run_id, dataset, endpoint, requested_start, requested_end, cycle_id, *, session=None):
        self.config = config
        self.session = session
        self.cycle_id = cycle_id
        self.fetch_deadline = None
        self.fetch_count = 0
        self.fetch_location_id = None
        self.received_attempt = None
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

    def transaction(self):
        return transaction(self.config, self.session)

    def fetch_operation(self, now, budget):
        if self.fetch_deadline is None:
            self.fetch_deadline = now + budget
        self.fetch_count += 1
        self.received_attempt = None
        return self.fetch_deadline, self.fetch_count

    def start_attempt(self, operation, attempt):
        self.record_attempt(operation, attempt, "started", None, None, None)

    def record_attempt(self, operation, attempt, outcome, status, reason, delay, *,
                       call_at=None, receipt_at=None, response_sha256=None):
        with self.transaction() as conn:
            conn.execute(
                """SELECT ingestion_meta.dataset_lineage_attempt(
                    %s,%s::smallint,%s::smallint,%s::smallint,%s,%s,%s,%s,%s,%s,%s)""",
                (self.run_id, operation, attempt, self.fetch_location_id, outcome,
                 status, reason, delay, call_at, receipt_at, response_sha256),
            )
        if outcome == "received":
            self.received_attempt = (operation, attempt)

    def apply_dataset(self, batches):
        self.accepted = sum(len(batch["rows"]) for batch in batches)
        if self.observed_at is None:
            raise RuntimeError("A managed dataset write requires an observation")
        arguments = (self.dataset, self.run_id, Jsonb(batches), Jsonb({
            "endpoint": self.endpoint,
            "observed_at": self.observed_at.isoformat(),
            "coverage": self.coverage,
            "provenance": self.provenance or None,
            "partial": self.partial,
        }))
        known_seals = None
        try:
            with self.transaction() as conn:
                inserted, updated, known_seals = conn.execute(
                    "SELECT * FROM ingestion_meta.dataset_lineage_apply(%s,%s,%s,%s)", arguments
                ).fetchone()
                if len(known_seals) != len(batches) or any(
                    (seal["operation"], seal["attempt"]) != (batch["operation"], batch["attempt"])
                    for seal, batch in zip(known_seals, batches, strict=True)
                ):
                    raise RuntimeError("Authoritative dataset seals do not match the accepted attempts")
        except (psycopg.OperationalError, psycopg.InterfaceError) as error:
            try:
                with psycopg.connect(**self.config, options="-c default_transaction_read_only=on") as reader:
                    committed, = reader.execute(
                        "SELECT ingestion_meta.dataset_lineage_readback(%s,%s)",
                        (self.run_id, Jsonb(batches)),
                    ).fetchone()
                if committed is None or (known_seals is not None and committed != known_seals):
                    error.add_note("Exact dataset lineage readback unresolved; cycle stopped")
                else:
                    error.add_note("Exact dataset lineage seals: " + ",".join(
                        seal["receipt_sha256"] for seal in committed))
            except psycopg.Error:
                error.add_note("Dataset lineage readback unavailable; cycle stopped")
            raise
        return inserted, updated

    def received(self, payload, at=None):
        self.payload = payload
        self.observed_at = at if at is not None else datetime.now(timezone.utc)

    def quarantine(self, entries):
        projected = [(scope, reason, *bounded_payload(payload)) for scope, reason, payload in entries]
        if not projected:
            return
        try:
            with self.transaction() as conn:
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
            with self.transaction() as conn:
                self._finish(conn, "failed", 0, 0, error)
        except Exception:
            error.add_note("Failed ingestion status could not be persisted")


class CarbonRun(TaskRun):
    """Use the database-issued Carbon operation and its existing attempt ledger."""

    def __init__(self, config, session, run_id, cycle_id):
        super().__init__(config, run_id, "carbon", None, None, None, cycle_id, session=session)
        self.operation = 1
        self.accepted_attempt = None

    def fetch_operation(self, now, budget):
        deadline, _ = super().fetch_operation(now, budget)
        return deadline, self.operation

    def start_attempt(self, operation, attempt):
        self.record_attempt(operation, attempt, "started", None, None, None)

    def record_attempt(self, operation, attempt, outcome, status, reason, delay, *,
                       call_at=None, receipt_at=None, response_sha256=None):
        with self.transaction() as conn:
            conn.execute(
                """SELECT ingestion_meta.carbon_attempt(
                    %s,%s::smallint,%s::smallint,%s,%s,%s,%s,%s,%s,%s)""",
                (self.run_id, operation, attempt, outcome, status, reason, delay,
                 call_at, receipt_at, response_sha256),
            )
        if outcome == "received":
            self.accepted_attempt = attempt

    def fail_operation(self, reason):
        with self.transaction() as conn:
            conn.execute("SELECT ingestion_meta.carbon_fail(%s,%s::smallint,%s)",
                         (self.run_id, self.operation, reason))

    def quarantine_operation(self, wire=None):
        payload, truncated = bounded_payload(self.payload) if wire is None else (None, False)
        try:
            with self.transaction() as conn:
                conn.execute(
                    "SELECT ingestion_meta.carbon_quarantine(%s,%s::smallint,%s::smallint,%s,%s,%s)",
                    (self.run_id, self.operation, self.accepted_attempt, wire,
                     Jsonb(payload) if payload is not None else None, truncated),
                )
        except (psycopg.OperationalError, psycopg.InterfaceError):
            # A sink commit might have succeeded. Do not replace an unknown result.
            raise
        except psycopg.DatabaseError as error:
            raise QuarantineUnavailable("Carbon rejection could not be committed") from error

    def reject_operation(self, reason):
        try:
            self.quarantine_operation()
        except QuarantineUnavailable:
            self.fail_operation("quarantine_failed")
            return
        self.fail_operation(reason)

    def apply_operation(self, wire, collected_at, raw_count):
        identity = (self.run_id, self.operation, self.accepted_attempt, collected_at, raw_count, wire)
        readback_sql = (
            "SELECT * FROM ingestion_meta.carbon_lineage_readback(%s,%s::smallint,%s::smallint,%s,%s,%s)"
        )
        sealed = None
        try:
            with self.transaction() as conn:
                result, = conn.execute(
                    "SELECT ingestion_meta.carbon_apply(%s,%s::smallint,%s::smallint,%s,%s,%s)",
                    identity,
                ).fetchone()
                sealed = conn.execute(readback_sql, identity).fetchone()
                if sealed is None or sealed[0] != result:
                    raise RuntimeError("Authoritative Carbon lineage readback disagrees with the writer")
        except (psycopg.OperationalError, psycopg.InterfaceError) as error:
            try:
                with psycopg.connect(**self.config, options="-c default_transaction_read_only=on") as reader:
                    committed = reader.execute(readback_sql, identity).fetchone()
                if committed is None or (sealed is not None and committed != sealed):
                    error.add_note("Exact Carbon operation readback: unresolved; cycle stopped")
                else:
                    state, receipt_sha256 = committed
                    error.add_note(f"Exact Carbon operation readback: {state}; cycle stopped")
                    if receipt_sha256 is not None:
                        error.add_note(f"Exact Carbon lineage receipt SHA-256: {receipt_sha256}")
            except psycopg.Error:
                error.add_note("Carbon operation readback unavailable; cycle stopped")
            raise
        return result


def _outcome(conn, cycle_id, dataset, status, run_id, reason):
    conn.execute(
        """
        INSERT INTO ingestion_meta.task_outcomes (cycle_id, task_key, run_id, outcome, prerequisite, reason)
        VALUES (%s, %s, %s, %s, %s, %s)
        """,
        (cycle_id, dataset, run_id, status, PREREQUISITES[dataset], reason),
    )


def record_unrun_tasks(config, cycle_id, datasets, status, reason, *, session=None):
    if not datasets:
        return
    with transaction(config, session) as conn:
        conn.execute(
            "INSERT INTO ingestion_meta.pipeline_cycles VALUES (%s, %s) ON CONFLICT DO NOTHING",
            (cycle_id, JOB),
        )
        for dataset in datasets:
            _outcome(conn, cycle_id, dataset, status, None, reason)


@contextmanager
def task_run(config, dataset, cycle_id=None, *, requested_start=None, requested_end=None, session=None):
    source, endpoint = SOURCES[dataset]
    cycle_id = cycle_id if cycle_id is not None else uuid4()
    with transaction(config, session) as conn:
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

    run = TaskRun(config, run_id, dataset, endpoint, requested_start, requested_end, cycle_id, session=session)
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
    except (psycopg.OperationalError, psycopg.InterfaceError):
        raise
    except Exception as error:
        run.fail(error)
        raise
