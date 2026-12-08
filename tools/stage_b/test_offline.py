import hashlib
import io
import json
import sys
import tempfile
import unittest
import uuid
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "deploy" / "demo"))
import accept_readback
import guard
import observe
from analysis import FUELS, HOUR, J02_START, accuracy, carbon_hours, carbon_wind_context, generation_hours, grid, j02, moving_actual, pairs, weather_hours


class DemoTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.dir = Path(temp.name)
        self.hour = datetime(2026, 12, 7, 9, tzinfo=timezone.utc)
        self.config = {
            "project": "gbcw-demo-fixture", "deployment_id": "00000000-0000-4000-8000-000000000001",
            "protected_deployment_ids": [f"00000000-0000-4000-8000-00000000000{x}" for x in (2, 3, 4)],
            "first_hour_utc": guard.utc(self.hour), "slots": 2,
            "end_utc": guard.utc(self.hour + HOUR + timedelta(minutes=15)), "history_enabled": False,
        }
        self.profile = self.load_profile(self.config)
        self.ledger = guard.AttemptLedger(self.dir, self.profile)
        self.carbon_url = "https://api.carbonintensity.org.uk/intensity/2026-12-07T09:00Z/fw48h"
        self.gen_url = "https://api.carbonintensity.org.uk/generation/2026-12-07T09:00Z/2026-12-07T10:00Z"

    def load_profile(self, config):
        path = self.dir / "profile.json"
        body = json.dumps(config).encode("utf-8")
        path.write_bytes(body)
        return guard.Profile.load(path, guard.sha(body))

    def record(self, slot, route, code, when=None):
        when = when or self.hour + (slot - 1) * HOUR + timedelta(minutes=10, seconds=len(self.ledger.read()))
        url = self.gen_url if route == "generation" else (
            "https://api.open-meteo.com/v1/forecast" if route in guard.SITES else
            f"https://api.carbonintensity.org.uk/intensity/{when:%Y-%m-%dT%H}:00Z/fw48h"
        )
        key = self.ledger.reserve(slot, route, when, url)
        self.ledger.append({"event": "response", "key": key, "status": code,
                            "utc": guard.timestamp(when + timedelta(microseconds=200)), "throttled": code in (403, 429),
                            "response_sha256": guard.sha(route.encode())})
        return key, url

    def demo_evidence(self, slot=1, *, noop=False, generation_partial=False, mixed_generation=False,
                      commit_after_deadline=False):
        profile = self.ledger.profile
        hour = self.hour + (slot - 1) * HOUR
        trigger = hour + timedelta(minutes=10, microseconds=100)
        deadline = profile.admit(trigger)[2]
        if slot == 1:
            claim_file = self.dir / "slot-1.claim.json"
            if not claim_file.exists():
                self.ledger.claim(slot, trigger, hour, deadline)
            claim = guard.read_json(claim_file)
            trigger = guard.evidence_time(claim["trigger_utc"], "fixture claim")
            deadline = guard.evidence_time(claim["dispatch_deadline_utc"], "fixture deadline")
        else:
            claim = {"slot": slot, "profile_sha256": profile.digest, "trigger_utc": guard.timestamp(trigger),
                     "dispatch_deadline_utc": guard.timestamp(deadline), "hour_utc": guard.utc(hour)}
        cycle = str(uuid.UUID(int=100 + slot))
        later = deadline + timedelta(seconds=3) if commit_after_deadline else trigger + timedelta(seconds=15)
        returned = {"slot": slot, "profile_sha256": profile.digest, "commit_confirmed": False,
                    "returned_utc": guard.timestamp(later + timedelta(seconds=1))}
        evidence = {
            "database": "gbcw_day5_project", "login": "gbcw_day5_bootstrap",
            "deployment_id": profile.deployment, "history_enabled": False, "latch_clear": True,
            "history_operation": "disabled", "cycle_ids": [cycle],
            "trigger_utc": trigger.isoformat(), "deadline_utc": deadline.isoformat(),
            "read_at": guard.timestamp(later + timedelta(seconds=2)), "outcomes": [],
            "dispatches": [], "receipts": [], "generation_rows": [],
        }
        counts = {"carbon": 1, "weather": 3, "generation": 9 if generation_partial else 18}
        participants = ["carbon", "weather"] if slot == 1 else ["carbon", "generation", "weather"]
        tasks = {}
        for index, task in enumerate(participants, 1):
            n = counts[task]
            unchanged = n if noop else int(task == "generation" and mixed_generation)
            status = "partial" if task == "generation" and generation_partial else "success"
            tasks[task] = {
                "task_key": task, "run_id": index, "outcome": status, "status": "success",
                "started_at": trigger.isoformat(), "finished_at": later.isoformat(),
                "observed_at": (later - timedelta(seconds=1)).isoformat(),
                "accepted_count": n, "inserted_rows": n-unchanged, "updated_rows": 0,
                "unchanged_rows": None if task == "carbon" else unchanged,
                "quarantine_failed": False, "source_id": 2 if task == "weather" else 1,
                "source_name": "open_meteo" if task == "weather" else "carbon_intensity",
                "endpoint": None,
            }
        if slot == 1:
            tasks["generation"] = {"task_key": "generation", "run_id": None,
                                   "outcome": "not_due", "reason": "cutover_has_no_closed_hours"}
        else:
            tasks["generation"].update(requested_start=self.hour.isoformat(), requested_end=hour.isoformat())
        evidence["outcomes"] = list(tasks.values())
        endpoints = ["carbon", *([] if slot == 1 else ["generation"]), *guard.SITES]
        for index, route in enumerate(endpoints, 1):
            called = (deadline - timedelta(microseconds=100) if commit_after_deadline and index == len(endpoints)
                      else trigger + timedelta(seconds=index, microseconds=70))
            attempt_key, url = self.record(slot, route, 200, called)
            task = "weather" if route in guard.SITES else route
            outcome = tasks[task]
            location = index if task == "weather" else None
            identity = {"run_id": outcome["run_id"], "operation": list(guard.SITES).index(route)+1 if location else 1,
                        "attempt": attempt_key[2]}
            if task != "weather":
                outcome["endpoint"] = url
            received, dispatched = called + timedelta(microseconds=500), called + timedelta(microseconds=700)
            response_sha = guard.sha(route.encode())
            evidence["dispatches"].append({
                **identity, "task_key": task, "city": route if location else None, "weather_location_id": location,
                "provider": "Open-Meteo" if location else "NESO", "http_status": 200, "outcome": "received",
                "response_sha256": response_sha, "started_at": called.isoformat(),
                "call_at": called.isoformat(), "finished_at": dispatched.isoformat(), "receipt_at": received.isoformat(),
            })
            n = 1 if location else counts[task]
            unchanged = n if noop else int(task == "generation" and mixed_generation)
            seal = guard.sha(f"fixture receipt {route}".encode())
            binding = {
                **identity, "deployment_id": profile.deployment, "cycle_id": cycle, "mode": "FORWARD" if task == "carbon" else None,
                "response_sha256": response_sha, "dataset": task, "location_id": location,
                "source_id": outcome["source_id"], "received_at": received.isoformat(),
                "collected_at": outcome["observed_at"],
            }
            evidence["receipts"].append({
                **identity, "task_key": task, "receipt_sha256": seal, "recomputed_receipt_sha256": seal,
                "status": outcome["outcome"], "version": 1, "binding": binding,
                "records": n, "inserted": n-unchanged, "updated": 0, "unchanged": unchanged,
                "snapshot_inserts": int(task == "carbon"), "assigned_nonnull": n-unchanged, "assignments_match_origins": True,
            })
            if task == "generation":
                for row_index in range(n):
                    offset = (row_index // 9) * HOUR / 2
                    retained = row_index < unchanged
                    evidence["generation_rows"].append({
                        "generation_id": row_index + 1000, "from": guard.utc(self.hour + offset),
                        "to": guard.utc(self.hour + offset + HOUR / 2), "fuel": sorted(FUELS)[row_index % 9],
                        "percentage": Decimal("10.2"), "observed_percentage": Decimal("10.2"),
                        "origin_run_id": 999 if retained else identity["run_id"], "origin_operation": 1, "origin_attempt": 1,
                        "observation_run_id": identity["run_id"], "observation_operation": 1, "observation_attempt": 1,
                        "source_path": f"/data/{row_index // 9}/generationmix/{row_index % 9}/perc",
                        "row_effect": "NO_OP" if retained else "INSERT",
                        "field_effect": "EQUAL_OBSERVED" if retained else "ASSIGNED_ON_INSERT",
                    })
        return claim, returned, evidence

    def accepted_preparation(self):
        claim, returned, evidence = self.demo_evidence()
        gate, _ = accept_readback.reconcile(self.ledger, 1, claim, returned, evidence)
        guard.durable_json(self.dir / "slot-1.returned.json", returned)
        guard.durable_json(self.dir / "slot-1.readback.json", evidence)
        for artifact in ("claim", "returned", "readback"):
            gate[f"{artifact}_sha256"] = guard.sha((self.dir / f"slot-1.{artifact}.json").read_bytes())
        guard.durable_json(self.dir / "slot-1.accepted.json", gate)
        return gate

    def test_profile_digest_and_protected_identity(self):
        with self.assertRaises(guard.Refused):
            guard.Profile.load(self.dir / "profile.json", "f" * 64)
        with self.assertRaises(guard.Refused):
            self.load_profile({**self.config, "deployment_id": self.config["protected_deployment_ids"][0]})
        with self.assertRaises(guard.Refused):
            self.load_profile({**self.config, "history_enabled": True})

    def test_admission_edges_and_missed_slot(self):
        for offset in (9, 13, 69, 73):
            with self.subTest(offset=offset), self.assertRaises(guard.Refused):
                self.profile.admit(self.hour + timedelta(minutes=offset))
        self.assertEqual(self.profile.admit(self.hour + timedelta(minutes=10))[0], 1)
        self.assertEqual(self.profile.admit(self.hour + timedelta(minutes=72))[0], 2)
        with self.assertRaises(FileNotFoundError):
            self.ledger.claim(2, self.hour + timedelta(minutes=70), self.hour + HOUR, self.profile.end)

    def test_one_slot_fallback_and_unique_claim(self):
        self.ledger = guard.AttemptLedger(self.dir, self.load_profile({
            **self.config, "slots": 1, "end_utc": guard.utc(self.hour + timedelta(minutes=15)),
        }))
        admission = self.hour + timedelta(minutes=10)
        slot, hour, deadline = self.ledger.profile.admit(admission)
        self.ledger.claim(slot, admission, hour, deadline)
        with self.assertRaises(FileExistsError):
            self.ledger.claim(slot, admission, hour, deadline)
        with self.assertRaises(guard.Refused):
            self.ledger.profile.admit(admission + HOUR)

    def test_route_validation_and_generation_due(self):
        self.assertEqual(guard.request_category(self.profile, 1, self.hour, self.carbon_url,
                                                {"allow_redirects": False}), "carbon")
        self.assertIsNone(self.profile.generation_bounds(1))
        with self.assertRaises(guard.Refused):
            guard.request_category(self.profile, 1, self.hour, self.gen_url, {"allow_redirects": False})
        self.assertEqual(guard.request_category(self.profile, 2, self.hour + HOUR, self.gen_url,
                                                {"allow_redirects": False}), "generation")
        with self.assertRaises(guard.Refused):
            guard.request_category(self.profile, 1, self.hour, self.carbon_url, {"allow_redirects": True})

    def test_ceiling_and_duplicate_logical_requests(self):
        for slot, endpoints in ((1, ("carbon", *guard.SITES)), (2, ("carbon", "generation", *guard.SITES))):
            for route in endpoints:
                self.record(slot, route, 503)
                self.record(slot, route, 200)
            with self.assertRaises(guard.Refused):
                self.ledger.reserve(slot, "carbon", self.hour + (slot - 1) * HOUR + timedelta(minutes=12), self.carbon_url)
        self.assertEqual(len(self.ledger.read()), 18)

    def test_throttle_and_uncertain_charge(self):
        now = self.hour + timedelta(minutes=10)
        deadline = self.profile.admit(now)[2]
        self.ledger.claim(1, now, self.hour, deadline)
        api = guard.bounded_get(self.ledger, 1, self.hour, deadline,
                                lambda *a, **k: SimpleNamespace(status_code=429, headers={}, content=b"throttled"), lambda: now)
        with self.assertRaises(guard.Refused):
            api(self.carbon_url, allow_redirects=False)
        self.assertEqual(self.ledger.read(), {(1, "carbon", 1): 429})
        with self.assertRaises(guard.Refused):
            self.ledger.check_stop()
        (self.dir / "HALTED.json").unlink()
        with self.assertRaisesRegex(guard.Refused, "provider stop"):
            self.ledger.reserve(1, "London", now, "https://api.open-meteo.com/v1/forecast")
        self.ledger.append({"event": "reserved", "key": [1, "London", 1], "utc": guard.timestamp(now),
                            "url": "https://api.open-meteo.com/v1/forecast"})
        with self.assertRaisesRegex(guard.Refused, "after provider throttling"):
            self.ledger.read()
        with tempfile.TemporaryDirectory() as clean:
            trial = guard.AttemptLedger(Path(clean), self.profile)
            trial.reserve(1, "carbon", now, self.carbon_url)
            with self.assertRaisesRegex(guard.Refused, "uncertain"):
                trial.read()

    def test_monotonic_deadline(self):
        now = self.hour + timedelta(minutes=10)
        ticks = iter((0, 300))
        deadline = self.profile.admit(now)[2]
        self.ledger.claim(1, now, self.hour, deadline)
        api = guard.bounded_get(self.ledger, 1, self.hour, deadline,
                                lambda *a, **k: self.fail("dispatch must not occur"),
                                lambda: now, lambda: next(ticks))
        with self.assertRaisesRegex(guard.Refused, "deadline"):
            api(self.carbon_url, allow_redirects=False)

    def test_committed_readback_and_corrupt_receipt(self):
        claim, returned, evidence = self.demo_evidence()
        gate, complete = accept_readback.reconcile(self.ledger, 1, claim, returned, evidence)
        self.assertEqual((gate["generation"], complete), ("not_due", []))
        evidence["receipts"][0]["attempt"] = 2
        with self.assertRaisesRegex(guard.Refused, "receipt identity"):
            accept_readback.reconcile(self.ledger, 1, claim, returned, evidence)

    def test_generation_records_and_completeness(self):
        bounds = self.profile.generation_bounds(2)
        rows = []
        for start in (self.hour, self.hour + HOUR / 2):
            rows.extend({"from": guard.utc(start), "to": guard.utc(start + HOUR / 2), "fuel": code}
                        for code in FUELS)
        self.assertEqual(guard.complete_generation_hours(rows, bounds), [guard.utc(self.hour)])
        self.assertEqual(guard.complete_generation_hours(rows[1:], bounds), [])
        with self.assertRaises(guard.Refused):
            guard.complete_generation_hours(rows + rows[:1], bounds)

    def test_continuation_requires_verified_prior_bundle(self):
        self.accepted_preparation()
        attempts, digest = self.ledger.read_evidence()
        guard.verify_prior(self.dir, self.profile, attempts, digest)
        (self.dir / "slot-1.readback.json").write_bytes(b"{}\n")
        with self.assertRaisesRegex(guard.Refused, "identity"):
            guard.verify_prior(self.dir, self.profile, attempts, digest)

    def test_invalid_dispatch_timestamp_errors_and_late_commit_allowed(self):
        claim, returned, evidence = self.demo_evidence(commit_after_deadline=True)
        self.assertGreater(guard.evidence_time(evidence["dispatches"][-1]["receipt_at"], "receipt"),
                           guard.evidence_time(claim["dispatch_deadline_utc"], "deadline"))
        accept_readback.reconcile(self.ledger, 1, claim, returned, evidence)
        row = evidence["dispatches"][0]
        at, received = row["call_at"], row["receipt_at"]
        for field, value in (
            ("call_at", "not-a-time"), ("call_at", "2026-12-07T09:10:01"),
            ("call_at", "2026-12-07T09:10:01+01:00"), ("call_at", "2026-12-07T09:09:58Z"),
            ("call_at", claim["dispatch_deadline_utc"]), ("receipt_at", "not-a-time"),
            ("receipt_at", at), ("receipt_at", returned["returned_utc"]),
        ):
            with self.subTest(field=field, value=value), self.assertRaises(guard.Refused):
                row[field] = value
                try:
                    accept_readback.reconcile(self.ledger, 1, claim, returned, evidence)
                finally:
                    row.update(call_at=at, receipt_at=received)

    def test_return_readback_claim_drift(self):
        claim, returned, evidence = self.demo_evidence()
        for field, value in (("deadline_utc", returned["returned_utc"]), ("read_at", claim["trigger_utc"])):
            original = evidence[field]
            with self.subTest(field=field), self.assertRaises(guard.Refused):
                evidence[field] = value
                try:
                    accept_readback.reconcile(self.ledger, 1, claim, returned, evidence)
                finally:
                    evidence[field] = original

    def test_valid_noop_and_nonzero_receipts_stay_distinct_from_display(self):
        claim, returned, evidence = self.demo_evidence(noop=True)
        gate, _ = accept_readback.reconcile(self.ledger, 1, claim, returned, evidence)
        self.assertFalse(gate["displayed_fresh_value_verified"])
        self.assertEqual(gate["fact_effects"]["carbon"]["forecast_snapshot_inserts"], 1)
        for task in ("carbon", "weather"):
            self.assertEqual(gate["fact_effects"][task]["fact_result"], "COMMITTED_FACT_NO_OP")
            row = next(row for row in evidence["outcomes"] if row["task_key"] == task)
            prior = row["accepted_count"]
            row["accepted_count"] = 0
            with self.assertRaisesRegex(guard.Refused, "accepted, inserted"):
                accept_readback.reconcile(self.ledger, 1, claim, returned, evidence)
            row["accepted_count"] = prior

    def test_well_formed_forged_digest_response_and_receipt_binding(self):
        claim, returned, evidence = self.demo_evidence()
        first = evidence["receipts"][0]
        for row, field, value in (
            (first, "receipt_sha256", "f"*64),
            (first, "recomputed_receipt_sha256", "f"*64),
            (first["binding"], "response_sha256", "f"*64),
            (evidence["dispatches"][0], "response_sha256", "f"*64),
            (first["binding"], "cycle_id", self.profile.deployment),
            (first["binding"], "attempt", 2),
            (first, "assignments_match_origins", False),
            (evidence["receipts"][1]["binding"], "location_id", 99),
        ):
            prior = row[field]
            with self.subTest(field=field), self.assertRaises(guard.Refused):
                row[field] = value
                try:
                    accept_readback.reconcile(self.ledger, 1, claim, returned, evidence)
                finally:
                    row[field] = prior

    def test_complete_generation_distinguishes_current_and_equal_fields(self):
        claim, returned, evidence = self.demo_evidence(slot=2, mixed_generation=True)
        gate, complete = accept_readback.reconcile(self.ledger, 2, claim, returned, evidence)
        self.assertEqual(complete, [guard.utc(self.hour)])
        self.assertEqual(gate["generation_fully_assigned_hours_utc"], [])
        self.assertEqual(gate["fact_effects"]["generation"]["assigned_nonnull_fields"], 17)
        evidence["generation_rows"][1]["origin_run_id"] = 999
        with self.assertRaisesRegex(guard.Refused, "assignment"):
            accept_readback.reconcile(self.ledger, 2, claim, returned, evidence)

    def test_partial_generation_preserves_physical_success_without_fresh_complete_hour(self):
        claim, returned, evidence = self.demo_evidence(slot=2, generation_partial=True)
        gate, complete = accept_readback.reconcile(self.ledger, 2, claim, returned, evidence)
        self.assertEqual((gate["generation"], complete), ("partial", []))
        self.assertEqual(gate["fact_effects"]["generation"]["inserted"], 9)
        evidence["generation_rows"].append({**evidence["generation_rows"][0]})
        with self.assertRaisesRegex(guard.Refused, "fact identity"):
            accept_readback.reconcile(self.ledger, 2, claim, returned, evidence)

    def test_ledger_loss_does_not_reset_budget(self):
        self.record(1, "carbon", 200)
        self.ledger.path.unlink()
        with self.assertRaisesRegex(guard.Refused, "lost or changed"):
            self.ledger.reserve(1, "carbon", self.hour + timedelta(minutes=10), self.carbon_url)

    def test_fresh_generation_hour_has_current_receipts_for_all_18_fields(self):
        claim, returned, evidence = self.demo_evidence(slot=2)
        gate, complete = accept_readback.reconcile(self.ledger, 2, claim, returned, evidence)
        self.assertEqual(gate["generation_fully_assigned_hours_utc"], complete)
        self.assertEqual(gate["fact_effects"]["generation"]["assigned_nonnull_fields"], 18)
        self.assertFalse(gate["displayed_fresh_value_verified"])

    def test_event_allowlist_readiness_and_exit(self):
        stamp = 1770000000123456789
        row = {"time": stamp // 10**9, "timeNano": stamp, "Type": "container", "Action": "start",
               "Actor": {"ID": "abc", "Attributes": {"name": "fixture", "secret": "must not appear"}}}
        stream = io.BytesIO((json.dumps(row) + "\n").encode("utf-8"))
        self.assertTrue(observe.observe(stream, self.dir, stamp, ("container", "start", "abc", stamp)))
        saved = (self.dir / "lifecycle.jsonl").read_bytes()
        self.assertNotIn(b"secret", saved)
        self.assertEqual(guard.read_json(self.dir / "lifecycle.eof.json")["sha256"], hashlib.sha256(saved).hexdigest())
        self.assertTrue((self.dir / "lifecycle.ready.json").exists())

    def test_event_partial_and_invalid_timestamp(self):
        with self.assertRaises(ValueError):
            observe.observe(io.BytesIO(b"{"), self.dir, 1, ("container", "start", "abc", 1))
        self.assertFalse((self.dir / "lifecycle.ready.json").exists())
        with self.assertRaises(ValueError):
            observe.project({"time": 1, "timeNano": 1_999, "Type": "container"})


class AnalysisTests(unittest.TestCase):
    def test_forecast_actual_independence_and_h_minus_two(self):
        hours = grid(J02_START - 2 * HOUR, J02_START + HOUR)
        facts = [{"period_start": hour + x, "period_end": hour + x + HOUR / 2,
                  "forecast_value": Decimal(206), "actual_value": Decimal(200)}
                 for hour in hours for x in (timedelta(0), HOUR / 2)]
        self.assertEqual(moving_actual(hours[-1:], carbon_hours(facts, hours))[J02_START]["mean"], 200)
        facts[0]["actual_value"] = None
        result = carbon_hours(facts, hours)
        self.assertEqual(result[hours[0]], {"forecast": Decimal(206), "actual": None})
        self.assertEqual(moving_actual(hours[-1:], result)[J02_START], {"complete_hours": 2, "mean": None})

    def test_nonexact_carbon_overlap_is_ineligible_for_hourly_and_paired_results(self):
        hour = J02_START
        rows = [
            {"period_start": hour + offset, "period_end": hour + offset + HOUR / 2,
             "forecast_value": Decimal(0), "actual_value": None}
            for offset in (timedelta(0), HOUR / 2)
        ]
        mix = {hour: {"shares": {"wind": Decimal("12.55")}}}
        clean = carbon_wind_context([hour], carbon_hours(rows, [hour]), mix)
        self.assertEqual((clean["forecast"]["usable"], clean["actual"]["usable"]), (1, 0))
        self.assertEqual(clean["rows"][hour]["paired_latest_forecast_gco2_kwh"], 0)
        rows.append({**rows[0], "period_end": hour + timedelta(minutes=40)})
        blocked = carbon_wind_context([hour], carbon_hours(rows, [hour]), mix)
        self.assertEqual((blocked["forecast"]["usable"], blocked["actual"]["usable"]), (0, 0))
        self.assertEqual(blocked["rows"][hour]["wind_share_pct"], Decimal("12.55"))

    def test_weighting_warning_missing_overlap_and_extra(self):
        rows = [{"fuel": fuel, "period_start": J02_START + step, "period_end": J02_START + end,
                 "percentage": Decimal(10 if step == timedelta(0) else 14)}
                for fuel in FUELS for step, end in ((timedelta(0), HOUR / 4), (HOUR / 4, HOUR))]
        self.assertEqual(generation_hours(rows, [J02_START])[J02_START]["shares"]["wind"], 13)
        self.assertTrue(generation_hours(rows, [J02_START])[J02_START]["warning"])
        for bad in (rows[1:], rows + rows[:1], rows + [{**rows[0], "fuel": "another"}]):
            self.assertFalse(generation_hours(bad, [J02_START])[J02_START]["complete"])

    def test_weather_h_and_h_plus_one_zero(self):
        rows = [
            {"city": "London", "valid_at": J02_START, "wind_speed_80m": Decimal(4), "sunshine_duration_seconds": 10},
            {"city": "London", "valid_at": J02_START + HOUR, "wind_speed_180m": Decimal(9), "sunshine_duration_seconds": 0},
        ]
        result = weather_hours(rows, [J02_START], ["London"])
        record = result["London", J02_START]
        self.assertEqual((record["wind80"], record["wind180"], record["sunshine"]), (4, None, 0))
        paired = pairs({J02_START: {"shares": {"wind": Decimal(1), "solar": Decimal(2)}}}, result)
        self.assertEqual(tuple(map(len, paired.values())), (1, 0, 1))

    def test_j02_strict_cutoff_and_no_pairs(self):
        rows = [{"intensity_id": 4, "period_start": J02_START, "period_end": J02_START + HOUR / 2, "actual_value": None}]
        candidates = [{"snapshot_id": index, "intensity_id": 4, "collected_at": collected_at, "forecast_value": Decimal(value)}
                      for index, (collected_at, value) in enumerate(((J02_START - HOUR, 241), (J02_START, 310)))]
        claim = j02(rows, candidates)
        self.assertEqual((len(claim), claim[J02_START]), (4, (241, None)))
        self.assertEqual(accuracy(claim), {"pairs": 0, "mae": None, "bias": None})


if __name__ == "__main__":
    unittest.main(verbosity=2)
