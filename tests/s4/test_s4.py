"""Deterministic S4 acceptance on mocks and a dedicated synthetic PostgreSQL target."""
from datetime import datetime, timedelta, timezone
from email.utils import format_datetime
import os
import subprocess
import sys
import unittest
from unittest.mock import Mock, patch

import psycopg
import requests

import fetch_retry as retry
import ingest_data as app
import run_hourly
from validation_schemas import PayloadValidationError


H = datetime(2026, 11, 28, 10, tzinfo=timezone.utc)


def response(status=200, payload=None, retry_after=None):
    return Mock(status_code=status, headers={} if retry_after is None else {"Retry-After": retry_after},
                json=Mock(return_value=payload))


def carbon(forecast=100):
    return {"data": [{"from": H.isoformat(), "to": (H+timedelta(minutes=30)).isoformat(),
                      "intensity": {"forecast": forecast, "actual": None, "index": "low"}}]}


def generation(url):
    h = datetime.fromisoformat(url.split("/")[-2])
    half = timedelta(minutes=30)
    fuels = [{"fuel": fuel, "perc": 11 if fuel != "wind" else 12}
             for fuel in sorted(app.GENERATION_FUELS)]
    return {"data": [
        {"from": h.isoformat(), "to": (h+half).isoformat(), "generationmix": fuels},
        {"from": (h+half).isoformat(), "to": (h+2*half).isoformat(), "generationmix": fuels[:-1]},
    ]}


def weather():
    return {"utc_offset_seconds": 0, "hourly_units": {
            "wind_speed_80m": "km/h", "wind_direction_80m": "°",
            "wind_speed_180m": "km/h", "wind_direction_180m": "°",
            "sunshine_duration": "s",
        }, "hourly": {
        "time": [(H+timedelta(hours=i)).strftime("%Y-%m-%dT%H:%M") for i in range(48)],
        "wind_speed_80m": [6]*48, "wind_direction_80m": [None]*48,
        "wind_speed_180m": [9]*48, "wind_direction_180m": [20]*48,
        "sunshine_duration": [0]*48,
    }}


class Offline(unittest.TestCase):
    def exercise(self, responses, *, succeeds=True):
        now = [0]
        waits = []

        def sleep(delay):
            waits.append(delay)
            now[0] += delay

        with patch.object(retry.requests, "get", side_effect=responses) as http:
            args = ("https://fixture.invalid",)
            options = dict(clock=lambda: now[0], sleep=sleep, wall_time=lambda: H)
            if succeeds:
                self.assertEqual(retry.fetch(*args, **options).status_code, 200)
            else:
                with self.assertRaises(retry.FetchFailure):
                    retry.fetch(*args, **options)
            self.assertTrue(all(call.kwargs["allow_redirects"] is False for call in http.call_args_list))
            self.assertTrue(all(call.kwargs["timeout"].total <= 20 for call in http.call_args_list))
            return http.call_count, waits

    def test_O401_timeout_exhaustion_and_permanent(self):
        self.assertEqual(self.exercise([requests.Timeout(), response()]), (2, [1]))
        self.assertEqual(self.exercise([response(503), response(503)], succeeds=False), (2, [1]))
        for reply in (response(401), response(301), requests.exceptions.SSLError(), requests.exceptions.ProxyError()):
            self.assertEqual(self.exercise([reply], succeeds=False), (1, []))
        print("O401 timeout recovery 2, exhaustion 2, permanent/redirect/TLS/proxy 1 each")

    def test_O402_retry_after(self):
        for header, delay in (("4", 4), (format_datetime(H+timedelta(seconds=8), usegmt=True), 8), ("invalid", 1)):
            self.assertEqual(self.exercise([response(429, retry_after=header), response()]), (2, [delay]))
        self.assertEqual(self.exercise([response(429, retry_after="90")], succeeds=False), (1, []))
        print("O402 Retry-After seconds and HTTP date respected; excessive delay deferred without sleeping")

    def test_O403_budget_and_hourly_scheduler(self):
        now = [0]
        def elapsed_get(*args, **kwargs):
            now[0] += 74
            return response(503)
        with patch.object(retry.requests, "get", side_effect=elapsed_get) as http:
            with self.assertRaisesRegex(retry.FetchFailure, "deferred"):
                retry.fetch("https://fixture.invalid", clock=lambda: now[0],
                            sleep=lambda n: self.fail("No late sleep permitted"))
            self.assertEqual(http.call_count, 1)
        durations = [(12, 0, 3588), (3602, 1, 0), (300, "timeout", 3300), (10, 0, 3590)]
        for duration, code, expected in durations:
            def child(args, *, check, timeout):
                self.assertFalse(check)
                self.assertEqual(timeout, 300)
                if code == "timeout":
                    raise subprocess.TimeoutExpired(args, timeout)
                return Mock(returncode=code)
            self.assertEqual(run_hourly.run_cycle(clock=iter((0, duration)).__next__, execute=child), expected)
        print("O403 elapsed budget deferral; synchronous waits 3588/0/3300/3590 for normal/overrun/timeout/recovery")


