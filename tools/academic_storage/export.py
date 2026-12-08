"""Run two bounded central data SELECTs in one protected PostgreSQL snapshot."""

import argparse
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from decimal import Decimal
from pathlib import Path
from time import monotonic

from model import END, MAX_BYTES, MAX_ROWS, MAX_SECONDS, SPECS, START
from model import canonical, columns, digest, independent_rows, normalize
from parquet_store import manifest_matches, read_tables, write_tables

CONTAINER = "gbcw-day5-i02-db-1"
IMAGE = "postgres:18.7@sha256:eb63372c1e05c755f55fa30cbd07aecc443676fc6c0fa90b9002d01537841e1a"
PROJECT = "gbcw_day5_project"
READER = "gbcw_day5_bi"


def export_select():
    subqueries = []
    for name, (_, _, time_col) in SPECS.items():
        projection = ", ".join(col for col, _ in columns(name))
        where = (f"WHERE {time_col} >= TIMESTAMPTZ '{START}' "
                 f"AND {time_col} < TIMESTAMPTZ '{END}'") if time_col else ""
        subqueries.append(
            f"'{name}',(SELECT COALESCE(json_agg(r),'[]'::json) "
            f"FROM (SELECT {projection} FROM public.{name} {where} LIMIT {MAX_ROWS + 1}) r)"
        )
    return "SELECT json_build_object(" + ",".join(subqueries) + ");"


# Deliberately separate projection and UTC-date predicate. Rows are compared as typed values,
# not merely counts or query-generated copies of the export's hashes.
def verification_select():
    return """
SELECT json_build_object(
 'data_sources',(SELECT coalesce(json_agg(r),'[]') FROM (
   SELECT json_build_array(source_id,source_name) r FROM public.data_sources LIMIT 1201) a),
 'fuel_types',(SELECT coalesce(json_agg(r),'[]') FROM (
   SELECT json_build_array(fuel_id,fuel_code) r FROM public.fuel_types LIMIT 1201) a),
 'locations',(SELECT coalesce(json_agg(r),'[]') FROM (
   SELECT json_build_array(location_id,city,latitude,longitude) r FROM public.locations LIMIT 1201) a),
 'carbon_intensity',(SELECT coalesce(json_agg(r),'[]') FROM (
   SELECT json_build_array(intensity_id,source_id,period_start,period_end,
      forecast_value,actual_value,intensity_index,last_collected_at) r
   FROM public.carbon_intensity
   WHERE (period_start AT TIME ZONE 'UTC')::date BETWEEN DATE '2026-12-03' AND DATE '2026-12-05'
   LIMIT 1201) a),
 'generation_mix',(SELECT coalesce(json_agg(r),'[]') FROM (
   SELECT json_build_array(generation_id,source_id,fuel_id,period_start,period_end,
      percentage,last_collected_at) r
   FROM public.generation_mix
   WHERE (period_start AT TIME ZONE 'UTC')::date BETWEEN DATE '2026-12-03' AND DATE '2026-12-05'
   LIMIT 1201) a),
 'weather_hourly',(SELECT coalesce(json_agg(r),'[]') FROM (
   SELECT json_build_array(weather_id,source_id,location_id,valid_at,
      wind_speed_80m,wind_direction_80m,wind_speed_180m,wind_direction_180m,
      sunshine_duration_seconds,last_collected_at) r
   FROM public.weather_hourly
   WHERE (valid_at AT TIME ZONE 'UTC')::date BETWEEN DATE '2026-12-03' AND DATE '2026-12-05'
   LIMIT 1201) a));
"""


def decode_capture_results(stdout):
    """Read two successive PostgreSQL JSON objects without relying on line breaks."""
    whitespace = " \t\r\n"
    try:
        remaining = stdout.decode("utf-8").lstrip(whitespace)
    except UnicodeDecodeError:
        raise ValueError("Central output is not valid UTF-8") from None
    if remaining.rstrip(whitespace) == "IDENTITY_GUARD_FAILED":
        raise ValueError("Database/reader/UTC/snapshot identity guard failed; zero data SELECTs")

    def reject_constant(_value):
        raise ValueError("Non-JSON number")

    decoder = json.JSONDecoder(parse_float=Decimal, parse_constant=reject_constant)
    results = []
    for number in (1, 2):
        if not remaining:
            raise ValueError(f"Missing central JSON result {number}")
        try:
            result, end = decoder.raw_decode(remaining)
        except json.JSONDecodeError as err:
            raise ValueError(f"Malformed or truncated central JSON result {number} at character {err.pos}") from None
        except (ValueError, RecursionError):
            raise ValueError(f"Invalid central JSON result {number}") from None
        if not isinstance(result, dict):
            raise ValueError(f"Central JSON result {number} must be an object")
        results.append(result)
        remaining = remaining[end:].lstrip(whitespace)
    if remaining:
        raise ValueError("Unexpected output after two central JSON results")
    return results[0], results[1]


