"""Run the actual frozen collector routes/retries with an in-process transport.

No outbound socket, PostgreSQL, Pandera import, provider, or stored credential
is used. Real vendored Requests and urllib3 supply request and timeout objects.
"""

import importlib
import json
import os
import socket
import sys
import tempfile
import unittest
from collections import Counter
from contextlib import nullcontext
from datetime import datetime, timedelta
from pathlib import Path
from types import ModuleType, SimpleNamespace
from unittest.mock import patch

from pip._vendor import requests, urllib3

import test_offline
import accept_readback
import guard
import run as launcher

SOURCE = Path(__file__).resolve().parents[2]


class FakeRun:
    def __init__(self, context, dataset):
        self.context, self.dataset, self.session = context, dataset, context.connection
        self.run_id = {"carbon": 1, "generation": 2, "weather": 3}[dataset]
        self.provenance = []
        self.operation = 1
        self.fetch_index = 0
        self.partial = False
        self.payload = None
        self.received_attempt = None
        self.fetch_location_id = None
        self.endpoint = None

    def transaction(self):
        return nullcontext(self.session)

    def fetch_operation(self, clock, budget):
        self.fetch_index += 1
        return clock + budget, self.fetch_index

    def start_attempt(self, operation, attempt):
        key = self.run_id, operation, attempt
        existing = self.context.attempts
        if key in existing or attempt not in (1, 2) or (attempt == 2 and existing.get(
                (self.run_id, operation, 1)) != "retry"):
            raise RuntimeError("Invalid attempt insert")
        existing[key] = "started"
        self.context.events.append(("start_attempt", self.dataset, operation, attempt))

    def record_attempt(self, operation, attempt, outcome, status, reason, delay, **observation):
        key = self.run_id, operation, attempt
        prior = self.context.attempts.get(key)
        allowed = {"received", "retry", "deferred", "exhausted", "permanent", "budget_exceeded"}
        if ((prior != "started" and (prior, outcome) != ("retry", "deferred")) or outcome not in allowed):
            raise RuntimeError("Invalid attempt transition")
        if outcome == "received" and (status is None or not 200 <= status < 300
                                      or not guard.is_sha(observation.get("response_sha256"))):
            raise RuntimeError("Invalid received response")
        fault = getattr(self.context, "record_failure", None) if outcome == "deferred" else None
        if fault == "rollback":
            raise OSError("synthetic unresolved recording before commit")
        self.context.attempts[key] = outcome
        self.context.attempt_details[key] = (status, observation)
        if fault == "ack lost":
            raise OSError("synthetic unresolved recording after commit")
        self.context.events.append(("db_attempt", self.dataset, operation, attempt, outcome, status))
        if outcome == "received":
            self.received_attempt = (operation, attempt)

    def received(self, payload, collected_at=None):
        self.payload = payload
        self.observed_at = collected_at or self.context.now

    def apply_operation(self, wire, observed, count):
        self.context.events.append(("carbon_write", count))
        return "success"

    def apply_dataset(self, batches):
        count = sum(len(batch["rows"]) for batch in batches)
        self.context.events.append(("dataset_write", self.dataset, count))
        return count, 0

    def fail_operation(self, reason):
        if any(key[:2] == (self.run_id, self.operation) and status == "started"
               for key, status in self.context.attempts.items()):
            raise RuntimeError("Unresolved Carbon attempt or unsupported failure")
        self.context.events.append(("carbon_failure", reason))

    def reject_operation(self, reason):
        self.fail_operation(reason)

    def quarantine(self, rows):
        if rows:
            self.context.events.append(("quarantine", len(rows)))


