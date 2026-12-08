"""Bounded matched-input PostgreSQL 18.7 versus PyArrow Parquet comparison."""

import argparse
import hashlib
import json
import os
import shutil
import signal
import statistics
from datetime import timedelta
from decimal import Decimal
from pathlib import Path
from time import perf_counter_ns

from model import MAX_BYTES, SPECS, START, canonical, columns, digest, load_json, normalize, timestamp
from parquet_store import manifest_matches, read_tables, write_tables
from verify import verified_snapshot

WARMUPS = 2
SAMPLES = 5
TRIALS = 3
SNAPSHOT_SHA256 = "35aea0ff34584cd0a32090023299c462f30578fb91d0f715482d1dbc2312440d"
MANIFEST_SHA256 = "18a40f1645f080bf9f40e35beca8e3a3522af31f5b1fc0ff114a0c89de1640f3"
SNAPSHOT_ROWS = {
    "data_sources": 2, "fuel_types": 9, "locations": 3,
    "carbon_intensity": 106, "generation_mix": 90, "weather_hourly": 159,
}
PG_TYPES = {"i16": "smallint", "i64": "bigint", "s": "text", "t": "timestamptz"}
FK = {"source_id": "data_sources", "fuel_id": "fuel_types", "location_id": "locations"}


def elapsed(start):
    return round((perf_counter_ns() - start) / 1_000_000, 6)


def describe(samples):
    return {"median_ms": statistics.median(samples), "min_ms": min(samples),
            "max_ms": max(samples), "sample_sd_ms": round(statistics.stdev(samples), 6)}


def accepted_snapshot(root):
    manifest_path = root / "manifest.json"
    if manifest_path.stat().st_size != 3257 or hashlib.sha256(manifest_path.read_bytes()).hexdigest() != MANIFEST_SHA256:
        raise ValueError("Artifact is not the accepted snapshot manifest")
    manifest, data = verified_snapshot(root)
    if (manifest["logical_sha256"] != SNAPSHOT_SHA256 or manifest["rows"] != SNAPSHOT_ROWS
            or len(manifest["files"]) != 10 or sum(f["bytes"] for f in manifest["files"]) != 25984):
        raise ValueError("Accepted snapshot logical content or footprint differs")
    return manifest, data


def pg_setup(conn, space):
    # space comes only from the bounded trial loop.
    with conn.transaction():
        conn.execute(f"CREATE SCHEMA {space}")
        for name, (_, key, _) in SPECS.items():
            spec = columns(name)
            primary = spec[0][0]
            definitions = []
            for field, kind in spec:
                base = kind.rstrip("?")
                column_type = ("numeric(" + base[1:].replace(".", ",") + ")"
                               if base.startswith("d") else PG_TYPES[base])
                definition = f"{field} {column_type}"
                if field == primary:
                    definition += " PRIMARY KEY"
                elif field in FK:
                    definition += f" REFERENCES {space}.{FK[field]} ({field})"
                if not kind.endswith("?") and field != primary:
                    definition += " NOT NULL"
                definitions.append(definition)
            if key != primary:
                definitions.append("UNIQUE (" + ", ".join(key.split()) + ")")
            lookup_unique = {"data_sources": "source_name", "locations": "city", "fuel_types": "fuel_code"}
            if name in lookup_unique:
                definitions.append(f"UNIQUE ({lookup_unique[name]})")
            if name in {"carbon_intensity", "generation_mix"}:
                definitions.append("CHECK (period_end > period_start)")
            checks = {
                "locations": "latitude BETWEEN -90 AND 90 AND longitude BETWEEN -180 AND 180",
                "carbon_intensity": "forecast_value >= 0 AND actual_value >= 0",
                "generation_mix": "percentage BETWEEN 0 AND 100",
                "weather_hourly": "wind_speed_80m >= 0 AND wind_speed_180m >= 0 "
                                  "AND wind_direction_80m BETWEEN 0 AND 360 "
                                  "AND wind_direction_180m BETWEEN 0 AND 360 "
                                  "AND sunshine_duration_seconds BETWEEN 0 AND 3600",
            }
            if name in checks:
                definitions.append(f"CHECK ({checks[name]})")
            conn.execute(f"CREATE TABLE {space}.{name} (" + ",".join(definitions) + ")")
        for name, (_, _, time_col) in SPECS.items():
            if time_col:
                conn.execute(f"CREATE INDEX ON {space}.{name} ({time_col})")


def pg_write(conn, space, data):
    with conn.transaction(), conn.cursor() as cursor:
        for name, rows in data.items():
            fields = [col for col, _ in columns(name)]
            with cursor.copy(f"COPY {space}.{name} ({', '.join(fields)}) FROM STDIN") as writer:
                for row in rows:
                    writer.write_row([row[col] for col in fields])


