
"""Targeted Weather correction, bound to the immutable J-R3 Weather deck."""

from copy import deepcopy
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from hashlib import sha256
import json
import os
from pathlib import Path
import unittest
from unittest.mock import Mock, patch

import psycopg

import fetch_retry as retry
import ingest_data as app
from ingestion_metadata import TaskRun
from validation_schemas import PayloadValidationError, weather_batch


H = datetime(2030, 1, 2, 10, tzinfo=timezone.utc)
HOUR = timedelta(hours=1)
DECK_SHA256 = "a92e04eef0d623e88e929cfc08f8c2c604601aebb28319ed9f5259e0c1d56fca"


def load_deck():
    data = Path(os.environ["WEATHER_JR3_DECK"]).read_bytes()
    if sha256(data).hexdigest() != DECK_SHA256:
        raise ValueError("Unexpected J-R3 fixture digest")
    return json.loads(data)


def control(city="London"):
    return deepcopy(load_deck()["controls"][city])


def variant(name, index=0, city="London"):
    case = load_deck()["scenarios"][name]
    payload = control(city)
    change = case["patches"][index]
    if "set" in change:
        for path, value in change["set"].items():
            record, key = pointer(payload, path)
            record[key] = value
    elif "remove" in change:
        for path in change["remove"]:
            record, key = pointer(payload, path)
            del record[key]
    elif "remove_index_from_all_hourly_arrays" in change:
        for values in payload["hourly"].values():
            del values[change["remove_index_from_all_hourly_arrays"]]
    elif "swap_positions_across_all_hourly_arrays" in change:
        left, right = change["swap_positions_across_all_hourly_arrays"]
        for values in payload["hourly"].values():
            values[left], values[right] = values[right], values[left]
    else:
        raise ValueError(f"Unsupported Weather fixture patch for {case['id']}")
    return payload


def pointer(record, path):
    *keys, last = path.strip("/").split("/")
    for key in keys:
        record = record[int(key) if isinstance(record, list) else key]
    return record, int(last) if isinstance(record, list) else last


def shifted(payload):
    for index, value in enumerate(payload["hourly"]["time"]):
        payload["hourly"]["time"][index] = (datetime.fromisoformat(value) + HOUR).isoformat()
    return payload


class Offline(unittest.TestCase):
    def test_W01_W06_W15_W16_W18_controls(self):
        controls = load_deck()["controls"]
        for city in ("London", "Manchester", "Edinburgh"):
            self.assertEqual(len(weather_batch(controls[city])), 48)
        rows = weather_batch(control())
        self.assertEqual(rows[0], (H, 10, 0, 20, 180, 0))
        self.assertEqual(rows[1], (H + HOUR, 11, 1, 21, 181, 3600))
        extra = control()
        extra["hourly_units"]["unconsumed_measurement"] = "unknown"
        self.assertEqual(weather_batch(extra), rows)
        nullable = weather_batch(variant("nullable-values"))
        self.assertEqual(nullable[0][-1], Decimal(0))
        self.assertIsNone(nullable[1][-1])
        with self.assertRaises(PayloadValidationError):
            weather_batch(variant("nullable-values", 1))

    def test_W02_W05_W07_W11_W17_quarantine_reasons(self):
        probes = [
            ("W02", variant("unit-missing"), "missing required hourly units"),
            ("W03", variant("unit-missing", 1), "missing required hourly units"),
            ("W04", variant("unit-mismatch"), "incompatible unit for wind_speed_80m"),
            ("W05", variant("unit-mismatch", 1), "incompatible unit for sunshine_duration"),
            ("W07", variant("duplicate"), "duplicate normalized timestamp"),
            ("W09", variant("utc"), "invalid timestamp"),
            ("W09", variant("utc", 2), "zero UTC offset"),
            ("W09", variant("utc", 3), "missing required fields"),
            ("W10", variant("irregular-spacing"), "invalid typed batch"),
            ("W11", variant("unordered"), "timestamps out of order"),
            ("W17", variant("sunshine-boundary"), "invalid typed batch"),
        ]
        for case, payload, reason in probes:
            with self.subTest(case=case, reason=reason):
                with self.assertRaisesRegex(PayloadValidationError, reason):
                    weather_batch(payload)

    def test_W08_supplemental_mixed_utc_duplicate(self):
        for text in ("2030-01-02T10:00Z", "2030-01-02T10:00:00+00:00"):
            with self.subTest(text=text):
                payload = control()
                payload["hourly"]["time"][0] = text
                self.assertEqual(weather_batch(payload)[0][0], H)
                payload["hourly"]["time"][1] = "2030-01-02T10:00"
                with self.assertRaisesRegex(PayloadValidationError, "duplicate normalized timestamp"):
                    weather_batch(payload)

    def test_W12_W14_coverage_and_supplemental_shift(self):
        rows = weather_batch(control())
        complete = app._weather_coverage(rows, H, H)
        self.assertEqual(complete["coverage_status"], "complete")
        self.assertEqual(complete["returned_last_valid_at"], (H + 47 * HOUR).isoformat())
        gap = app._weather_coverage(weather_batch(variant("missing-hour")), H, H)
        self.assertEqual((gap["coverage_status"], gap["validated_hours"],
                          gap["missing_internal_hours"], gap["missing_requested_hours"]), ("partial", 47, 1, 1))
        later = weather_batch(shifted(control()))
        self.assertEqual(len(later), 48)
        with self.assertRaisesRegex(PayloadValidationError, "outside the requested forecast window"):
            app._weather_coverage(later, H, H)
        self.assertEqual(app._weather_coverage(later, H, H + HOUR)["coverage_status"], "complete")
        self.assertEqual(app._weather_coverage(rows, H, H + HOUR)["coverage_status"], "complete")


