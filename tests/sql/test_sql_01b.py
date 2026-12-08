"""Deterministic targeted SQL-01B acceptance on a dedicated synthetic PostgreSQL database."""

from datetime import datetime, timedelta, timezone
from decimal import Decimal
import os
from pathlib import Path
import unittest

import psycopg


ROOT = Path(__file__).resolve().parents[2]
H = datetime(2030, 1, 2, 22, tzinfo=timezone.utc)
HOUR = timedelta(hours=1)
HALF = timedelta(minutes=30)


def sql_section(path, first, following):
    text = (ROOT / path).read_text(encoding="utf8")
    return text.split(first, 1)[1].split(following, 1)[0]


class SyntheticPostgreSQL(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        namespace = os.environ["SQL01B_TEST_NAMESPACE"]
        if not namespace.startswith("gb-sql01b-") or os.environ["PGHOST"] != f"{namespace}-db":
            raise RuntimeError("SQL-01B requires the dedicated synthetic database host")
        cls.config = {"host": os.environ["PGHOST"], "dbname": "gb_sql01b_synthetic"}
        secrets = Path("/run/sql01b-secrets")
        cls.reader = {
            **cls.config, "user": "gb_sql01b_reader",
            "password": (secrets / "reader").read_text(encoding="ascii"),
        }
        fixture_owner = {
            **cls.config, "user": "gb_sql01b_operator",
            "password": (secrets / "operator").read_text(encoding="ascii"),
        }
        cls.assert_database_identity(cls.reader)
        cls.assert_database_identity(fixture_owner)
        with psycopg.connect(**fixture_owner) as conn:
            if conn.execute("SELECT count(*) FROM carbon_intensity").fetchone() != (0,):
                raise RuntimeError("Expected empty synthetic fact table")
            cls.seed(conn)

        cls.query = (ROOT / "sql/sql-01b-carbon-actual-moving-average.sql").read_text(encoding="utf8")
        cls.t2 = "WITH raw_window_settings AS (" + sql_section(
            "sql/t2/alignment-check.sql", "-- SECTION 4:", "-- SECTION 5:"
        ).split("WITH raw_window_settings AS (", 1)[1]
        cls.validation = "SELECT\n" + sql_section(
            "validation_queries.sql", "-- Test 02:", "-- Test 03:"
        ).split("SELECT\n", 1)[1]

    @classmethod
    def assert_database_identity(cls, config):
        with psycopg.connect(**config) as conn:
            identity = conn.execute(
                "SELECT current_database(),current_user,host(inet_server_addr())"
            ).fetchone()
        if identity != (cls.config["dbname"], config["user"], os.environ["SQL01B_TEST_DB_IP"]):
            raise RuntimeError("Authenticated SQL-01B database identity mismatch")

    @staticmethod
    def seed(conn):
        source = conn.execute(
            "SELECT source_id FROM data_sources WHERE source_name='carbon_intensity'"
        ).fetchone()[0]
        other = conn.execute(
            "INSERT INTO data_sources(source_name, api_url) VALUES ('fixture_other','fixture') RETURNING source_id"
        ).fetchone()[0]
        pairs = {
            0: (80, 120), 1: (110, 130), 2: (120, 160),
            4: (0, 0), 5: (50, None), 6: (250, 350), 7: (590, 610),
            8: (10, 30), 9: (30, 50), 10: (50, 70), 11: (3000, 3000),
        }
        rows = []
        for offset, actuals in pairs.items():
            for index, actual in enumerate(actuals):
                start = H + offset * HOUR + index * HALF
                forecast = None if (offset, index) == (6, 0) else 200 + 2 * offset + 2 * index
                rows.append((source, start, start + HALF, forecast, actual))
        # The national hour 7 has two exact bins and an extra intersecting row.
        start = H + 7 * HOUR + timedelta(minutes=5)
        rows.append((source, start, start + timedelta(minutes=5), 900, 900))
        # The other source is complete in the missing national hour and must be ignored.
        start = H + 3 * HOUR
        rows.extend((other, start + i * HALF, start + (i + 1) * HALF, 900, 900) for i in range(2))
        with conn.cursor() as cur:
            cur.executemany(
                """INSERT INTO carbon_intensity
                   (source_id,period_start,period_end,forecast_value,actual_value)
                   VALUES (%s,%s,%s,%s,%s)""",
                rows,
            )

    def bounds(self, conn, prefix, start, end, approved="true"):
        for key, value in (("execution_approved", approved), ("window_start", start), ("window_end", end)):
            conn.execute("SELECT set_config(%s,%s,true)", (f"app.{prefix}_{key}", value))

    def select(self, conn, start, end, approved="true"):
        self.bounds(conn, "sql01b", start, end, approved)
        return conn.execute(self.query).fetchall()

    @staticmethod
    def hour(offset):
        return (H + offset * HOUR).replace(tzinfo=None)

    @staticmethod
    def bound(offset):
        return (H + offset * HOUR).strftime("%Y-%m-%dT%H:00Z")

    def test_W01_W08_values_completeness_grain_boundaries_and_future(self):
        with psycopg.connect(**self.reader) as conn:
            conn.execute("SET TRANSACTION READ ONLY")
            conn.execute("SET LOCAL TIME ZONE 'America/New_York'")
            wider = self.select(conn, self.bound(0), self.bound(11))
            values = [
                (100, 1, None), (120, 2, None), (140, 3, 120),
                (None, 2, None), (0, 2, None), (None, 1, None),
                (300, 2, None), (None, 1, None), (20, 2, None),
                (40, 2, None), (60, 3, 40),
            ]
            expected = [(self.hour(i), *value) for i, value in enumerate(values)]
            self.assertEqual(wider, expected)
            self.assertEqual(len({r[0] for r in wider}), 11)
            self.assertEqual(self.select(conn, self.bound(2), self.bound(3)), [expected[2]])
            self.assertEqual(self.select(conn, self.bound(10), self.bound(11)), [expected[10]])
            with_future = self.select(conn, self.bound(10), self.bound(12))
            self.assertEqual(with_future[0], expected[10])
            self.assertEqual(with_future[1][:3], (self.hour(11), Decimal(3000), 3))
            self.assertEqual(self.select(conn, self.bound(0), self.bound(11), "false"), [])
            self.assertEqual(self.select(conn, "2030-01-02T22:15Z", self.bound(11)), [])
            self.assertEqual(self.select(conn, "2030-02-30T00:00Z", self.bound(11)), [])
            self.assertEqual(self.select(conn, self.bound(11), self.bound(11)), [])
        print("SQL-01B values: 100,120,140 -> 120; 20,40,60 -> 40; 11 unique UTC hours; zero preserved")
        print("Missing, NULL-half and extra-intersection hours suppressed; restricted slices and future row verified")

    def test_W09_W10_accepted_analysis_and_deterministic_replay(self):
        with psycopg.connect(**self.reader) as conn:
            conn.execute("SET TRANSACTION READ ONLY")
            conn.execute("SET LOCAL TIME ZONE 'UTC'")
            start, end = self.bound(0), self.bound(11)
            self.bounds(conn, "t2", start, end)
            t2_cursor = conn.execute(self.t2)
            t2_before = t2_cursor.fetchall()
            columns = {d.name: i for i, d in enumerate(t2_cursor.description)}
            validation_before = conn.execute(self.validation).fetchone()
            expected_validation = (25, 1, 1, 0, 0)
            self.assertEqual(validation_before, expected_validation)
            first = self.select(conn, start, end)
            self.assertEqual(first, self.select(conn, start, end))
            self.assertEqual(conn.execute(self.t2).fetchall(), t2_before)
            self.assertEqual(conn.execute(self.validation).fetchone(), expected_validation)

        forecast = columns["hourly_forecast"]
        actual = columns["hourly_actual"]
        self.assertEqual([(r[0], r[actual]) for r in t2_before], [(r[0], r[1]) for r in first])
        self.assertEqual((t2_before[5][forecast], t2_before[5][actual]), (211, None))
        self.assertEqual((t2_before[6][forecast], t2_before[6][actual]), (None, 300))
        print("T2 section 4 hourly Actual parity and independent Forecast/Actual NULL behavior verified")
        print("Validation test 02 before and after: (25 facts, 1 forecast NULL, 1 actual NULL, 0 invalid, 0 negative)")
        print("Repeated read-only execution produced identical ordered rows")


if __name__ == "__main__":
    unittest.main(verbosity=2)