def pg_verify(conn, space, expected):
    tables = ", ".join(
        f"'{name}', (SELECT json_agg(r) FROM (SELECT * FROM {space}.{name}) r)" for name in SPECS
    )
    size = " + ".join(f"pg_table_size('{space}.{name}')" for name in SPECS)
    indexes = " + ".join(f"pg_indexes_size('{space}.{name}')" for name in SPECS)
    raw, table_bytes, index_bytes = conn.execute(
        f"SELECT json_build_object({tables})::text, {size}, {indexes}"
    ).fetchone()
    if digest(normalize(load_json(raw))) != digest(expected):
        raise ValueError("Scratch PostgreSQL values differ from controlled input")
    return {"table_toast_bytes": table_bytes, "index_bytes": index_bytes,
            "total_bytes": table_bytes + index_bytes}


def written_manifest(root, data, files):
    manifest = {"files": files, "logical_sha256": digest(data)}
    body = canonical(manifest) + b"\n"
    if len(body) + sum(file["bytes"] for file in files) > MAX_BYTES:
        raise ValueError("Parquet materialization byte cap exceeded")
    with (root / "manifest.json").open("wb") as stream:
        stream.write(body)
        stream.flush()
        os.fsync(stream.fileno())
    return manifest


def parquet_verify(root, data, manifest):
    manifest_matches(root, manifest)
    if digest(read_tables(root)) != digest(data):
        raise ValueError("Scratch Parquet values differ from controlled input")
    return {"total_bytes": sum(path.stat().st_size for path in root.rglob("*") if path.is_file()),
            "manifest_bytes": (root / "manifest.json").stat().st_size}


def prepare_trials(conn, root, data):
    results = {"postgresql": [], "parquet": []}
    for trial in range(TRIALS):
        space = f"trial_{trial}"
        pg_setup(conn, space)
        stage = root / f".stage-{trial}"
        published = root / f"parquet-{trial}"
        for store in (("postgresql", "parquet") if trial % 2 == 0 else ("parquet", "postgresql")):
            start = perf_counter_ns()
            if store == "postgresql":
                pg_write(conn, space, data)
                materialized = perf_counter_ns()
                size = pg_verify(conn, space, data)
                verified = perf_counter_ns()
            else:
                stage.mkdir()
                files = write_tables(stage, data)
                manifest = written_manifest(stage, data, files)
                materialized = perf_counter_ns()
                size = parquet_verify(stage, data, manifest)
                verified = perf_counter_ns()
                stage.rename(published)
            results[store].append({
                "materialize_ms": round((materialized - start) / 1_000_000, 6),
                "verify_ms": round((verified - materialized) / 1_000_000, 6),
                "verified_ready_ms": elapsed(start), **size,
            })
    return results


def workload_results(conn, root, data):
    import pyarrow.dataset as ds

    day = timestamp(START)
    city = next(row["location_id"] for row in data["locations"] if row["city"] == "Manchester")
    cases = (
        ("weather_city_hour_slice", "weather_hourly",
         ("valid_at", "source_id", "location_id", "wind_speed_80m", "wind_speed_180m",
          "sunshine_duration_seconds"), "valid_at", day + timedelta(hours=8),
         day + timedelta(hours=14), city),
        ("generation_full_day", "generation_mix",
         ("period_start", "source_id", "fuel_id", "period_end", "percentage"),
         "period_start", day, day + timedelta(days=1), None),
    )
    output = {}
    for label, name, fields, time_col, lower, upper, city_id in cases:
        expected = sorted(tuple(row[f] for f in fields) for row in data[name]
                          if lower <= row[time_col] < upper and
                          (city_id is None or row["location_id"] == city_id))
        if not expected:
            raise ValueError("Benchmark workload has no eligible data")
        # All selected declared key prefixes are unique, so nullable metric columns never
        # participate in sorting. Filter and ordering cover the same keys in both stores.
        order = fields[:3] if city_id else fields[:4]
        condition = f"{time_col} >= %s AND {time_col} < %s"
        params = (lower, upper)
        predicate = (ds.field(time_col) >= lower) & (ds.field(time_col) < upper)
        if city_id:
            condition += " AND location_id = %s"
            params += (city_id,)
            predicate &= ds.field("location_id") == city_id
        file = root / "parquet-2" / f"dataset={name}" / f"utc_date={day.date()}" / "part-000.parquet"
        runs = {"postgresql": [], "parquet": []}
        for attempt in range(WARMUPS + SAMPLES):
            order_stores = ("postgresql", "parquet") if attempt % 2 == 0 else ("parquet", "postgresql")
            for store in order_stores:
                start = perf_counter_ns()
                if store == "postgresql":
                    rows = conn.execute(f"SELECT {', '.join(fields)} FROM trial_2.{name} "
                                        f"WHERE {condition} ORDER BY {', '.join(order)}", params).fetchall()
                else:
                    rows = ds.dataset([str(file)], format="parquet").to_table(
                        columns=list(fields), filter=predicate, use_threads=False
                    ).sort_by([(field, "ascending") for field in order]).to_pylist()
                    rows = [tuple(row[f] for f in fields) for row in rows]
                ms = elapsed(start)
                if rows != expected:
                    raise ValueError(f"{label}: {store} result differs from independent expected rows")
                runs[store].append(ms)
        output[label] = {"rows": len(expected), "ordered_output_sha256": digest(expected)}
        for store, ms in runs.items():
            output[label][store] = {"warmups_ms": ms[:WARMUPS], "measured_ms": ms[WARMUPS:],
                                    **describe(ms[WARMUPS:])}
    return output


