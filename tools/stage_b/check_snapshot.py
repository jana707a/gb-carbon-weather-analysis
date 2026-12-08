"""Run independent read-only calculations on the accepted typed Parquet snapshot."""

import argparse
import hashlib
import json
from pathlib import Path

from analysis import CITIES, HALF, HOUR, J02_KEYS, J02_START, carbon_hours, coverage, generation_hours, grid, moving_actual, pairs, weather_hours

MANIFEST_SHA = "18a40f1645f080bf9f40e35beca8e3a3522af31f5b1fc0ff114a0c89de1640f3"
LOGICAL_SHA = "35aea0ff34584cd0a32090023299c462f30578fb91d0f715482d1dbc2312440d"


def sha(payload):
    return hashlib.sha256(payload).hexdigest()


def snapshot(root):
    import pyarrow.parquet as parquet

    raw = (root / "manifest.json").read_bytes()
    if sha(raw) != MANIFEST_SHA:
        raise ValueError("accepted snapshot manifest identity did not match")
    manifest = json.loads(raw)
    if manifest["logical_sha256"] != LOGICAL_SHA:
        raise ValueError("accepted logical snapshot identity did not match")
    datasets = {}
    for part in manifest["files"]:
        path = root / part["path"]
        if path.stat().st_size != part["bytes"] or sha(path.read_bytes()) != part["sha256"]:
            raise ValueError("Parquet part differs from accepted manifest")
        table = parquet.ParquetFile(path).read()
        if table.num_rows != part["rows"]:
            raise ValueError("Parquet part row count does not match")
        dataset = part["path"].split("/")[0].split("=")[1]
        datasets.setdefault(dataset, []).extend(table.to_pylist())
    if {key: len(rows) for key, rows in datasets.items()} != manifest["rows"]:
        raise ValueError("snapshot row inventory does not match")
    return datasets


def analyze(data):
    start = J02_START.replace(hour=0)
    hours = grid(start, start + 24 * HOUR)
    lookback = grid(start - 2 * HOUR, start + 24 * HOUR)
    source = {row["source_name"]: row["source_id"] for row in data["data_sources"]}
    fuel = {row["fuel_id"]: row["fuel_code"] for row in data["fuel_types"]}
    city = {row["location_id"]: row["city"] for row in data["locations"]}
    carbon = [row for row in data["carbon_intensity"] if row["source_id"] == source["carbon_intensity"]]
    generation = [{**row, "fuel": fuel[row["fuel_id"]]} for row in data["generation_mix"]
                  if row["source_id"] == source["carbon_intensity"]]
    weather = [{**row, "city": city[row["location_id"]]} for row in data["weather_hourly"]
               if row["source_id"] == source["open_meteo"]]
    c = carbon_hours(carbon, lookback)
    moving = moving_actual(hours, c)
    g = generation_hours(generation, hours)
    w = weather_hours(weather, hours)
    paired = pairs(g, w)
    listed = {row["period_start"]: row for row in carbon if row["period_end"] - row["period_start"] == HALF}
    starts = tuple(hour + i * HALF for hour in hours for i in range(2))
    return {
        "data_basis": "verified retained snapshot only; deployed results and origin time require distinct evidence",
        "rows": {key: len(rows) for key, rows in data.items()},
        "dec03_forecast": coverage([listed.get(time, {}).get("forecast_value") for time in starts]),
        "dec03_actual": coverage([listed.get(time, {}).get("actual_value") for time in starts]),
        "actual_nonnull_snapshot": sum(row["actual_value"] is not None for row in carbon),
        "dec03_moving_means": sum(row["mean"] is not None for row in moving.values()),
        "j02_retained_current_actuals": [listed.get(time, {}).get("actual_value") for time in J02_KEYS],
        "j02_snapshot_forecast_timestamp": "separate accepted J02 evidence; not included in this Parquet export",
        "complete_generation_hours": [hour.isoformat() for hour, row in g.items() if row["complete"]],
        "wind_share_10_utc": g[start + 10 * HOUR]["shares"]["wind"],
        "wind_weighted_source_rows": [
            {key: row[key] for key in ("generation_id", "period_start", "period_end", "percentage")}
            for row in generation if row["fuel"] == "wind" and start + 10 * HOUR <= row["period_start"] < start + 11 * HOUR
        ],
        "evaluable_deviation_hours": sum(row["warning"] is not None for row in g.values()),
        "deviation_warning_hours": sum(row["warning"] is True for row in g.values()),
        "dec03_weather_coverage": {
            f"{location}/{column}": coverage([w[location, hour][column] for hour in hours])
            for location in CITIES for column in ("wind80", "wind180", "direction80", "direction180", "sunshine")
        },
        "dec03_eligible_pairs": {
            f"{location}/{name}": sum(row[0] == location for row in result)
            for name, result in paired.items() for location in CITIES
        },
        "manchester_source_point_values": {str(hour): w["Manchester", start + hour * HOUR] for hour in (6, 8, 19)},
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("snapshot", type=Path)
    arguments = parser.parse_args()
    print(json.dumps(analyze(snapshot(arguments.snapshot)), default=str, sort_keys=True, indent=2))