class OfflineRecovery(unittest.TestCase):
    def test_W05_independent_mixed_unit_fixture_and_direction(self):
        mixed = variant("unit-mismatch", 2)
        with self.assertRaisesRegex(PayloadValidationError, "incompatible unit for wind_speed_180m"):
            weather_batch(mixed)
        # Isolate the second incompatible unit without changing the original case.
        mixed["hourly_units"]["wind_speed_180m"] = control()["hourly_units"]["wind_speed_180m"]
        with self.assertRaisesRegex(PayloadValidationError, "incompatible unit for wind_direction_180m"):
            weather_batch(mixed)

    def test_W09_nonzero_explicit_timestamp_offset(self):
        with self.assertRaisesRegex(PayloadValidationError, "invalid UTC timestamp") as rejected:
            weather_batch(variant("utc", 1))
        self.assertEqual(str(rejected.exception.__cause__), "Weather: expected UTC timestamps")


class Database(unittest.TestCase):
    def test_W19_W23_isolated_end_to_end(self):
        namespace = os.environ["WEATHER_TEST_NAMESPACE"]
        params = app.DB_CONFIG
        self.assertTrue(namespace.startswith("gb-weather-correction-"))
        self.assertEqual((params["host"], params["dbname"], params["user"]),
                         (namespace + "-db", "weather_fixture", "gb_collector"))
        secrets = Path("/run/weather-test")
        params["password"] = (secrets / "collector").read_text(encoding="ascii")
        verifier = {
            **params,
            "user": "weather_verifier",
            "password": (secrets / "verifier").read_text(encoding="ascii"),
        }
        with psycopg.connect(**verifier) as conn:
            self.assertEqual(conn.execute("SELECT current_database(), current_user").fetchone(),
                             ("weather_fixture", "weather_verifier"))

        def query(sql, args=()):
            with psycopg.connect(**verifier) as conn:
                return conn.execute(sql, args).fetchall()

        def facts():
            return query("SELECT * FROM weather_hourly ORDER BY location_id, valid_at")

        def freshness():
            return query("SELECT last_successful_observation FROM ingestion_meta.dataset_freshness "
                         "WHERE dataset='weather'")

        def outcome():
            return query("SELECT outcome FROM ingestion_meta.task_outcomes ORDER BY recorded_at DESC LIMIT 1")[0][0]

        receive = TaskRun.received

        def collect(payloads, observed, rejected=None):
            def received(run, payload):
                receive(run, payload, at=observed)

            def provider(url, **kwargs):
                self.assertEqual(url, "https://api.open-meteo.com/v1/forecast")
                self.assertEqual({key: kwargs["params"][key] for key in
                                 ("timezone", "wind_speed_unit", "forecast_hours", "timeformat")},
                                 {"timezone": "UTC", "wind_speed_unit": "kmh",
                                  "forecast_hours": 48, "timeformat": "iso8601"})
                return Mock(status_code=200, headers={}, json=Mock(return_value=next(source)))

            source = iter(payloads)
            with patch.object(TaskRun, "received", received), \
                 patch.object(app, "_weather_utc_hour", return_value=H), \
                 patch.object(retry.requests, "get", side_effect=provider) as http:
                if rejected:
                    with self.assertRaisesRegex(PayloadValidationError, rejected):
                        app.run_live_weather_ingestion()
                else:
                    app.run_live_weather_ingestion()
                self.assertEqual(http.call_count, len(payloads))

        self.assertEqual(facts(), [])
        originals = [control(city) for city in ("London", "Manchester", "Edinburgh")]
        partial = variant("missing-hour")
        collect([partial, *originals[1:]], HOUR + H)
        self.assertEqual(outcome(), "partial")
        self.assertEqual(len(facts()), 143)
        self.assertEqual(query("""SELECT count(*) FROM weather_hourly JOIN locations USING(location_id)
                                  WHERE city='London' AND valid_at=%s""", (H + HOUR,)), [(0,)])
        self.assertEqual(query("""SELECT provenance->0->>'missing_requested_hours'
                                  FROM ingestion_meta.task_runs ORDER BY run_id DESC LIMIT 1"""), [("1",)])

        nullable = variant("nullable-values")
        collect([nullable, *originals[1:]], H + 2 * HOUR)
        self.assertEqual(outcome(), "success")
        self.assertEqual(query("""SELECT sunshine_duration_seconds FROM weather_hourly JOIN locations USING(location_id)
                                  WHERE city='London' AND valid_at IN (%s,%s) ORDER BY valid_at""",
                               (H, H + HOUR)), [(0,), (None,)])
        collect(originals, H + 3 * HOUR)
        self.assertEqual(len(facts()), 144)

        # T2's two exact join keys for [H,H+1h) must locate wind and prior-hour
        # sunshine independently. Values differ deliberately to detect a shift.
        self.assertEqual(query("""
            SELECT wind.wind_speed_80m, wind.sunshine_duration_seconds, sun.sunshine_duration_seconds
            FROM locations l
            JOIN weather_hourly wind ON wind.location_id=l.location_id AND wind.valid_at=%s
            JOIN weather_hourly sun ON sun.location_id=l.location_id AND sun.valid_at=wind.valid_at+interval '1 hour'
            WHERE l.city='London'
            """, (H,)), [(10, 0, 3600)])

        accepted = facts()
        success = freshness()
        self.assertEqual(success, [(H + 3 * HOUR,)])
        bad = variant("invalid-updates", city="Edinburgh")
        earlier_changes = control()
        earlier_changes["hourly"]["wind_speed_80m"][0] = 99
        collect([earlier_changes, originals[1], bad], H + 4 * HOUR, "invalid typed batch")
        self.assertEqual(outcome(), "failed")
        self.assertEqual(facts(), accepted)
        self.assertEqual(freshness(), success)
        collect([variant("unit-missing")], H + 5 * HOUR, "missing required hourly units")
        collect([shifted(control())], H + 6 * HOUR, "outside the requested forecast window")
        self.assertEqual(facts(), accepted)
        self.assertEqual(freshness(), success)
        evidence = query("""
            SELECT t.task_key,q.reason,jsonb_typeof(q.payload->'excerpt'),
                   t.provenance->-1->>'returned_timestamp_count',
                   t.provenance->-1 ? 'earliest_requested_start',
                   r.rows_inserted,r.rows_updated,
                   (SELECT array_agg(a.attempt ORDER BY a.operation) FROM ingestion_meta.fetch_attempts a
                    WHERE a.run_id=q.run_id),
                   (SELECT bool_and(a.outcome='received') FROM ingestion_meta.fetch_attempts a
                    WHERE a.run_id=q.run_id)
            FROM ingestion_meta.quarantine q JOIN ingestion_meta.task_runs t USING(run_id)
            JOIN (SELECT run_id,inserted_rows AS rows_inserted,updated_rows AS rows_updated
                  FROM ingestion_runs) r USING(run_id)
            ORDER BY q.run_id
            """)
        self.assertEqual(evidence, [
            ("weather", "Weather: invalid typed batch", "object", "48", True, 0, 0, [1, 1, 1], True),
            ("weather", "Weather: missing required hourly units", "object", "48", True, 0, 0, [1], True),
            ("weather", "Weather: timestamps outside the requested forecast window", "object", "48", True, 0, 0, [1], True),
        ])
        collect([nullable, *originals[1:]], H + 7 * HOUR)
        self.assertEqual(outcome(), "success")
        self.assertEqual(facts(), accepted)
        self.assertEqual(freshness(), [(H + 7 * HOUR,)])
        self.assertEqual(query("""SELECT unchanged_rows, accepted_count, validation_version
                                  FROM ingestion_meta.task_runs ORDER BY run_id DESC LIMIT 1"""),
                         [(144, 144, "weather-pandera-v2")])
        print("W19-W23: 3 linked durable quarantines, zero affected writes, one attempt per operation, "
              "144 facts preserved, rejected freshness unchanged, replay 144 unchanged, T2 H/H+1 verified")