class CollectorContext:
    def __init__(self, profile, hour, *, invalid_carbon=False, throttle=False, retries=True):
        self.profile, self.hour = profile, hour
        self.now = hour + timedelta(minutes=10)
        self.events = []
        self.attempts = {}
        self.attempt_details = {}
        self.retries = retries
        self.throttle = throttle
        self.invalid_carbon = invalid_carbon
        self.seen = Counter()
        self.calls = []
        self.connection = SimpleNamespace(execute=self.execute, transaction=lambda: nullcontext(self.connection))

    def execute(self, sql, parameters=()):
        if sql.startswith("SELECT current_user"):
            result = True, "gbcw_day5_collector"
        elif "carbon_begin_cycle" in sql:
            endpoint = "https://forbidden.invalid/intensity" if self.invalid_carbon else self.url("carbon")
            result = 1, endpoint, self.hour, self.hour + timedelta(hours=48)
        elif "carbon_open_history" in sql:
            result = "disabled", None, None, None
        elif "carbon_finish" in sql:
            result = ("failed" if any(e[0] == "carbon_failure" for e in self.events) else "success",)
        elif "carbon_close_cycle" in sql:
            if "started" in self.attempts.values():
                raise RuntimeError("Cycle has unresolved dispatch or persistence evidence")
            self.events.append(("cycle_closed",))
            result = (True,)
        elif sql == "SELECT fuel_code, fuel_id FROM fuel_types":
            return SimpleNamespace(fetchall=lambda: list(zip(sorted(test_offline.FUELS), range(1, 10))))
        elif "FROM public.locations" in sql or "FROM locations" in sql:
            city = parameters[0]
            result = (list(guard.SITES).index(city) + 1, *guard.SITES[city])
        else:
            raise AssertionError(f"unexpected mocked statement: {sql}")
        return SimpleNamespace(fetchone=lambda: result)

    def url(self, category):
        if category == "carbon":
            return f"https://api.carbonintensity.org.uk/intensity/{self.hour:%Y-%m-%dT%H:%MZ}/fw48h"
        lower = self.profile.first_hour
        return f"https://api.carbonintensity.org.uk/generation/{lower:%Y-%m-%dT%H:%MZ}/{self.hour:%Y-%m-%dT%H:%MZ}"

    def payload(self, category):
        def stamp(time):
            return time.isoformat()
        if category == "carbon":
            return {"data": [{"from": stamp(self.hour), "to": stamp(self.hour + timedelta(minutes=30)),
                              "intensity": {"forecast": 100, "actual": None, "index": "low"}}]}
        if category == "generation":
            start = self.profile.first_hour
            return {"data": [{"from": stamp(start + timedelta(minutes=m)),
                              "to": stamp(start + timedelta(minutes=m+30)),
                              "generationmix": [{"fuel": f, "perc": 11}
                                               for f in sorted(test_offline.FUELS)]}
                             for m in (0, 30)]}
        return {
            "latitude": guard.SITES[category][0], "longitude": guard.SITES[category][1],
            "hourly": {"time": [stamp(self.hour)]},
        }

    def send(self, session, request, **options):
        from urllib.parse import parse_qs, urlsplit

        url = urlsplit(request.url)
        if url.netloc == "api.open-meteo.com":
            query = parse_qs(url.query)
            coords = (float(query["latitude"][0]), float(query["longitude"][0]))
            category, = [city for city, point in guard.SITES.items() if point == coords]
        elif request.url == self.url("carbon"):
            category = "carbon"
        elif request.url == self.url("generation"):
            category = "generation"
        else:
            raise AssertionError(f"guard allowed unexpected route {request.url}")
        if session.trust_env or options["allow_redirects"] or session.adapters["https://"].max_retries.total != 0:
            raise AssertionError("transport permits ambient configuration, redirect or uncharged retry")
        timeout = options["timeout"]
        if not isinstance(timeout, urllib3.util.Timeout) or not 0 < timeout.total <= 20:
            raise AssertionError("unexpected actual Timeout")
        if not 0 < timeout.connect_timeout <= min(5, timeout.total):
            raise AssertionError("connect_timeout exceeds dispatch cap")
        self.seen[category] += 1
        status = (429 if self.throttle else 503) if self.retries and self.seen[category] == 1 else 200
        response = requests.Response()
        response.status_code = status
        response._content = json.dumps(self.payload(category) if status == 200 else {"offline": status}).encode()
        response._content_consumed = True
        response.url = request.url
        self.calls.append((category, status, timeout.total))
        self.now += timedelta(milliseconds=100)
        return response

    def fake_modules(self):
        class ValidationError(ValueError):
            pass

        def parse(value, label, **options):
            return datetime.fromisoformat(value)

        def require(value, fields, label):
            if not isinstance(value, dict) or set(fields) - value.keys():
                raise ValidationError(label)
            return value

        def carbon_batch(records):
            return [(parse(r["from"], "Carbon"), parse(r["to"], "Carbon"), 100, None, "low") for r in records]

        context = self

        class CarbonRun(FakeRun):
            def __init__(self, *_):
                super().__init__(context, "carbon")

        metadata = ModuleType("ingestion_metadata")
        metadata.CarbonRun = CarbonRun
        metadata.QuarantineUnavailable = type("QuarantineUnavailable", (Exception,), {})
        metadata.record_unrun_tasks = lambda c, cycle, tasks, state, reason, **kw: self.events.append(
            ("downstream", tuple(tasks), state, reason))
        metadata.task_run = lambda c, dataset, cycle, **kw: nullcontext(FakeRun(self, dataset))
        metadata.transaction = lambda *a, **kw: nullcontext(self.connection)

        validation = ModuleType("validation_schemas")
        validation.HALF_HOUR = timedelta(minutes=30)
        validation.PayloadValidationError = ValidationError
        validation.required_fields, validation.utc_instant = require, parse
        validation.carbon_batch = carbon_batch
        validation.generation_batch = lambda *args: args[0]
        validation.weather_batch = lambda value: [(parse(stamp, "Weather"), 3, 45, 6, 90, 0)
                                                  for stamp in value["hourly"]["time"]]

        psycopg = ModuleType("psycopg")
        psycopg.DatabaseError = type("DatabaseError", (Exception,), {})
        psycopg.connect = lambda **kw: nullcontext(self.connection)
        types = ModuleType("psycopg.types")
        jsonb = ModuleType("psycopg.types.json")
        jsonb.Jsonb = lambda value: value
        return {"psycopg": psycopg, "psycopg.types": types, "psycopg.types.json": jsonb,
                "validation_schemas": validation, "ingestion_metadata": metadata,
                "requests": requests, "urllib3": urllib3, "urllib3.util": urllib3.util}

    def execute_pipeline(self, ledger, slot, deadline):
        original_get = requests.get

        def deny(*_args, **_kwargs):
            raise AssertionError("network/socket access from the offline test")

        def transport(session, request, **options):
            return self.send(session, request, **options)

        with patch.dict(sys.modules, self.fake_modules()), patch.object(sys, "path", [str(SOURCE), *sys.path]), \
                patch.dict(os.environ, {"PGUSER": "gbcw_day5_collector",
                                        "GENERATION_HISTORY_FROM_UTC": guard.utc(self.profile.first_hour),
                                        "CARBON_EXPECTED_DEPLOYMENT_ID": self.profile.deployment}), \
                patch.object(requests.Session, "send", transport), \
                patch.object(socket, "socket", deny), patch.object(socket, "getaddrinfo", deny):
            for module in ("ingest_data", "fetch_retry"):
                sys.modules.pop(module, None)
            fetch_retry = importlib.import_module("fetch_retry")
            ingest_data = importlib.import_module("ingest_data")
            context = self

            class Clock(datetime):
                @classmethod
                def now(cls, tz=None):
                    return context.now

            def sleep(seconds):
                self.now += timedelta(seconds=seconds)

            fetch_retry.time = SimpleNamespace(monotonic=lambda: self.now.timestamp(), sleep=sleep)
            fetch_retry.datetime = Clock
            ingest_data.datetime = Clock
            try:
                with launcher.guarded_transport(ledger, slot, self.hour, deadline, lambda: self.now, collector=ingest_data):
                    ingest_data.run_live_pipeline()
            finally:
                if requests.get is not original_get:
                    raise AssertionError("guard did not restore process-local HTTP hook")


