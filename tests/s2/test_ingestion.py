"""S2 synthetic tests. Database cases require the dedicated S2 Compose database."""

import hashlib
import json
import os
import sys
import unittest
from copy import deepcopy
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from unittest.mock import patch

import psycopg

import fetch_retry as retry
import ingest_data as app
from validation_schemas import (
    CARBON_SCHEMA,
    GENERATION_SCHEMA,
    WEATHER_FIELDS,
    WEATHER_SCHEMA,
    PayloadValidationError,
    carbon_batch,
    weather_batch,
)


H = datetime(2026, 11, 28, 10, tzinfo=timezone.utc)
HALF = timedelta(minutes=30)
COLLECTED = H - timedelta(hours=1)
CITIES = ("London", "Manchester", "Edinburgh")


def carbon(start=H, forecast=120, actual=100):
    return {
        "from": start.isoformat(),
        "to": (start + HALF).isoformat(),
        "intensity": {"forecast": forecast, "actual": actual, "index": "low"},
    }


def generation(start=H):
    return {
        "from": start.isoformat(),
        "to": (start + HALF).isoformat(),
        "generationmix": [
            {"fuel": fuel, "perc": Decimal("11.25")} for fuel in sorted(app.GENERATION_FUELS)
        ],
    }


def weather(sunshine=0, wind=5, hours=1):
    return {
        "latitude": 51.51147,
        "longitude": -0.13078,
        "utc_offset_seconds": 0,
        "hourly_units": {
            "wind_speed_80m": "km/h", "wind_direction_80m": "°",
            "wind_speed_180m": "km/h", "wind_direction_180m": "°",
            "sunshine_duration": "s",
        },
        "hourly": {
            "time": [(H + timedelta(hours=i)).strftime("%Y-%m-%dT%H:%M") for i in range(hours)],
            "wind_speed_80m": [wind] * hours,
            "wind_direction_80m": [None] * hours,
            "wind_speed_180m": [10] * hours,
            "wind_direction_180m": [360] * hours,
            "sunshine_duration": [sunshine] * hours,
        },
    }


class SyntheticCases(unittest.TestCase):
    def setUp(self):
        blocker = patch.object(retry.requests, "get", side_effect=AssertionError("Real HTTP forbidden"))
        blocker.start()
        self.addCleanup(blocker.stop)


