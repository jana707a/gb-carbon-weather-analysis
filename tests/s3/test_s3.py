"""Targeted S3 synthetic verification. Run only on the provisioned S3 network."""

from datetime import datetime, timedelta, timezone
from decimal import Decimal
import json
import os
import sys
import unittest
from unittest.mock import Mock, patch

import psycopg

import fetch_retry as retry
import ingest_data as app
from ingestion_metadata import QuarantineUnavailable, TaskRun
from validation_schemas import PayloadValidationError


H = datetime(2026, 11, 28, 10, tzinfo=timezone.utc)
HALF = timedelta(minutes=30)


def carbon(start=H, forecast=30, actual=None):
    return {"from": start.isoformat(), "to": (start + HALF).isoformat(),
            "intensity": {"forecast": forecast, "actual": actual, "index": "low"}}


def weather():
    n = 48
    return {
        "latitude": 52.0, "longitude": -0.1, "model": "synthetic_model",
        "utc_offset_seconds": 0,
        "hourly_units": {
            "wind_speed_80m": "km/h", "wind_direction_80m": "°",
            "wind_speed_180m": "km/h", "wind_direction_180m": "°",
            "sunshine_duration": "s",
        },
        "hourly": {"time": [(H + timedelta(hours=i)).strftime("%Y-%m-%dT%H:%M") for i in range(n)],
                   "wind_speed_80m": [6] * n, "wind_direction_80m": [None] * n,
                   "wind_speed_180m": [8] * n, "wind_direction_180m": [20] * n,
                   "sunshine_duration": [0] + [1200] * (n - 1)},
    }


def response(payload):
    return Mock(status_code=200, json=Mock(return_value=payload))


def generation_response(url, **_):
    start = datetime.fromisoformat(url.split("/")[-2])
    rows = [{"fuel": fuel, "perc": Decimal("11.25")} for fuel in sorted(app.GENERATION_FUELS)]
    return response({"data": [
        {"from": start.isoformat(), "to": (start + HALF).isoformat(), "generationmix": rows},
        {"from": (start + HALF).isoformat(), "to": (start + 2 * HALF).isoformat(),
         "generationmix": rows[:-1]},
    ]})