class IntegrationTests(unittest.TestCase):
    def make_fixture(self, slots):
        fixture = test_offline.DemoTests()
        fixture.setUp()
        self.addCleanup(fixture.doCleanups)
        if slots == 1:
            profile = fixture.load_profile({**fixture.config, "slots": 1,
                                            "end_utc": guard.utc(fixture.hour + timedelta(minutes=15))})
            fixture.ledger = guard.AttemptLedger(fixture.dir, profile)
        return fixture

    def test_actual_one_slot_paths_four_logical_eight_attempts(self):
        fixture = self.make_fixture(1)
        profile, ledger = fixture.ledger.profile, fixture.ledger
        primary = CollectorContext(profile, fixture.hour)
        slot, hour, deadline = profile.admit(primary.now)
        ledger.claim(slot, primary.now, hour, deadline)
        primary.execute_pipeline(ledger, slot, deadline)
        self.assertEqual(primary.seen, Counter({"carbon": 2, **dict.fromkeys(guard.SITES, 2)}))
        self.assertEqual(len(ledger.read()), 8)
        self.assertIn(("downstream", ("generation",), "not_due", "cutover_has_no_closed_hours"), primary.events)
        self.assertIn(("cycle_closed",), primary.events)

    def test_actual_two_slot_paths_nine_logical_eighteen_attempts(self):
        fixture = self.make_fixture(2)
        profile, ledger = fixture.ledger.profile, fixture.ledger
        prep = CollectorContext(profile, fixture.hour)
        slot, hour, deadline = profile.admit(prep.now)
        ledger.claim(slot, prep.now, hour, deadline)
        prep.execute_pipeline(ledger, slot, deadline)
        self.assertEqual(len(ledger.read()), 8)
        # Use synthetic database evidence with the actual mocked transport's
        # attempts and response bytes. This is not a PostgreSQL commit test.
        other = self.make_fixture(2)
        _, _, evidence = other.demo_evidence()
        claim = guard.read_json(fixture.dir / "slot-1.claim.json")
        returned = {"slot": 1, "profile_sha256": profile.digest, "commit_confirmed": False,
                    "returned_utc": guard.timestamp(prep.now + timedelta(seconds=20))}
        returned_time = guard.evidence_time(returned["returned_utc"], "mock return")
        for task in evidence["outcomes"]:
            if task["run_id"] is not None:
                task.update(started_at=claim["trigger_utc"],
                            observed_at=guard.timestamp(prep.now + timedelta(seconds=1)),
                            finished_at=guard.timestamp(prep.now + timedelta(seconds=2)))
        evidence.update(trigger_utc=claim["trigger_utc"], deadline_utc=claim["dispatch_deadline_utc"],
                        read_at=guard.timestamp(returned_time + timedelta(seconds=1)))
        attempts, _ = ledger.read_evidence()
        for row in list(evidence["dispatches"]):
            route = row["city"] or row["task_key"]
            for number, event in [(k[2], v) for k, v in attempts.items() if k[1] == route]:
                attempt_row = row if number == 2 else {**row}
                attempt_row.update(
                    attempt=number, started_at=guard.timestamp(event.reserved),
                    call_at=guard.timestamp(event.reserved), receipt_at=guard.timestamp(event.completed),
                    finished_at=guard.timestamp(event.completed), http_status=event.status,
                    outcome="received" if event.status == 200 else "retry", response_sha256=event.response_sha256,
                )
                if number == 1:
                    evidence["dispatches"].append(attempt_row)
                else:
                    receipt = next(x for x in evidence["receipts"] if x["run_id"] == row["run_id"]
                                   and x["operation"] == row["operation"])
                    receipt.update(attempt=number)
                    receipt["binding"].update(attempt=number, response_sha256=event.response_sha256,
                                              received_at=guard.timestamp(event.completed),
                                              collected_at=guard.timestamp(prep.now + timedelta(seconds=1)))
        gate, _ = accept_readback.reconcile(ledger, 1, claim, returned, evidence)
        guard.durable_json(fixture.dir / "slot-1.returned.json", returned)
        guard.durable_json(fixture.dir / "slot-1.readback.json", evidence)
        for artifact in ("claim", "returned", "readback"):
            gate[f"{artifact}_sha256"] = guard.sha((fixture.dir / f"slot-1.{artifact}.json").read_bytes())
        guard.durable_json(fixture.dir / "slot-1.accepted.json", gate)
        assessed = CollectorContext(profile, fixture.hour + guard.HOUR)
        slot, hour, deadline = profile.admit(assessed.now)
        ledger.claim(slot, assessed.now, hour, deadline)
        assessed.execute_pipeline(ledger, slot, deadline)
        self.assertEqual(assessed.seen, Counter({"carbon": 2, "generation": 2, **dict.fromkeys(guard.SITES, 2)}))
        self.assertEqual(len(ledger.read()), 18)
        self.assertIn(("cycle_closed",), assessed.events)

    def test_throttle_and_wrong_host_follow_normal_dependency_failure(self):
        for invalid_carbon, throttle in ((False, True), (True, False)):
            with self.subTest(invalid_carbon=invalid_carbon, throttle=throttle):
                fixture = self.make_fixture(1)
                profile, ledger = fixture.ledger.profile, fixture.ledger
                driver = CollectorContext(profile, fixture.hour, invalid_carbon=invalid_carbon, throttle=throttle)
                slot, hour, deadline = profile.admit(driver.now)
                ledger.claim(slot, driver.now, hour, deadline)
                with self.assertRaisesRegex(RuntimeError, "Carbon failed"):
                    driver.execute_pipeline(ledger, slot, deadline)
                self.assertEqual(len(driver.calls), int(throttle))
                self.assertIn(("downstream", ("generation", "weather"), "skipped", "upstream_carbon_failed"), driver.events)
                self.assertIn(("cycle_closed",), driver.events)
                self.assertTrue((fixture.dir / "HALTED.json").exists())