class Database(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        if (os.getenv("S4_TEST_ONLY"), app.DB_CONFIG["host"], app.DB_CONFIG["dbname"], app.DB_CONFIG["user"]) != (
            "gb-carbon-s4-20261128-r1", "db-fresh", "gb_s4_fresh", "gb_s4_collect_login"
        ):
            raise RuntimeError("S4 test DB identity not authorized")
        cls.owner = {**app.DB_CONFIG, "user": "gb_s4_owner", "password": os.environ["S4_OWNER_PASSWORD"]}
        with psycopg.connect(**app.DB_CONFIG) as conn:
            assert conn.execute("SELECT current_database(),current_user,host(inet_server_addr())").fetchone() == (
                "gb_s4_fresh", "gb_s4_collect_login", os.environ["S4_IP"]
            )

    def setUp(self):
        reject = patch.object(retry.requests, "get", side_effect=AssertionError("Unmocked provider request"))
        reject.start()
        self.addCleanup(reject.stop)

    def query(self, sql):
        with psycopg.connect(**self.owner) as conn:
            return conn.execute(sql).fetchall()

    def freshness(self):
        return self.query("SELECT * FROM ingestion_meta.dataset_freshness ORDER BY 1")

    def outcomes(self):
        return self.query(
            "SELECT task_key,outcome,prerequisite,run_id IS NOT NULL FROM ingestion_meta.task_outcomes "
            "WHERE cycle_id=(SELECT cycle_id FROM ingestion_meta.task_outcomes ORDER BY recorded_at DESC LIMIT 1) "
            "ORDER BY recorded_at,task_key"
        )

    def test_P401_linked_attempts_provider_counts_and_partial(self):
        calls = {"carbon": 0, "generation": 0, "weather": 0}
        def provider(url, **kwargs):
            self.assertFalse(kwargs["allow_redirects"])
            if "/intensity/" in url:
                calls["carbon"] += 1
                if calls["carbon"] == 1:
                    raise requests.Timeout()
                return response(payload=carbon())
            if "/generation/" in url:
                calls["generation"] += 1
                return response(payload=generation(url))
            self.assertTrue(url.startswith("https://api.open-meteo.com/"))
            calls["weather"] += 1
            return response(429, retry_after="0") if calls["weather"] == 1 else response(payload=weather())
        with patch.object(app, "_weather_utc_hour", return_value=H), \
             patch.object(retry.requests, "get", side_effect=provider), patch.object(retry.time, "sleep"), \
             patch.dict(os.environ, {"GENERATION_HISTORY_FROM_UTC": "2020-01-01T00:00:00Z"}):
            app.run_live_pipeline()
        self.assertEqual(calls, {"carbon": 2, "generation": 1, "weather": 4})
        self.assertEqual(self.outcomes(), [("carbon","success",None,True),("generation","partial","carbon",True),
                                         ("weather","success","generation",True)])
        evidence = self.query("""SELECT t.dataset,a.operation,a.attempt,a.provider,a.outcome,a.http_status,a.reason,a.delay_seconds,
               a.finished_at >= a.started_at FROM ingestion_meta.fetch_attempts a JOIN ingestion_meta.task_runs t USING(run_id)
               ORDER BY t.run_id,a.operation,a.attempt""")
        self.assertEqual([e[4] for e in evidence], ["retry","received","received","retry","received","received","received"])
        self.assertEqual([e[3] for e in evidence].count("NESO"), 3)
        self.assertEqual([e[3] for e in evidence].count("Open-Meteo"), 4)
        self.assertTrue(all(e[-1] for e in evidence))
        self.assertEqual(evidence[0][6:8], ("Timeout",1.0))
        self.assertEqual(evidence[3][5:8], (429,"http_status",0.0))
        self.assertEqual(self.query("SELECT count(*),sum(percentage) FROM generation_mix"), [(9, 100)])
        self.assertEqual(self.query("SELECT count(*) FROM ingestion_meta.quarantine"), [(1,)])
        print(f"P401 linked attempt ledger: {evidence}; outcomes={self.outcomes()}")

    def test_P402_failure_skips_and_not_due_allows_weather(self):
        before = self.freshness()
        with patch.object(retry.requests, "get", return_value=response(401)) as http, \
             patch.dict(os.environ, {"GENERATION_HISTORY_FROM_UTC":"2020-01-01T00:00:00Z"}):
            with self.assertRaises(retry.FetchFailure):
                app.run_live_pipeline()
        self.assertEqual(http.call_count, 1)
        failed = self.outcomes()
        self.assertEqual(failed, [("carbon","failed",None,True),("generation","skipped","carbon",False),
                                  ("weather","skipped","generation",False)])
        self.assertEqual(self.freshness(), before)
        with patch.object(app, "_weather_utc_hour", return_value=H), \
             patch.object(retry.requests, "get", side_effect=[response(payload=carbon())]+[response(payload=weather())]*3) as http, \
             patch.dict(os.environ, {"GENERATION_HISTORY_FROM_UTC":"2099-01-01T00:00:00Z"}):
            app.run_live_pipeline()
        self.assertEqual(http.call_count, 4)
        not_due = self.outcomes()
        self.assertEqual(not_due, [("carbon","success",None,True),("generation","not_due","carbon",False),
                                   ("weather","success","generation",True)])
        self.assertEqual(dict(self.freshness())["generation"], dict(before)["generation"])
        print(f"P402 failure outcomes={failed}; NOT_DUE outcomes={not_due}; freshness boundaries verified")

    def test_P403_deferral_validation_and_atomic_rollback_never_refetch(self):
        before = self.query("SELECT * FROM carbon_intensity")
        snapshots = self.query("SELECT * FROM carbon_forecast_snapshots ORDER BY snapshot_id")
        fresh = self.freshness()
        with patch.object(retry.requests,"get",return_value=response(429,retry_after="3600")) as http:
            with self.assertRaisesRegex(retry.FetchFailure,"deferred"):
                app.run_live_carbon_ingestion()
            self.assertEqual(http.call_count,1)
        self.assertEqual(self.query("SELECT outcome,delay_seconds FROM ingestion_meta.fetch_attempts ORDER BY run_id DESC LIMIT 1"), [("deferred",3600)])
        with patch.object(retry.requests,"get",return_value=response(payload=carbon(-1))) as http:
            with self.assertRaises(PayloadValidationError):
                app.run_live_carbon_ingestion()
            self.assertEqual(http.call_count,1)
        self.assertEqual(self.query("SELECT count(*) FROM ingestion_meta.quarantine"), [(2,)])
        write = app._write_carbon_snapshot
        def broken(conn,*args):
            write(conn,*args)
            conn.execute("SELECT 1 / 0")
        with patch.object(retry.requests,"get",return_value=response(payload=carbon(110))) as http, \
             patch.object(app,"_write_carbon_snapshot",side_effect=broken):
            with self.assertRaises(psycopg.errors.DivisionByZero):
                app.run_live_carbon_ingestion()
            self.assertEqual(http.call_count,1)
        self.assertEqual(self.query("SELECT * FROM carbon_intensity"),before)
        self.assertEqual(self.query("SELECT * FROM carbon_forecast_snapshots ORDER BY snapshot_id"),snapshots)
        self.assertEqual(self.freshness(),fresh)
        self.assertEqual(self.query("SELECT status,inserted_rows,updated_rows FROM ingestion_runs ORDER BY run_id DESC LIMIT 1"), [("failed",0,0)])
        print("P403 429 deferred, invalid batch quarantined, forced snapshot failure restored facts and snapshots; one GET each")


if __name__ == "__main__":
    if len(sys.argv) != 2 or sys.argv[1] not in ("offline","db"):
        raise SystemExit("Specify offline or db")
    suite = Offline if sys.argv[1] == "offline" else Database
    result = unittest.TextTestRunner(verbosity=2).run(unittest.defaultTestLoader.loadTestsFromTestCase(suite))
    sys.exit(not result.wasSuccessful())