class Synthetic(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        if os.environ.get("S3_TEST_ONLY") != "gb-carbon-s3-20261128-r1" or app.DB_CONFIG["host"] != "db-fresh":
            raise RuntimeError("Expected isolated S3 fresh database")
        if app.DB_CONFIG["dbname"] != "gb_s3_fresh" or app.DB_CONFIG["user"] != "gb_s3_collect_login":
            raise RuntimeError("Dedicated test role or database mismatch")
        with psycopg.connect(**app.DB_CONFIG) as conn:
            database, user, ip = conn.execute(
                "SELECT current_database(), current_user, host(inet_server_addr())"
            ).fetchone()
            assert (database, user, ip) == ("gb_s3_fresh", "gb_s3_collect_login", os.environ["S3_DATABASE_IP"])
        cls.owner = {**app.DB_CONFIG, "user": "gb_s3_owner", "password": os.environ["S3_OWNER_PASSWORD"]}
        cls.reader = {**app.DB_CONFIG, "user": "gb_s3_read_login", "password": os.environ["S3_READER_PASSWORD"]}

    def setUp(self):
        r = patch.object(retry.requests, "get", side_effect=AssertionError("External network request forbidden"))
        r.start()
        self.addCleanup(r.stop)

    def query(self, query, params=None, config=None):
        with psycopg.connect(**(self.owner if config is None else config)) as conn:
            result = conn.execute(query, params)
            return result.fetchall() if result.description else None

    def facts(self, dataset):
        table = {"carbon": "carbon_intensity", "weather": "weather_hourly", "generation": "generation_mix"}[dataset]
        return self.query(f"SELECT * FROM public.{table} ORDER BY 1")

    def freshness(self, dataset):
        return self.query("SELECT last_successful_observation FROM ingestion_meta.dataset_freshness WHERE dataset=%s",
                          (dataset,))

    def counts(self, dataset):
        return self.query("SELECT status,accepted_count,inserted_rows,updated_rows,unchanged_rows,rejection_entries,quarantine_failed "
                          "FROM ingestion_meta.run_lineage WHERE dataset=%s ORDER BY run_id DESC LIMIT 1", (dataset,))[0]

    def test_S301_carbon_rejected_payload_is_retrievable_and_bounded(self):
        before = self.facts("carbon")
        freshness = self.freshness("carbon")
        row = carbon(forecast=-9)
        row["private"] = "synthetic-private-input"
        with self.assertRaises(PayloadValidationError):
            app.run_live_carbon_ingestion(lambda: ([row], H))
        self.assertEqual(self.facts("carbon"), before)
        self.assertEqual(self.freshness("carbon"), freshness)
        records = self.query(
            """SELECT q.scope, q.reason, q.payload, q.truncated, t.dataset, r.status
               FROM ingestion_meta.quarantine q JOIN ingestion_meta.task_runs t USING (run_id)
               JOIN ingestion_runs r USING (run_id) ORDER BY q.rejection_id DESC LIMIT 1"""
        )
        scope, reason, payload, truncated, dataset, status = records[0]
        self.assertEqual((scope, dataset, status), ("batch", "carbon", "failed"))
        self.assertEqual(payload["excerpt"][0]["intensity"]["forecast"], -9)
        self.assertNotIn("synthetic-private-input", json.dumps(payload))
        self.assertTrue(truncated)
        self.assertIn("invalid typed batch", reason)
        from ingestion_metadata import bounded_payload
        excerpt, clipped = bounded_payload([row] * 1000)
        self.assertTrue(clipped)
        self.assertLess(len(json.dumps(excerpt).encode()), 8192)
        self.assertEqual(self.counts("carbon"), ("failed", None, 0, 0, None, 1, False))
        print("S301 retrievable Carbon rejection with negative field; private field excluded; large payload bounded")

    def test_S302_quarantine_survives_forced_fact_rollback(self):
        original = self.facts("generation")
        freshness = self.freshness("generation")

        def fail(run, conn, accepted, inserted, updated):
            self.assertEqual((accepted, inserted, updated), (9, 9, 0))
            self.assertEqual(conn.execute("SELECT count(*) FROM generation_mix").fetchone()[0], 9)
            conn.execute("SELECT 1 / 0")

        with patch.object(retry.requests, "get", side_effect=generation_response), patch.object(TaskRun, "success", fail):
            with self.assertRaises(psycopg.errors.DivisionByZero):
                app.run_live_generation_ingestion("2020-01-01T00:00:00Z")
        self.assertEqual(self.facts("generation"), original)
        self.assertEqual(self.freshness("generation"), freshness)
        self.assertEqual(self.counts("generation"), ("failed", 9, 0, 0, None, 1, False))
        print("S302 before/after zero Generation facts; nine provisional inserts rolled back; one rejection committed")

    def test_S303_durable_sink_failure_prevents_writes(self):
        before = self.facts("generation")
        self.query("REVOKE INSERT ON ingestion_meta.quarantine FROM gb_collector")
        try:
            with patch.object(retry.requests, "get", side_effect=generation_response):
                with self.assertRaises(QuarantineUnavailable):
                    app.run_live_generation_ingestion("2020-01-01T00:00:00Z")
            self.assertEqual(self.facts("generation"), before)
            self.assertEqual(self.counts("generation"), ("failed", None, 0, 0, None, 0, True))
        finally:
            self.query("GRANT INSERT ON ingestion_meta.quarantine TO gb_collector")
        print("S303 actual INSERT denial at quarantine; failed status and zero committed fact rows")

    def test_S304_through_S308_linked_cycle_and_metadata(self):
        def fetch(url, **kwargs):
            if "/intensity/" in url:
                return response({"data": [carbon(), carbon(H + HALF, 50, 10)]})
            if "/generation/" in url:
                return generation_response(url, **kwargs)
            if url.startswith("https://api.open-meteo.com/"):
                return response(weather())
            raise AssertionError("Unexpected fixture endpoint")

        with patch.object(app, "_weather_utc_hour", return_value=H), patch.object(retry.requests, "get", side_effect=fetch), patch.dict(os.environ, {
            "GENERATION_HISTORY_FROM_UTC": "2020-01-01T00:00:00Z"
        }):
            app.run_live_pipeline()

        self.assertEqual(self.counts("generation"), ("success", 9, 9, 0, 0, 1, False))
        self.assertEqual(self.query("SELECT count(*), sum(percentage) FROM generation_mix"), [(9, Decimal("101.25"))])
        slots = self.query(
            """SELECT q.scope, q.payload->'excerpt'->>'from'
               FROM ingestion_meta.quarantine q JOIN ingestion_meta.run_lineage r USING (run_id)
               WHERE r.status='success' AND r.dataset='generation'"""
        )
        self.assertEqual(len(slots), 1)
        self.assertEqual(slots[0][0], "slot")
        self.assertTrue(slots[0][1])
        self.assertEqual(self.query("SELECT forecast_value,actual_value FROM carbon_intensity ORDER BY period_start"),
                         [(Decimal(30), None), (Decimal(50), Decimal(10))])
        self.assertEqual(self.query("SELECT count(*) FROM weather_hourly WHERE wind_direction_80m IS NULL "
                                    "AND sunshine_duration_seconds=0"), [(3,)])
        links = self.query(
            """SELECT r.cycle_id, r.job_key, r.task_key, r.dataset, r.source_name, r.endpoint,
                      r.mapping_version, r.validation_version, r.requested_start, r.requested_end,
                      r.observed_at, r.duration IS NOT NULL, r.returned_coverage, m.fields
               FROM ingestion_meta.run_lineage r JOIN ingestion_meta.mapping_versions m
                 ON (m.dataset,m.version)=(r.dataset,r.mapping_version)
               WHERE r.status='success' ORDER BY r.run_id"""
        )
        self.assertEqual([r[3] for r in links], ["carbon", "generation", "weather"])
        self.assertEqual(len({r[0] for r in links}), 1)
        self.assertTrue(all(r[1]=="hourly_ingestion" and r[2]==r[3] for r in links))
        self.assertEqual([r[4] for r in links], ["carbon_intensity", "carbon_intensity", "open_meteo"])
        self.assertTrue(all(r[5].startswith("https://") and r[6:8] == ("s3-v1", "weather-pandera-v2" if r[3] == "weather" else "s2-pandera-v1")
                            and r[10] and r[11] and r[12] and r[13] for r in links))
        self.assertTrue(all(r[8] < r[9] for r in links[:2]))
        self.assertEqual(links[2][8:10], (None, None))
        self.assertEqual(links[0][13]["data[].intensity.actual"]["target"], "carbon_intensity.actual_value")
        sites = self.query("SELECT provenance FROM ingestion_meta.run_lineage WHERE dataset='weather'")[0][0]
        self.assertEqual(len(sites), 3)
        self.assertEqual(sites[0]["requested"], {"latitude": 51.51147, "longitude": -0.13078})
        self.assertEqual(sites[0]["returned_grid"], {"latitude": 52, "longitude": -0.1})
        self.assertEqual(sites[0]["provider_model"], "synthetic_model")
        self.assertEqual(sites[0]["returned_first_valid_at"], H.isoformat())
        print("S304 partial Generation kept nine fuel shares and rejected one slot")
        print("S305 Carbon actual NULL and Weather direction NULL with sunshine zero persisted")
        print("S306 3 distinct tasks/datasets, 1 shared cycle, 2 providers; dates and outcomes linked")
        print("S307 executed tasks linked to seeded S3 column mapping and dataset validation versions")
        print("S308 requested London point and returned grid distinct; model and forecast timestamps retained")

    def test_S309_S310_freshness_replay_and_non_success(self):
        before = self.facts("weather")
        observed = self.freshness("weather")[0][0]
        generation_seen = self.freshness("generation")
        with patch.object(app, "_weather_utc_hour", return_value=H), \
             patch.object(retry.requests, "get", return_value=response(weather())):
            app.run_live_weather_ingestion()
        after = self.freshness("weather")[0][0]
        self.assertGreater(after, observed)
        self.assertEqual(self.facts("weather"), before)
        self.assertEqual(self.counts("weather"), ("success", 144, 0, 0, 144, 0, False))
        with patch.object(retry.requests, "get", return_value=response({"utc_offset_seconds": 5})):
            with self.assertRaises(PayloadValidationError):
                app.run_live_weather_ingestion()
        app.run_live_generation_ingestion("2099-01-01T00:00:00Z")
        self.assertEqual(self.freshness("weather"), [(after,)])
        self.assertEqual(self.freshness("generation"), generation_seen)
        print(f"S309 Weather successful observation advanced {observed.isoformat()} -> {after.isoformat()}; 144 unchanged, 0 inserts and updates")
        print("S310 failed Weather and NOT_DUE Generation did not advance freshness")

    def test_S313_actual_reader_and_collector_privileges(self):
        self.assertEqual(self.query("SELECT current_user", config=self.reader), [("gb_s3_read_login",)])
        self.assertEqual(self.query("SELECT count(*) FROM carbon_intensity", config=self.reader), [(2,)])
        self.assertEqual(self.query("SELECT count(*) FROM ingestion_meta.dataset_freshness", config=self.reader), [(3,)])
        for statement in (
            "INSERT INTO carbon_intensity (intensity_id) VALUES (400)",
            "UPDATE carbon_intensity SET actual_value=1",
            "DELETE FROM carbon_intensity",
            "CREATE TABLE public.forbidden_reader(id int)",
            "CREATE TEMP TABLE forbidden_reader(id int)",
            "SELECT payload FROM ingestion_meta.quarantine",
            "SELECT * FROM ingestion_meta.run_lineage",
        ):
            with self.subTest(statement=statement), self.assertRaises(psycopg.errors.InsufficientPrivilege):
                self.query(statement, config=self.reader)
        self.assertEqual(self.query("SELECT pg_has_role(current_user,'gb_collector','MEMBER'), "
                                    "has_table_privilege(current_user,'ingestion_meta.quarantine','SELECT')",
                                    config=self.reader), [(False, False)])
        for statement in ("CREATE TABLE public.forbidden_collector(id int)", "SELECT payload FROM ingestion_meta.quarantine",
                          "DELETE FROM weather_hourly"):
            with self.subTest(statement=statement), self.assertRaises(psycopg.errors.InsufficientPrivilege):
                self.query(statement, config=app.DB_CONFIG)
        self.assertEqual(self.query("SELECT rolsuper,rolcreaterole,rolcreatedb FROM pg_roles WHERE rolname=current_user",
                                    config=app.DB_CONFIG), [(False, False, False)])
        print("S313 actual dedicated reader: allowed SELECT and 7 denied operations; collector: valid ingestion, 3 denied operations, no administrative role flags")

    def test_S314_carbon_atomicity_and_temporal_invariants(self):
        prior = self.facts("carbon")
        snapshots = self.query("SELECT * FROM carbon_forecast_snapshots ORDER BY snapshot_id")
        freshness = self.freshness("carbon")
        persist = app._write_carbon_snapshot
        written = []

        def fail(conn, *args):
            persist(conn, *args)
            written.append(args[0])
            conn.execute("SELECT 1 / 0")

        with patch.object(app, "_write_carbon_snapshot", side_effect=fail):
            with self.assertRaises(psycopg.errors.DivisionByZero):
                app.run_live_carbon_ingestion(lambda: ([carbon(forecast=90)], H + HALF))
        self.assertEqual(len(written), 1)
        self.assertEqual(self.facts("carbon"), prior)
        self.assertEqual(self.query("SELECT * FROM carbon_forecast_snapshots ORDER BY snapshot_id"), snapshots)
        self.assertEqual(self.freshness("carbon"), freshness)
        self.assertEqual(self.counts("carbon"), ("failed", 1, 0, 0, None, 0, False))
        self.assertEqual(self.query(
            "SELECT avg(forecast_value), CASE WHEN count(actual_value)=2 THEN avg(actual_value) END "
            "FROM carbon_intensity WHERE period_start >= %s AND period_end <= %s",
            (H, H + 2 * HALF)), [(Decimal(40), None)])
        self.assertEqual(self.query(
            "SELECT count(*) FROM weather_hourly a JOIN weather_hourly b "
            "ON a.location_id=b.location_id AND a.source_id=b.source_id AND b.valid_at=a.valid_at+interval '1 hour' "
            "WHERE a.valid_at=%s AND a.wind_speed_80m=6 AND b.sunshine_duration_seconds=1200", (H,)), [(3,)])
        self.assertEqual(self.query("SELECT count(DISTINCT period_start) FROM generation_mix"), [(1,)])
        print("S314 Carbon atomic rollback retained rows/snapshots/freshness; fixture semantics H/H+1, missing actual, no complete Generation hour")


if __name__ == "__main__":
    outcome = unittest.TextTestRunner(verbosity=2).run(unittest.defaultTestLoader.loadTestsFromTestCase(Synthetic))
    sys.exit(not outcome.wasSuccessful())