class Offline(SyntheticCases):
    def test_O01_carbon_normalizes_and_collapses_equivalent_rows(self):
        original = carbon(forecast=0, actual=None)
        equivalent = deepcopy(original)
        shifted = timezone(timedelta(hours=1))
        equivalent["from"] = H.astimezone(shifted).isoformat()
        equivalent["to"] = (H + HALF).astimezone(shifted).isoformat()
        self.assertEqual(carbon_batch([original, equivalent]), ((H, H + HALF, Decimal(0), None, "low"),))
        with self.assertRaisesRegex(PayloadValidationError, "conflicting duplicate"):
            carbon_batch([original, carbon(forecast=1, actual=None)])

    def test_O02_carbon_rejects_bad_shapes_types_and_times(self):
        def with_measurement(field, value):
            row = carbon()
            row["intensity"][field] = value
            return row

        missing = carbon()
        del missing["intensity"]["actual"]
        fixtures = {
            "empty": [],
            "wrong top-level": {},
            "malformed nested": [{**carbon(), "intensity": []}],
            "missing required field": [missing],
            "invalid offset minutes": [{**carbon(), "from": "2026-11-28T09:00+00:60"}],
            "offset absent": [{**carbon(), "from": "2026-11-28T10:00:00"}],
            "malformed timestamp": [{**carbon(), "from": "2026-02-30T10:00:00Z"}],
            "end before start": [{**carbon(), "to": COLLECTED.isoformat()}],
            "short period": [{**carbon(), "to": "2026-11-28T10:15:00Z"}],
            "off-grid": [carbon(H + timedelta(minutes=1))],
            "boolean": [with_measurement("forecast", True)],
            "numeric string": [with_measurement("actual", "100")],
            "nan": [with_measurement("forecast", float("nan"))],
            "infinity": [with_measurement("actual", Decimal("Infinity"))],
            "negative": [with_measurement("actual", -1)],
            "overflow": [with_measurement("forecast", 10000000)],
            "nontext index": [with_measurement("index", 1)],
        }
        with patch.object(app.psycopg, "connect", side_effect=AssertionError("Unexpected fact access")):
            for name, rows in fixtures.items():
                with self.subTest(fixture=name), self.assertRaises(PayloadValidationError):
                    app.ingest_carbon(rows, COLLECTED)
            for collected in (H.replace(tzinfo=None), "not a datetime"):
                with self.subTest(collected=collected), self.assertRaises(PayloadValidationError):
                    app.ingest_carbon([carbon()], collected)
        print(f"EVIDENCE O02 rejected {len(fixtures)} payloads and two invalid collection times")

    def test_O03_generation_selection_preserves_accepted_scope(self):
        end = H + timedelta(hours=3)
        valid = generation()
        missing_fuel = generation(H + HALF)
        missing_fuel["generationmix"].pop()
        duplicate = generation(H + timedelta(hours=1))
        nonaligned = generation(H + timedelta(hours=1, minutes=45))
        outside = generation(end)
        periods, coverage = app._select_generation_periods(
            {"data": [valid, missing_fuel, duplicate, duplicate, nonaligned, outside]}, H, end
        )
        self.assertEqual(len(periods), 1)
        self.assertEqual(periods[0]["generationmix"], valid["generationmix"])
        self.assertEqual(coverage["coverage"], "PARTIAL")
        self.assertEqual(coverage["valid_periods"], 1)
        self.assertEqual(coverage["ignored_outside"], 1)
        self.assertEqual(len(coverage["invalid"]), 1)
        self.assertEqual(len(coverage["duplicate"]), 1)
        self.assertEqual(len(coverage["non_aligned_overlap"]), 2)
        self.assertEqual(coverage["percentage_quality"]["status"], "WARNING")
        self.assertEqual(coverage["percentage_quality"]["warnings"][0]["sum"], "101.25")
        self.assertEqual(app._generation_window(end, H.isoformat()), (H, end))
        print("EVIDENCE O03 PARTIAL: 1 valid of 6 slots; retained shares total 101.25%")

    def test_O04_generation_bad_numeric_slot_and_not_due(self):
        for value in (False, Decimal("NaN"), Decimal("Infinity"), Decimal("0.123"), "11.25", -1, 101):
            row = generation()
            row["generationmix"][0]["perc"] = value
            with self.subTest(value=value):
                selected, coverage = app._select_generation_periods({"data": [row]}, H, H + HALF)
                self.assertFalse(selected)
                self.assertEqual(len(coverage["invalid"]), 1)
        duplicate_fuel = generation()
        duplicate_fuel["generationmix"][1]["fuel"] = duplicate_fuel["generationmix"][0]["fuel"]
        with self.assertRaises(ValueError):
            app._generation_fuels(duplicate_fuel["generationmix"])
        with patch.object(app, "start_ingestion_run") as start, patch.object(app, "fetch_live_generation") as fetch:
            app.run_live_generation_ingestion("2099-01-01T00:00:00Z")
            start.assert_not_called()
            fetch.assert_not_called()
        print("EVIDENCE O04 seven bad percentages rejected; NOT_DUE performed no fetch or run logging")

    def test_O05_weather_null_zero_shape_range_and_time(self):
        payload = weather()
        self.assertEqual(weather_batch(payload), ((H, Decimal(5), None, Decimal(10), Decimal(360), Decimal(0)),))
        self.assertEqual(weather_batch(weather(hours=48), expected_hours=48)[-1][0], H + timedelta(hours=47))
        duplicate = weather(hours=2)
        duplicate["hourly"]["time"][1] = duplicate["hourly"]["time"][0]
        malformed = {"utc_offset_seconds": 0, "hourly": {}}
        off_grid = weather()
        off_grid["hourly"]["time"] = ["2026-11-28T10:01Z"]
        non_utc = weather()
        non_utc["hourly"]["time"] = ["2026-11-28T10:00+01:00"]
        wrong_length = weather()
        wrong_length["hourly"]["wind_speed_80m"] = []
        all_null = weather()
        for field in WEATHER_FIELDS:
            all_null["hourly"][field] = [None]
        bad = [
            duplicate, malformed, off_grid, non_utc, wrong_length, all_null,
            {**payload, "utc_offset_seconds": False}, {**payload, "utc_offset_seconds": 3600},
            weather(sunshine=3601), weather(sunshine=False), weather(wind=float("inf")),
            weather(wind="12"), weather(wind=-1),
        ]
        for i, fixture in enumerate(bad):
            with self.subTest(i=i), self.assertRaises(PayloadValidationError):
                weather_batch(fixture)
        with self.assertRaises(PayloadValidationError):
            weather_batch(payload, expected_hours=48)
        print(f"EVIDENCE O05 preserved null and zero; rejected {len(bad)} invalid fixtures plus wrong live count")

    def test_O06_pandera_enforced_on_all_three_paths(self):
        examples = [
            (CARBON_SCHEMA, lambda: app.ingest_carbon([carbon()], COLLECTED), "carbon"),
            (GENERATION_SCHEMA, lambda: app.ingest_generation([generation()]), "generation"),
            (WEATHER_SCHEMA, lambda: weather_batch(weather()), "weather"),
        ]
        # Wrap the real schema: aligned raw shapes can still fail typed validation.
        for schema, action, name in examples:
            with self.subTest(dataset=name), patch.object(schema, "validate", wraps=schema.validate) as validate:
                if name == "weather":
                    action()
                else:
                    with patch.object(app.psycopg, "connect", side_effect=RuntimeError("write boundary")):
                        with self.assertRaisesRegex(RuntimeError, "write boundary"):
                            action()
                validate.assert_called_once()
        off_grid = generation(H + timedelta(minutes=1))
        with patch.object(app.psycopg, "connect", side_effect=AssertionError("Unexpected fact access")):
            with self.assertRaises(PayloadValidationError):
                app.ingest_generation([off_grid])
        print("EVIDENCE O06 all three real DataFrame schemas called; off-grid Generation blocked before DB")


