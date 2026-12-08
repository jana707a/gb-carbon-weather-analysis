"""Targeted B-R2 offline fixtures. No real database or sockets."""

import json
import unittest
from datetime import timedelta
from unittest.mock import patch

from test_transport_integration import CollectorContext, FakeRun, IntegrationTests

import accept_readback
import failure_readback
import guard
import run as launcher


class StopFixture(CollectorContext):
    def __init__(self, profile, hour, *, status=200, header=None, loss=False, record_failure=None,
                 **kwargs):
        super().__init__(profile, hour, retries=False, **kwargs)
        self.status = status
        self.header = header
        self.loss = loss
        self.record_failure = record_failure

    def send(self, session, request, **options):
        response = super().send(session, request, **options)
        response.status_code = self.status
        if self.header is not None:
            response.headers["Retry-After"] = self.header
        if self.loss:
            raise OSError("synthetic loss after entering transport")
        return response


class StopTests(unittest.TestCase):
    make_fixture = IntegrationTests.make_fixture

    def fixture(self, **options):
        state = self.make_fixture(1)
        profile = state.ledger.profile
        driver = StopFixture(profile, state.hour, **options)
        slot, _, deadline = profile.admit(driver.now)
        state.ledger.claim(slot, driver.now, state.hour, deadline)
        return state, driver, deadline

    def read(self, state, name):
        return guard.read_json(state.dir / name)

    def assert_stopped(self, state, driver, count, *, outcome=None, recorded=False):
        self.assertEqual(len(driver.calls), count)
        self.assertTrue((state.dir / "HALTED.json").is_file())
        self.assertEqual(("cycle_closed",) in driver.events, recorded)
        self.assertEqual(("downstream", ("generation", "weather"), "skipped",
                          "upstream_carbon_failed") in driver.events, True)
        self.assertEqual(driver.attempts.get((1, 1, 1)), outcome)
        self.assertEqual((state.dir / "slot-1.stop-recording.json").is_file(), recorded)
        self.assertFalse((state.dir / "slot-1.accepted.json").exists())
        self.assertFalse(any(event[0] == "carbon_write" for event in driver.events))

    def test_normal_200_and_known_throttles(self):
        state, driver, deadline = self.fixture()
        driver.execute_pipeline(state.ledger, 1, deadline)
        self.assertEqual(len(driver.calls), 4)
        self.assertEqual(driver.attempts[1, 1, 1], "received")
        self.assertIn(("cycle_closed",), driver.events)
        for status, header in [(429, None), (503, "0"), (200, "0")]:
            with self.subTest(status=status, header=header):
                state, driver, deadline = self.fixture(status=status, header=header)
                with self.assertRaisesRegex(RuntimeError, "Carbon failed"):
                    driver.execute_pipeline(state.ledger, 1, deadline)
                self.assert_stopped(state, driver, 1, outcome="deferred", recorded=True)
                ledger, _ = state.ledger.read_evidence()
                attempt = ledger[(1, "carbon", 1)]
                self.assertEqual(attempt.status, status)
                self.assertTrue(attempt.throttled)
                record = self.read(state, "slot-1.stop.json")
                self.assertEqual(record["phase"], "response_recorded")
                self.assertEqual(record["observation"]["response_sha256"], attempt.response_sha256)
                self.assertEqual(record["observation"]["receipt_at"], guard.timestamp(attempt.completed))
                self.assertEqual(driver.attempt_details[1,1,1][0], status)
                self.assertEqual(driver.attempt_details[1,1,1][1]["receipt_at"], attempt.completed)
                with self.assertRaisesRegex(guard.Refused, "prior check halted"):
                    state.ledger.reserve(1, "carbon", driver.now, driver.url("carbon"))

    def test_confirmed_pre_reservation_refusal(self):
        state, driver, deadline = self.fixture(invalid_carbon=True)
        with self.assertRaisesRegex(RuntimeError, "Carbon failed"):
            driver.execute_pipeline(state.ledger, 1, deadline)
        self.assert_stopped(state, driver, 0, outcome="deferred", recorded=True)
        self.assertFalse((state.dir / "attempts.jsonl").exists())
        self.assertEqual(driver.attempt_details[1,1,1], (None, {}))
        self.assertEqual(self.read(state, "slot-1.stop.json")["phase"], "not_dispatched")

    def test_reserved_then_stopped_or_send_evidence_unavailable(self):
        for loss in (False, True):
            with self.subTest(loss=loss):
                state, driver, deadline = self.fixture(loss=loss)
                original = state.ledger.reserve

                def reserve(*args, **kwargs):
                    result = original(*args, **kwargs)
                    if not loss:
                        (state.dir / "STOP").touch()
                    return result

                with patch.object(state.ledger, "reserve", reserve), \
                     self.assertRaisesRegex(guard.Refused, "requires reconciliation"):
                    driver.execute_pipeline(state.ledger, 1, deadline)
                self.assert_stopped(state, driver, int(loss), outcome="started")
                with self.assertRaisesRegex(guard.Refused, "uncertain dispatch"):
                    state.ledger.read_evidence()
                traffic = failure_readback.transport(state.dir, state.ledger.profile, 1)
                self.assertEqual(traffic["slot_reservations"], 1)
                self.assertEqual(traffic["attempts"][0]["state"], "RESERVATION_CHARGED_DISPATCH_UNRESOLVED")

    def test_response_recording_rollback_and_lost_commit_acknowledgement(self):
        for failure, state_expected in [("rollback", "started"), ("ack lost", "deferred")]:
            with self.subTest(failure=failure):
                state, driver, deadline = self.fixture(status=429, record_failure=failure)
                with self.assertRaisesRegex(guard.Refused, "recording requires reconciliation"):
                    driver.execute_pipeline(state.ledger, 1, deadline)
                self.assert_stopped(state, driver, 1, outcome=state_expected)
                note = self.read(state, "slot-1.stop.json")
                self.assertEqual(note["observation"]["status"], 429)
                self.assertEqual(state.ledger.read(), {(1, "carbon", 1): 429})
                with self.assertRaisesRegex(guard.Refused, "prior check halted"):
                    state.ledger.reserve(1, "carbon", driver.now, driver.url("carbon"))

    def test_identity_mismatch_and_original_db_predicate(self):
        state, driver, deadline = self.fixture()
        original = FakeRun.start_attempt

        def changed_id(run, *args):
            original(run, *args)
            run.run_id += 1

        with patch.object(FakeRun, "start_attempt", changed_id), \
             self.assertRaisesRegex(guard.Refused, "requires reconciliation"):
            driver.execute_pipeline(state.ledger, 1, deadline)
        self.assert_stopped(state, driver, 0, outcome="started")
        self.assertEqual(self.read(state, "slot-1.stop.json")["phase"], "identity_unverified")
        with self.assertRaisesRegex(RuntimeError, "Unresolved Carbon attempt"):
            FakeRun(driver, "carbon").fail_operation("deferred")

    def snapshot(self, state, driver, attempt, quarantine, *, slot=1):
        claim = self.read(state, f"slot-{slot}.claim.json")
        time = guard.timestamp(driver.now)
        cycle_id = "00000000-0000-4000-8000-000000000042"
        stop = self.read(state, f"slot-{slot}.stop.json")
        observation = stop["observation"] or {}
        return {
            "database": "gbcw_day5_project", "login": "gbcw_day5_bootstrap",
            "deployment_id": state.ledger.profile.deployment, "history_enabled": False,
            "read_at": time, "trigger_utc": claim["trigger_utc"], "deadline_utc": claim["dispatch_deadline_utc"],
            "active_cycle": None, "latch_clear": True, "cycle_match_count": 1, "cycle_id": cycle_id,
            "transaction_read_only": "on", "transaction_isolation": "repeatable read", "statement_timeout": "5s",
            "runs": [{"run_id": 1, "task_key": "carbon", "cycle_id": cycle_id, "status": "failed", "started_at": time,
                      "finished_at": time, "accepted_count": 0, "inserted_rows": 0, "updated_rows": 0,
                      "unchanged_rows": None, "quarantine_failed": False}],
            "outcomes": [{"run_id": 1 if name == "carbon" else None, "task_key": name, "cycle_id": cycle_id,
                          "outcome": "failed" if name == "carbon" else "skipped", "recorded_at": time}
                         for name in ("carbon", "generation", "weather")],
            "carbon_operations": [{"run_id": 1, "operation": 1, "status": "deferred", "accepted_attempt": None}],
            "attempts": [{"run_id": 1, "operation": 1, "attempt": 1, "weather_location_id": None,
                          "city": None, "state": "deferred", "http_status": attempt.status if attempt else None,
                          "call_at": observation.get("call_at"), "receipt_at": observation.get("receipt_at"),
                          "response_sha256": attempt.response_sha256 if attempt else None,
                          "started_at": claim["trigger_utc"], "finished_at": time}],
            "receipts": [], "quarantine": quarantine,
        }

    def test_failure_readback_and_success_gate(self):
        state, driver, deadline = self.fixture(status=429)
        profile = state.ledger.profile
        with self.assertRaisesRegex(RuntimeError, "Carbon failed"):
            driver.execute_pipeline(state.ledger, 1, deadline)
        with patch("sys.argv", ["accept_readback", str(state.dir / "profile.json"), profile.digest,
                                str(state.dir), "1"]), self.assertRaisesRegex(guard.Refused, "halted"):
            accept_readback.main()
        report = failure_readback.build_report(profile, 1, state.dir)
        self.assertIsNone(report["quarantine"]["committed_count"])
        ledger, _ = state.ledger.read_evidence()
        db = state.dir / "slot-1.failure-db.json"
        snapshot = self.snapshot(state, driver, ledger[1, "carbon", 1], [])
        guard.durable_json(db, snapshot)
        with patch("sys.argv", ["failure_readback", str(state.dir / "profile.json"), profile.digest,
                                str(state.dir), "1"]):
            failure_readback.main()
            with self.assertRaises(FileExistsError):
                failure_readback.main()
        report = self.read(state, "slot-1.failure.json")
        self.assertEqual(report["kind"], "DIAGNOSTIC_ONLY")
        self.assertEqual(report["cycle"], failure_readback.TERMINAL_SNAPSHOT)
        self.assertEqual(report["quarantine"]["committed_count"], 0)
        self.assertTrue(report["attempt_comparisons"][0]["matched"])
        self.assertFalse(report["attempt_comparisons"][0]["receipt_present"])
        self.assertFalse((state.dir / "slot-1.accepted.json").exists())
        row = {"rejection_id": 1, "run_id": 1, "scope": "slot", "carbon_operation": 1,
               "carbon_attempt": 1, "rejected_at": snapshot["read_at"]}
        snapshot["quarantine"] = [row]
        self.assertEqual(failure_readback.quarantine_summary(snapshot)["groups"][0]["granularity"], "ATTEMPT")
        snapshot["quarantine"].append({**row, "rejection_id": 2, "carbon_attempt": None})
        self.assertEqual(failure_readback.quarantine_summary(snapshot)["committed_count"], 2)
        snapshot["quarantine"] *= 129
        self.assertIsNone(failure_readback.quarantine_summary(snapshot)["committed_count"])
        with self.assertRaisesRegex(guard.Refused, "projection"):
            snapshot["quarantine"] = [{**row, "payload": {"do_not_retain": True}}]
            failure_readback.verify_projection(snapshot)


    def test_exact_operation_and_attempt_identity(self):
        state, driver, _ = self.fixture()
        managed = launcher.ManagedAttempt(FakeRun(driver, "carbon"))
        managed.fetch_operation(0, 75)
        with self.assertRaisesRegex(guard.Refused, "managed attempt identity"):
            managed.start_attempt(2, 1)
        with self.assertRaisesRegex(guard.Refused, "managed attempt identity"):
            managed.start_attempt(1, 2)
        self.assertFalse(driver.attempts)
        managed.start_attempt(1, 1)
        with self.assertRaisesRegex(guard.Refused, "reservation does not match"):
            managed.bind((1, "carbon", 2))
        self.assertEqual(driver.attempts, {(1, 1, 1): "started"})
        self.assertFalse(driver.calls)

    def test_uncertain_fact_commit_does_not_replay(self):
        for committed in (False, True):
            with self.subTest(committed=committed):
                state, driver, deadline = self.fixture()
                effects = []

                def apply(_run, _wire, _observed, count):
                    effects.append(count if committed else 0)
                    raise OSError("synthetic fact commit acknowledgement lost")

                with patch.object(FakeRun, "apply_operation", apply), self.assertRaisesRegex(OSError, "commit acknowledgement"):
                    driver.execute_pipeline(state.ledger, 1, deadline)
                self.assertEqual(effects, [1 if committed else 0])
                self.assertEqual(len(driver.calls), 1)
                self.assertEqual(driver.attempts[1, 1, 1], "received")
                self.assertNotIn(("cycle_closed",), driver.events)
                self.assertIn(("downstream", ("generation", "weather"), "skipped",
                               "upstream_carbon_failed"), driver.events)
                self.assertFalse((state.dir / "slot-1.accepted.json").exists())


    def report(self, state, slot, snapshot):
        # The fixture deliberately replaces only its scratch JSON projection.
        db = state.dir / "test-projection.json"
        db.write_text(json.dumps(snapshot), encoding="utf-8")
        return failure_readback.build_report(state.ledger.profile, slot, state.dir, db)

    def halted_throttle(self):
        state, driver, deadline = self.fixture(status=429)
        with self.assertRaisesRegex(RuntimeError, "Carbon failed"):
            driver.execute_pipeline(state.ledger, 1, deadline)
        ledger, _ = state.ledger.read_evidence()
        return state, self.snapshot(state, driver, ledger[1, "carbon", 1], [])

    def test_stopped_exact_timestamp_and_utc_representations(self):
        state, snapshot = self.halted_throttle()
        attempt = snapshot["attempts"][0]
        for field in ("call_at", "receipt_at"):
            attempt[field] = attempt[field].replace("Z", "+00:00")
        self.assertTrue(self.report(state, 1, snapshot)["attempt_comparisons"][0]["matched"])
        for field in ("call_at", "receipt_at"):
            original = attempt[field]
            instant = guard.evidence_time(original, field)
            for delta in (-1, 1):
                with self.subTest(field=field, delta=delta):
                    attempt[field] = guard.timestamp(instant + timedelta(microseconds=delta))
                    self.assertFalse(self.report(state, 1, snapshot)["attempt_comparisons"][0]["matched"])
            attempt[field] = original
        stop_path = state.dir / "slot-1.stop.json"
        stop = guard.read_json(stop_path)
        changed = guard.evidence_time(stop["observation"]["receipt_at"], "receipt_at") + timedelta(microseconds=1)
        attempt["receipt_at"] = stop["observation"]["receipt_at"] = guard.timestamp(changed)
        stop_path.write_text(json.dumps(stop), encoding="utf-8")
        self.assertFalse(self.report(state, 1, snapshot)["attempt_comparisons"][0]["matched"])

    def test_ordinary_response_uses_ordering_not_timestamp_equality(self):
        state, snapshot = self.halted_throttle()
        saved = dict(snapshot["attempts"][0], state="received", http_status=200)
        receipt = saved["receipt_at"]
        entry = {"db": {"run_id": 1, "operation": 1, "attempt": 1, "weather_location_id": None},
                 "key": [1, "carbon", 1], "reserved_at": saved["call_at"], "state": "RESPONSE_RECORDED",
                 "completed_at": receipt, "status": 200, "throttled": False,
                 "response_sha256": saved["response_sha256"]}
        later = guard.evidence_time(receipt, "receipt_at") + timedelta(microseconds=10)
        saved["receipt_at"] = saved["finished_at"] = guard.timestamp(later)
        self.assertTrue(failure_readback.response_matches(saved, entry, None, None, {}))
        saved["finished_at"] = receipt
        self.assertFalse(failure_readback.response_matches(saved, entry, None, None, {}))

    def test_absence_requires_witness_and_database_reconciliation(self):
        state, driver, deadline = self.fixture(invalid_carbon=True)
        with self.assertRaisesRegex(RuntimeError, "Carbon failed"):
            driver.execute_pipeline(state.ledger, 1, deadline)
        snapshot = self.snapshot(state, driver, None, [])
        result = self.report(state, 1, snapshot)
        self.assertEqual(result["transport"]["state"], "WITNESSED_FRESH_ABSENCE")
        self.assertEqual(result["transport"]["charged_reservations"], 0)
        self.assertIs(result["unissued_attempt_matched"], True)
        self.assertIsNone(failure_readback.build_report(state.ledger.profile, 1, state.dir)["unissued_attempt_matched"])
        path = state.dir / "slot-1.stop.json"
        stop = guard.read_json(path)
        for field, value in (("deployment_id", "wrong"), ("claim_sha256", "0" * 64),
                             ("ledger_absent_at_entry", False), ("ledger_witness", {"state": "ABSENT", "sha256": "0" * 64})):
            with self.subTest(field=field):
                path.write_text(json.dumps(dict(stop, **{field: value})), encoding="utf-8")
                with self.assertRaisesRegex(guard.Refused, "stop witness"):
                    self.report(state, 1, snapshot)
        path.write_text(json.dumps({k: v for k, v in stop.items() if k != "ledger_witness"}), encoding="utf-8")
        result = self.report(state, 1, snapshot)
        self.assertEqual(result["transport"]["state"], "MISSING")
        self.assertIsNone(result["unissued_attempt_matched"])
        state.ledger.path.write_bytes(b"partial-record\n")
        result = self.report(state, 1, snapshot)
        self.assertEqual(result["transport"]["state"], "INVALID")
        self.assertIsNone(result["unissued_attempt_matched"])
        with patch.object(type(state.ledger.path), "open", side_effect_for_ledger(state.ledger.path)):
            result = self.report(state, 1, snapshot)
        self.assertEqual(result["transport"]["state"], "UNREADABLE")
        self.assertIsNone(result["unissued_attempt_matched"])

    def test_slot_two_reconciles_prior_digest_and_charges(self):
        state = self.make_fixture(2)
        state.accepted_preparation()
        ledger = state.ledger
        events = [json.loads(line) for line in ledger.path.read_bytes().splitlines()]
        for event in events:
            if event["event"] == "reserved":
                category = event["key"][1]
                event["db"] = {"run_id": 20 if category == "carbon" else 21,
                               "operation": 1 if category == "carbon" else list(guard.SITES).index(category) + 1,
                               "attempt": event["key"][2],
                               "weather_location_id": None if category == "carbon" else list(guard.SITES).index(category) + 1}
        raw = b"".join(json.dumps(event).encode() + b"\n" for event in events)
        ledger.path.write_bytes(raw)
        gate_path = state.dir / "slot-1.accepted.json"
        gate = guard.read_json(gate_path)
        gate["attempts_sha256"] = guard.sha(raw)
        gate_path.write_text(json.dumps(gate), encoding="utf-8")
        ledger = state.ledger = guard.AttemptLedger(state.dir, state.profile)
        driver = StopFixture(state.profile, state.hour + guard.HOUR, invalid_carbon=True)
        slot, hour, deadline = state.profile.admit(driver.now)
        self.assertEqual(slot, 2)
        ledger.claim(slot, driver.now, hour, deadline)
        with self.assertRaisesRegex(RuntimeError, "Carbon failed"):
            driver.execute_pipeline(ledger, 2, deadline)
        snapshot = self.snapshot(state, driver, None, [], slot=2)
        result = self.report(state, 2, snapshot)
        self.assertEqual(result["transport"]["state"], "VERIFIED_PRESENT")
        self.assertEqual(result["transport"]["charged_reservations"], 4)
        self.assertEqual(result["transport"]["slot_reservations"], 0)
        self.assertIs(result["unissued_attempt_matched"], True)
        ledger.path.write_bytes(raw.replace(b'"operation": 1', b'"operation": 7', 1))
        result = self.report(state, 2, snapshot)
        self.assertEqual(result["transport"]["state"], "PRIOR_LEDGER_UNVERIFIED")
        self.assertEqual(result["transport"]["observed_reservations"], 4)
        self.assertIsNone(result["unissued_attempt_matched"])
        ledger.path.unlink()
        result = self.report(state, 2, snapshot)
        self.assertEqual(result["transport"]["state"], "MISSING")
        self.assertIsNone(result["unissued_attempt_matched"])

    def test_stop_witness_write_failure_leaves_open_attempt_and_latch(self):
        state, driver, deadline = self.fixture(status=429)
        real_write = launcher.durable_json

        def put(path, data):
            if path.name == "slot-1.stop.json":
                raise OSError("synthetic stop witness write failure")
            return real_write(path, data)

        with patch.object(launcher, "durable_json", side_effect=put), self.assertRaises(OSError):
            driver.execute_pipeline(state.ledger, 1, deadline)
        self.assert_stopped(state, driver, 1, outcome="started")
        self.assertFalse((state.dir / "slot-1.stop.json").exists())
        result = failure_readback.build_report(state.ledger.profile, 1, state.dir)
        self.assertEqual(result["transport"]["charged_reservations"], 1)
        self.assertIsNone(result["unissued_attempt_matched"])

    def test_terminal_snapshot_requires_complete_consistent_inventory(self):
        state, snapshot = self.halted_throttle()
        cases = [
            ("missing run", {"runs": []}),
            ("missing op", {"carbon_operations": []}),
            ("open op", {"carbon_operations": [dict(snapshot["carbon_operations"][0], status="open")]}),
            ("missing attempt", {"attempts": []}),
            ("open attempt", {"attempts": [dict(snapshot["attempts"][0], state="started")]}),
            ("running task", {"runs": [dict(snapshot["runs"][0], status="running")]}),
            ("mismatched run cycle", {"runs": [dict(snapshot["runs"][0], cycle_id=state.profile.deployment)]}),
            ("mismatched task", {"runs": [dict(snapshot["runs"][0], task_key="weather")]}),
            ("duplicate outcome", {"outcomes": snapshot["outcomes"] + snapshot["outcomes"][:1]}),
            ("wrong outcome cycle", {"outcomes": [dict(snapshot["outcomes"][0], cycle_id=state.profile.deployment)]
                                                  + snapshot["outcomes"][1:]}),
            ("wrong outcome run", {"outcomes": [dict(snapshot["outcomes"][0], run_id=2)] + snapshot["outcomes"][1:]}),
            ("invalid outcome", {"outcomes": [dict(snapshot["outcomes"][0], outcome="running")] + snapshot["outcomes"][1:]}),
            ("active contradicts clear", {"active_cycle": snapshot["cycle_id"]}),
            ("latch not clear", {"latch_clear": False}),
        ]
        for reason, fields in cases:
            with self.subTest(reason=reason):
                result = self.report(state, 1, dict(snapshot, **fields))
                self.assertNotEqual(result["cycle"], failure_readback.TERMINAL_SNAPSHOT)
        for field, val in (("transaction_read_only", "off"), ("statement_timeout", "0"),
                           ("transaction_isolation", "read committed")):
            with self.subTest(field=field), self.assertRaisesRegex(guard.Refused, "transaction"):
                self.report(state, 1, dict(snapshot, **{field: val}))
        report = self.report(state, 1, snapshot)
        self.assertEqual(report["cycle"], failure_readback.TERMINAL_SNAPSHOT)
        self.assertNotIn("cycle_closed", report)
        self.assertFalse((state.dir / "slot-1.accepted.json").exists())


def side_effect_for_ledger(path):
    original = type(path).open

    def fake(target, *args, **kwargs):
        if target == path:
            raise PermissionError("synthetic permission failure")
        return original(target, *args, **kwargs)

    return fake


if __name__ == "__main__":
    unittest.main(verbosity=2)