def correction(conn, root, data):
    # Trial 2 is disposable. Copy only the Parquet tree before starting either timer.
    revised = {name: [dict(row) for row in rows] for name, rows in data.items()}
    weather = revised["weather_hourly"][0]
    old = weather["sunshine_duration_seconds"]
    value = Decimal("0.00") if old != 0 else Decimal("1.00")
    weather["sunshine_duration_seconds"] = value
    parcel = root / "parquet-correction"
    shutil.copytree(root / "parquet-2", parcel)
    stage = root / ".correction"
    old_manifest = json.loads((parcel / "manifest.json").read_text())
    day = weather["valid_at"].date()

    start = perf_counter_ns()
    with conn.transaction():
        changed = conn.execute("UPDATE trial_2.weather_hourly SET sunshine_duration_seconds=%s "
                               "WHERE weather_id=%s", (value, weather["weather_id"])).rowcount
        if changed != 1:
            raise ValueError("Expected exactly one scratch correction")
    pg_time = elapsed(start)
    mark = perf_counter_ns()
    pg_size = pg_verify(conn, "trial_2", revised)
    pg_check, pg_total = elapsed(mark), elapsed(start)
    start = perf_counter_ns()
    stage.mkdir()
    newest = write_tables(stage, {"weather_hourly":
        [row for row in revised["weather_hourly"] if row["valid_at"].date() == day]})[0]
    # Rename on the same volume. This copy is owned solely by the benchmark runner.
    (stage / newest["path"]).replace(parcel / newest["path"])
    inventory = [newest if f["path"] == newest["path"] else f for f in old_manifest["files"]]
    manifest = written_manifest(parcel, revised, inventory)
    ar_time = elapsed(start)
    mark = perf_counter_ns()
    ar_size = parquet_verify(parcel, revised, manifest)
    return {"day_utc": day.isoformat(), "corrected_rows": 1,
            "postgresql": {"materialize_ms": pg_time, "verify_ms": pg_check,
                           "verified_ready_ms": pg_total, **pg_size},
            "parquet": {"materialize_ms": ar_time, "verify_ms": elapsed(mark),
                        "verified_ready_ms": elapsed(start), "partition_rewritten_bytes": newest["bytes"], **ar_size}}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--snapshot", type=Path, required=True)
    parser.add_argument("--work", type=Path, required=True)
    args = parser.parse_args()
    signal.alarm(180)
    import psycopg
    import pyarrow
    manifest, data = accepted_snapshot(args.snapshot)
    if pyarrow.__version__ != "22.0.0" or psycopg.__version__ != "3.3.9":
        raise ValueError("Pinned comparator libraries differ")
    args.work.mkdir(exist_ok=False)
    password = Path("/run/secrets/scratch_password").read_text().strip()
    with psycopg.connect(host="academic-db", dbname="academic_scratch", user="academic_bench",
                         password=password, connect_timeout=5, autocommit=True, prepare_threshold=None,
                         options="-c statement_timeout=5000 -c lock_timeout=2000 -c timezone=UTC") as conn:
        identity = conn.execute(
            "SELECT current_database(), current_user, current_setting('server_version_num'), "
            "current_setting('fsync'), current_setting('synchronous_commit'), "
            "current_setting('full_page_writes')"
        ).fetchone()
        if identity != ("academic_scratch", "academic_bench", "180007", "on", "on", "on"):
            raise ValueError("Scratch identity or durability guard differs")
        materializations = prepare_trials(conn, args.work, data)
        report = {
            "logical_sha256": manifest["logical_sha256"], "input_manifest_sha256": MANIFEST_SHA256,
            "rows": manifest["rows"],
            "runtime": {"postgresql": "18.7", "pyarrow_parquet": pyarrow.__version__,
                        "psycopg": psycopg.__version__, "scratch_durability": identity[3:],
                        "cpu_count": os.cpu_count()},
            "cache_scope": "Warmed single client; cache not reset; stores alternated",
            "codec": "zstd/3, no dictionary, one file per dataset/UTC date",
            "materializations": materializations,
            "materialization_statistics": {
                store: {phase: describe([trial[phase] for trial in trials])
                        for phase in ("materialize_ms", "verify_ms", "verified_ready_ms")}
                for store, trials in materializations.items()
            },
            "reads": workload_results(conn, args.work, data),
            "correction": correction(conn, args.work, data),
            "accounting": {"scratch_identity_selects": 1, "timed_reads_per_store": 14,
                           "materializations_per_store": 3, "corrections_per_store": 1,
                           "scratch_parity_size_selects": 4, "scratch_setup_ddl": 30,
                           "scratch_copy_commands": 18, "central_selects": 0},
        }
    body = canonical(report) + b"\n"
    with (args.work / "results.json").open("xb") as out:
        out.write(body)
    print(body.decode(), end="")


if __name__ == "__main__":
    try:
        main()
    except Exception as err:
        raise SystemExit(f"Comparison stopped: {err if type(err) is ValueError else type(err).__name__}")