def capture(container_id, secret):
    if not re.fullmatch("[a-f0-9]{64}", container_id):
        raise ValueError("Expected an accepted full Docker container ID")
    docker = shutil.which("docker.exe" if os.name == "nt" else "docker")
    if not docker:
        raise ValueError("Docker executable unavailable")
    base = [docker, "--context", "desktop-linux"]
    result = subprocess.run(base + ["inspect", "--format",
        "{{.Id}}|{{.Config.Image}}|{{.State.Running}}|{{len .HostConfig.PortBindings}}", CONTAINER],
        capture_output=True, timeout=10, check=False)
    if result.returncode or result.stdout.decode().strip() != f"{container_id}|{IMAGE}|true|0":
        raise ValueError("Central Docker identity, pin, runtime or port guard failed")
    if not re.fullmatch(r"[\x21-\x7e]{48}", secret):
        raise ValueError("BI credential structure differs")

    # The conditional runs server-side in psql before either data SELECT can dispatch.
    command = (
        "BEGIN ISOLATION LEVEL REPEATABLE READ READ ONLY;\n"
        "SET LOCAL statement_timeout = '5s';\nSET LOCAL lock_timeout = '2s';\nSET LOCAL TIME ZONE 'UTC';\n"
        "SELECT (current_database()='gbcw_day5_project' AND current_user='gbcw_day5_bi' "
        "AND current_setting('transaction_isolation')='repeatable read' "
        "AND current_setting('transaction_read_only')='on' "
        "AND current_setting('TimeZone')='UTC' "
        "AND current_setting('server_version_num')::int=180007) AS ready " 
        "\\gset\n\\if :ready\n"
        + export_select() + "\n" + verification_select()
        + "\n\\else\n\\echo IDENTITY_GUARD_FAILED\n\\endif\nROLLBACK;\n"
    )
    result = subprocess.run(base + ["exec", "-i", CONTAINER, "/bin/sh", "-c",
        "IFS= read -r PGPASSWORD || exit 3; export PGPASSWORD; "
        "exec psql -X -qAt -w -v ON_ERROR_STOP=1 -h 127.0.0.1 -U gbcw_day5_bi -d gbcw_day5_project"],
        input=(secret + "\n" + command).encode(), capture_output=True,
        timeout=MAX_SECONDS, check=False)
    if result.returncode:
        raise ValueError(f"Central psql stopped, exit {result.returncode}; query dispatch requires reconciliation")
    if len(result.stdout) > MAX_BYTES:
        raise ValueError("Central response byte cap exceeded")
    data, verified = decode_capture_results(result.stdout)
    return normalize(data), independent_rows(verified)


def main():
    start = monotonic()
    args = argparse.ArgumentParser(description=__doc__)
    args.add_argument("--container-id", required=True)
    args.add_argument("--output", required=True, type=Path)
    options = args.parse_args()
    output = options.output.resolve()
    repo = Path(__file__).resolve().parents[2]
    if output.exists() or not output.parent.is_dir() or output.is_relative_to(repo):
        raise ValueError("Output must be absent under an existing directory outside the checkout")
    import pyarrow as pa
    if pa.__version__ != "22.0.0" or not pa.Codec.is_available("zstd"):
        raise ValueError("Pinned Arrow/ZSTD runtime unavailable")
    secret = sys.stdin.readline(256).rstrip("\r\n")
    data, expected = capture(options.container_id, secret)
    if digest(data) != digest(expected):
        raise ValueError("Independent PostgreSQL output disagrees with extraction")
    # Retain failed staging for forensic inspection. Readers use the final name only.
    stage = Path(tempfile.mkdtemp(prefix=".academic-stage-", dir=output.parent))
    files = write_tables(stage, data)
    manifest = {
        "contract": "day5-academic-facts-v01", "valid_time_utc": [START, END],
        "collection_scope": "72-hour valid-time export envelope; not a collection window",
        "source": {"database": PROJECT, "reader": READER, "postgresql": "18.7",
                   "schema": "schema.sql + migrations 001–006"},
        "inputs": [
            "Day5_I03_Final_Acceptance_Review_v01.md, E1–E4 (bounded collection and run evidence)",
            "AC08/Card 44, 2026-12-03 10:00 UTC, Wind (representative assigning field origins/receipts)",
            "M006 sealed receipt site_provenance (Weather, existing protected evidence only)",
        ],
        "provenance_scope": "Identifiers are row keys, not claims of per-row assigning run; "
                            "last_collected_at is not run identity",
        "rows": {name: len(rows) for name, rows in data.items()},
        "datasets_sha256": {name: digest(rows) for name, rows in expected.items()},
        "logical_sha256": digest(expected),
        "files": files, "codec": "zstd/3, dictionary disabled", "reader": f"PyArrow {pa.__version__}",
        "empty_fact_partitions": [
            f"dataset={name}/utc_date=2026-12-{day:02d}"
            for name, (_, _, date_col) in SPECS.items() if date_col
            for day in (3, 4, 5)
            if not any(row[date_col].day == day for row in data[name])
        ],
    }
    body = canonical(manifest) + b"\n"
    if sum(f["bytes"] for f in files) + len(body) > MAX_BYTES:
        raise ValueError("Total export byte cap exceeded")
    with (stage / "manifest.json").open("xb") as stream:
        stream.write(body)
        stream.flush()
        os.fsync(stream.fileno())
    manifest_matches(stage, manifest)
    if digest(read_tables(stage)) != digest(expected):
        raise ValueError("Typed artifact does not reconcile to independent PostgreSQL extraction")
    if monotonic() - start > MAX_SECONDS:
        raise ValueError("End-to-end deadline exceeded before publication")
    if output.exists():
        raise ValueError("Output appeared during export")
    stage.rename(output)
    print(json.dumps({"output": str(output), "rows": manifest["rows"], "partitions": len(files),
                      "logical_sha256": manifest["logical_sha256"],
                      "manifest_sha256": hashlib.sha256(body).hexdigest(),
                      "central": {"connections": 1, "identity_selects": 1, "data_selects": 2}}))


if __name__ == "__main__":
    try:
        main()
    except (ValueError, OSError, subprocess.SubprocessError) as err:
        raise SystemExit(f"Export stopped: {err if type(err) is ValueError else type(err).__name__}")