class PostgreSQL(SyntheticCases):
    @classmethod
    def setUpClass(cls):
        if os.getenv("S2_TEST_ONLY") != "gb-carbon-s2-20261128-r1":
            raise RuntimeError("S2 isolated database authorization marker missing")
        expected = {"host": "db-s2", "dbname": "gb_s2_synthetic", "user": "gb_s2_test"}
        if any(app.DB_CONFIG.get(key) != value for key, value in expected.items()):
            raise RuntimeError("S2 database endpoint or identity mismatch")
        with psycopg.connect(**app.DB_CONFIG) as conn:
            identity = conn.execute("SELECT current_database(), current_user, host(inet_server_addr())").fetchone()
        if identity != (expected["dbname"], expected["user"], os.environ["S2_TEST_DATABASE_IP"]):
            raise RuntimeError("Authenticated database address or identity mismatch")

    def scalar(self, query):
        with psycopg.connect(**app.DB_CONFIG) as conn:
            return conn.execute(query).fetchone()[0]

    def outcome(self):
        with psycopg.connect(**app.DB_CONFIG) as conn:
            return conn.execute(
                "SELECT status, inserted_rows, updated_rows, finished_at IS NOT NULL "
                "FROM ingestion_runs ORDER BY run_id DESC LIMIT 1"
            ).fetchone()

    def carbon_state(self):
        with psycopg.connect(**app.DB_CONFIG) as conn:
            return {
                "facts": conn.execute(
                    "SELECT intensity_id, period_start, period_end, forecast_value, actual_value, "
                    "intensity_index, last_collected_at FROM carbon_intensity ORDER BY intensity_id"
                ).fetchall(),
                "snapshots": conn.execute(
                    "SELECT snapshot_id, intensity_id, collected_at, forecast_value "
                    "FROM carbon_forecast_snapshots ORDER BY snapshot_id"
                ).fetchall(),
            }

    def run_carbon(self, rows, collected=COLLECTED):
        app.run_live_carbon_ingestion(lambda: (rows, collected))

    def test_P01_authentication_and_schema_identity(self):
        self.assertEqual(psycopg.pq.__impl__, "binary")
        self.assertEqual(os.getuid(), 65532)
        with self.assertRaises(psycopg.OperationalError):
            psycopg.connect(**{**app.DB_CONFIG, "password": "s2-intentionally-invalid-fixture"})
        self.assertEqual(
            self.scalar("SELECT count(*) FROM information_schema.tables WHERE table_schema='public'"), 8
        )
        self.assertEqual(
            self.scalar("SELECT count(*) FROM information_schema.table_constraints "
                        "WHERE table_schema='public' AND constraint_type='FOREIGN KEY'"), 7
        )
        print("EVIDENCE P01 authenticated expected isolated server; wrong password denied; eight tables, seven FK")

    def test_P02_carbon_commit_replay_prior_actual_and_snapshot_identity(self):
        self.assertEqual(self.scalar("SELECT count(*) FROM carbon_intensity"), 0)
        self.run_carbon([carbon(), carbon()])
        self.assertEqual(self.outcome(), ("success", 1, 0, True))
        first = self.carbon_state()
        self.assertEqual(len(first["facts"]), 1)
        self.assertEqual(len(first["snapshots"]), 1)
        self.assertEqual(first["snapshots"][0][3], Decimal("120"))
        self.run_carbon([carbon()])
        self.assertEqual(self.outcome(), ("success", 0, 0, True))
        self.assertEqual(self.carbon_state(), first)
        later = COLLECTED + timedelta(minutes=10)
        self.run_carbon([carbon(forecast=130, actual=None)], later)
        self.assertEqual(self.outcome(), ("success", 0, 1, True))
        baseline = self.carbon_state()
        self.assertEqual(baseline["facts"][0][3:5], (Decimal("130"), Decimal("100")))
        self.assertEqual([row[3] for row in baseline["snapshots"]], [Decimal("120"), Decimal("130")])
        with self.assertRaisesRegex(PayloadValidationError, "conflicting forecast"):
            self.run_carbon([carbon(forecast=140, actual=None)], later)
        self.assertEqual(self.outcome(), ("failed", 0, 0, True))
        self.assertEqual(self.carbon_state(), baseline)
        print("EVIDENCE P02 1 fact, 2 historical snapshots; replay no-op; actual 100 preserved; conflicting snapshot rolled back")

    def test_P03_late_snapshot_failure_rolls_back_update_insert_and_snapshot(self):
        before = self.carbon_state()
        self.assertEqual((len(before["facts"]), len(before["snapshots"])), (1, 2))
        write = app._write_carbon_snapshot
        written = []

        def fail_after_first_snapshot(conn, intensity_id, collected_at, forecast):
            if written:
                self.assertEqual(conn.execute("SELECT count(*) FROM carbon_intensity").fetchone()[0], 2)
                self.assertEqual(conn.execute("SELECT forecast_value FROM carbon_intensity WHERE period_start=%s", (H,)).fetchone()[0], Decimal("145"))
                self.assertEqual(conn.execute("SELECT count(*) FROM carbon_forecast_snapshots").fetchone()[0], 3)
                conn.execute("SELECT 1 / 0")
            write(conn, intensity_id, collected_at, forecast)
            written.append(intensity_id)

        with patch.object(app, "_write_carbon_snapshot", side_effect=fail_after_first_snapshot):
            with self.assertRaises(psycopg.errors.DivisionByZero):
                self.run_carbon(
                    [carbon(forecast=145, actual=None), carbon(H + HALF, forecast=150, actual=None)],
                    COLLECTED + timedelta(minutes=20),
                )
        self.assertEqual(len(written), 1)
        after = self.carbon_state()
        self.assertEqual(after, before)
        self.assertEqual(self.outcome(), ("failed", 0, 0, True))
        for label, state in (("before", before), ("after", after)):
            payload = json.dumps(state, default=str, sort_keys=True)
            print(f"EVIDENCE P03 {label} sha256={hashlib.sha256(payload.encode()).hexdigest()} state={payload}")
        print("EVIDENCE P03 in transaction: 2 facts, updated forecast 145, 3 snapshots; after fault: 1 fact and 2 snapshots, zero committed changes")

    def test_P04_pandera_rejection_keeps_fact_tables_unchanged(self):
        before = self.carbon_state()
        with self.assertRaisesRegex(PayloadValidationError, "invalid typed batch"):
            self.run_carbon([carbon(forecast=-1)], COLLECTED + timedelta(minutes=30))
        self.assertEqual(self.outcome(), ("failed", 0, 0, True))
        self.assertEqual(self.carbon_state(), before)
        before_gen = self.scalar("SELECT count(*) FROM generation_mix")
        with self.assertRaisesRegex(PayloadValidationError, "invalid typed batch"):
            app.ingest_generation([generation(H + timedelta(minutes=1))])
        self.assertEqual(self.scalar("SELECT count(*) FROM generation_mix"), before_gen)
        before_weather = self.scalar("SELECT count(*) FROM weather_hourly")
        with patch.object(app, "_weather_utc_hour", return_value=H), patch.object(app, "fetch_live_weather", side_effect=[weather(hours=48), weather(hours=48), weather(3601, hours=48)]):
            with self.assertRaisesRegex(PayloadValidationError, "invalid typed batch"):
                app.run_live_weather_ingestion()
        self.assertEqual(self.outcome(), ("failed", 0, 0, True))
        self.assertEqual(self.scalar("SELECT count(*) FROM weather_hourly"), before_weather)
        print("EVIDENCE P04 all three schemas rejected invalid batches; no facts changed")

    def test_P05_generation_partial_response_replay_and_no_valid_failure(self):
        malformed = generation(H + HALF)
        malformed["generationmix"].pop()
        selected, coverage = app._select_generation_periods({"data": [generation(), malformed]}, H, H + timedelta(hours=1))
        with patch.object(app, "fetch_live_generation", return_value=(selected, coverage)):
            app.run_live_generation_ingestion("2020-01-01T00:00:00Z")
            self.assertEqual(self.outcome(), ("success", 9, 0, True))
            app.run_live_generation_ingestion("2020-01-01T00:00:00Z")
            self.assertEqual(self.outcome(), ("success", 0, 0, True))
        rejected, missing = app._select_generation_periods({"data": [malformed]}, H, H + timedelta(hours=1))
        with patch.object(app, "fetch_live_generation", return_value=(rejected, missing)):
            with self.assertRaisesRegex(ValueError, "No valid Generation periods"):
                app.run_live_generation_ingestion("2020-01-01T00:00:00Z")
        self.assertEqual(self.outcome(), ("failed", 0, 0, True))
        self.assertEqual(self.scalar("SELECT count(*) FROM generation_mix"), 9)
        self.assertEqual(self.scalar("SELECT sum(percentage) FROM generation_mix"), Decimal("101.25"))
        print("EVIDENCE P05 9 committed rows; replay 0/0; no-valid failure 0/0; no normalization")

    def test_P06_weather_three_cities_null_zero_and_replay(self):
        with patch.object(app, "_weather_utc_hour", return_value=H), patch.object(app, "fetch_live_weather", side_effect=[weather(hours=48)] * 3) as source:
            app.run_live_weather_ingestion()
        self.assertEqual(self.outcome(), ("success", 144, 0, True))
        requested = [(float(c.args[0]), float(c.args[1])) for c in source.call_args_list]
        self.assertEqual(requested, [(51.51147, -0.13078), (53.4808, -2.2426), (55.9533, -3.1883)])
        with patch.object(app, "_weather_utc_hour", return_value=H), patch.object(app, "fetch_live_weather", side_effect=[weather(wind=None, hours=48)] * 3):
            app.run_live_weather_ingestion()
        self.assertEqual(self.outcome(), ("success", 0, 0, True))
        self.assertEqual(
            self.scalar("SELECT count(*) FROM weather_hourly WHERE wind_speed_80m=5 "
                        "AND sunshine_duration_seconds=0 AND wind_direction_80m IS NULL"), 144
        )
        self.assertEqual(self.scalar("SELECT count(DISTINCT location_id) FROM weather_hourly"), 3)
        print("EVIDENCE P06 144 forecast rows for 3 cities; preserved wind on null; sunshine zero and field null retained")


if __name__ == "__main__":
    if len(sys.argv) != 2 or sys.argv[1] not in ("offline", "postgres"):
        raise SystemExit("Specify offline or postgres")
    case = Offline if sys.argv[1] == "offline" else PostgreSQL
    result = unittest.TextTestRunner(verbosity=2).run(unittest.defaultTestLoader.loadTestsFromTestCase(case))
    sys.exit(not result.wasSuccessful())
