
# Great Britain Carbon Intensity and Weather Data Analysis
# Data ingestion pipeline

import json
import os
import re
from datetime import datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation
from pathlib import Path

import psycopg
import requests

# Database connection
DB_CONFIG = {
    "dbname": os.getenv("PGDATABASE", "gb_energy_project"),
    "user": os.getenv("PGUSER", "jno"),
    "host": os.getenv("PGHOST", "localhost"),
    "port": int(os.getenv("PGPORT", "5432")),
    "password": os.getenv("PGPASSWORD") or None,
}

def fetch_live_carbon():
    """Fetch carbon forecasts and their collection time."""
    now = datetime.now(timezone.utc)
    stamp_time = now.replace(
        minute=0, second=0, microsecond=0
    )
    stamp = stamp_time.strftime("%Y-%m-%dT%H:%MZ")

    url = (
        f"https://api.carbonintensity.org.uk/"
        f"intensity/{stamp}/fw48h"
    )

    response = requests.get(
        url,
        headers={
            "Accept": "application/json",
            "User-Agent": "GB-Energy-Student-Project/1.0"
        },
        timeout=25
    )

    response.raise_for_status()
    payload = response.json()
    records = payload["data"]

    if not isinstance(records, list) or not records:
        raise ValueError("No carbon intensity records returned")

    collected_at = datetime.now(timezone.utc)
    return records, collected_at

HALF_HOUR = timedelta(minutes=30)
GENERATION_FUELS = {
    "biomass", "coal", "imports", "gas", "nuclear",
    "other", "hydro", "solar", "wind",
}


def _generation_utc(value):
    if not isinstance(value, str) or not re.fullmatch(
        r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}(?::\d{2}(?:\.\d{1,6})?)?(?:Z|[+-]\d{2}:\d{2})",
        value,
    ):
        raise ValueError("Invalid Generation timestamp")
    return datetime.fromisoformat(value).astimezone(timezone.utc)


def _generation_cutover(value):
    try:
        cutover = _generation_utc(value)
    except (ValueError, OverflowError) as exc:
        raise ValueError("Set GENERATION_HISTORY_FROM_UTC to an approved UTC hour") from exc
    if cutover != cutover.replace(minute=0, second=0, microsecond=0):
        raise ValueError("GENERATION_HISTORY_FROM_UTC must be on a UTC hour boundary")
    return cutover


def _generation_window(now, cutover):
    if now.utcoffset() is None:
        raise ValueError("Generation clock must be timezone-aware")
    end = now.astimezone(timezone.utc).replace(minute=0, second=0, microsecond=0)
    return max(end - timedelta(hours=3), _generation_cutover(cutover)), end


def _generation_fuels(rows):
    if not isinstance(rows, list):
        raise ValueError("Invalid Generation fuel list")
    accepted = {}
    for row in rows:
        if not isinstance(row, dict):
            raise ValueError("Invalid Generation fuel row")
        fuel, value = row.get("fuel"), row.get("perc")
        if not isinstance(fuel, str) or fuel not in GENERATION_FUELS or fuel in accepted:
            raise ValueError("Unknown or duplicate Generation fuel")
        if type(value) is int:
            value = Decimal(value)
        if not isinstance(value, Decimal) or not value.is_finite() or not 0 <= value <= 100:
            raise ValueError("Invalid Generation percentage")
        try:
            representable = value == value.quantize(Decimal("0.01"))
        except InvalidOperation as exc:
            raise ValueError("Unrepresentable Generation percentage") from exc
        if not representable:
            raise ValueError("Unrepresentable Generation percentage")
        accepted[fuel] = value
    if accepted.keys() != GENERATION_FUELS:
        raise ValueError("Missing Generation fuel")
    return [{"fuel": fuel, "perc": value} for fuel, value in accepted.items()]


def _select_generation_periods(payload, start, end):
    if not isinstance(payload, dict) or not isinstance(payload.get("data"), list):
        raise ValueError("Historical Generation response must contain a data array")
    slots = {start + i * HALF_HOUR: [] for i in range((end - start) // HALF_HOUR)}
    invalid, overlaps = set(), set()
    ignored = 0
    for row in payload["data"]:
        if not isinstance(row, dict):
            raise ValueError("Unattributable Generation period")
        a, b = _generation_utc(row.get("from")), _generation_utc(row.get("to"))
        if b <= a:
            slot = next((s for s in slots if s <= a < s + HALF_HOUR), None)
            if slot is None:
                raise ValueError("Unattributable invalid Generation interval")
            invalid.add(slot)
        elif b <= start or a >= end:
            ignored += 1
        elif a in slots and b == a + HALF_HOUR:
            slots[a].append(row)
        else:
            overlaps.update(s for s in slots if a < s + HALF_HOUR and b > s)

    selected, missing, duplicates = [], [], []
    for a, rows in slots.items():
        if len(rows) > 1:
            duplicates.append(a)
        elif a in invalid or a in overlaps:
            continue
        elif not rows:
            missing.append(a)
        else:
            try:
                fuels = _generation_fuels(rows[0].get("generationmix"))
            except ValueError:
                invalid.add(a)
                continue
            selected.append({"from": a, "to": a + HALF_HOUR, "generationmix": fuels})

    warning_band = Decimal("1.00")
    percentage_warnings = []
    for period in selected:
        total = sum(item["perc"] for item in period["generationmix"])
        deviation = total - Decimal("100")
        if abs(deviation) > warning_band:
            percentage_warnings.append({
                "from": period["from"].isoformat(),
                "sum": str(total),
                "deviation_pp": str(deviation),
            })

    quality = "NOT_EVALUATED"
    if selected:
        quality = "WARNING" if percentage_warnings else "WITHIN_BAND"
    coverage = {
        "from": start.isoformat(),
        "to": end.isoformat(),
        "expected_periods": len(slots),
        "valid_periods": len(selected),
        "missing": [a.isoformat() for a in missing],
        "invalid": [a.isoformat() for a in sorted(invalid)],
        "duplicate": [a.isoformat() for a in duplicates],
        "non_aligned_overlap": [a.isoformat() for a in sorted(overlaps)],
        "ignored_outside": ignored,
        "coverage": "COMPLETE" if len(selected) == len(slots) else "PARTIAL",
        "percentage_quality": {
            "status": quality,
            "warning_threshold_pp": str(warning_band),
            "warnings": percentage_warnings,
        },
    }
    return selected, coverage


def fetch_live_generation(start, end):
    start_path = start.strftime("%Y-%m-%dT%H:%MZ")
    end_path = end.strftime("%Y-%m-%dT%H:%MZ")
    url = f"https://api.carbonintensity.org.uk/generation/{start_path}/{end_path}"
    response = requests.get(
        url,
        headers={
            "Accept": "application/json",
            "User-Agent": "GB-Energy-Student-Project/1.0",
        },
        timeout=25,
        allow_redirects=False,
    )
    response.raise_for_status()
    if response.status_code != 200:
        raise ValueError(f"Unexpected Generation HTTP status: {response.status_code}")
    return _select_generation_periods(response.json(parse_float=Decimal), start, end)

def fetch_live_weather(latitude, longitude):
    """Fetch 48 hours of weather data from Open-Meteo."""

    url = "https://api.open-meteo.com/v1/forecast"

    params = {
        "latitude": float(latitude),
        "longitude": float(longitude),
        "hourly": (
            "wind_speed_80m,wind_direction_80m,"
            "wind_speed_180m,wind_direction_180m,"
            "sunshine_duration"
        ),
        "forecast_hours": 48,
        "timezone": "UTC",
        "wind_speed_unit": "kmh"
    }

    response = requests.get(
        url,
        params=params,
        headers={"Accept": "application/json"},
        timeout=30
    )

    response.raise_for_status()
    payload = response.json()

    if not isinstance(payload, dict):
        raise ValueError("Invalid weather API response")

    if payload.get("utc_offset_seconds") != 0:
        raise ValueError("Expected UTC weather timestamps")

    hourly = payload.get("hourly")

    if not isinstance(hourly, dict):
        raise ValueError("Missing weather hourly data")

    times = hourly.get("time")

    if not isinstance(times, list) or len(times) != 48:
        raise ValueError("Expected 48 hourly timestamps")

    fields = [
        "wind_speed_80m",
        "wind_direction_80m",
        "wind_speed_180m",
        "wind_direction_180m",
        "sunshine_duration"
    ]

    for field in fields:
        values = hourly.get(field)

        if not isinstance(values, list):
            raise ValueError(f"Missing weather field: {field}")

        if len(values) != len(times):
            raise ValueError(
                f"Weather data length mismatch: {field}"
            )

    return payload


# Location of saved API responses
SAMPLES_DIR = Path(__file__).resolve().parent / "api_samples"


def load_json(filename):
    """Load a saved API response from a JSON file."""
    file_path = SAMPLES_DIR / filename

    with file_path.open("r", encoding="utf-8") as file:
        return json.load(file)


def test_connection():
    """Check that Python can connect to PostgreSQL."""
    with psycopg.connect(**DB_CONFIG) as conn:
        print("Database connection OK")
        print("Database:", conn.info.dbname)


def ingest_carbon(records=None):
    """Insert or update carbon intensity records."""
    if records is None:
        records = load_json("carbon_48h.json")["data"]

    with psycopg.connect(**DB_CONFIG) as conn:
        source_row = conn.execute(
            "SELECT source_id FROM data_sources WHERE source_name = %s",
            ("carbon_intensity",)
        ).fetchone()

        if source_row is None:
            raise ValueError("Carbon intensity data source not found")

        source_id = source_row[0]

        inserted_rows = 0
        updated_rows = 0

        
        for record in records:
            intensity = record["intensity"]

            existing_row = conn.execute(
                """
                SELECT 1
                FROM carbon_intensity
                WHERE source_id = %s
                  AND period_start = %s
                  AND period_end = %s
                """,
                (
                    source_id,
                    record["from"],
                    record["to"]
                )
            ).fetchone()

            result = conn.execute(

                """
                INSERT INTO carbon_intensity (
                    source_id, period_start, period_end,
                    forecast_value, actual_value, intensity_index
                )
                VALUES (%s, %s, %s, %s, %s, %s)
                ON CONFLICT (source_id, period_start, period_end)
                DO UPDATE SET
                    forecast_value = EXCLUDED.forecast_value,
                    actual_value = COALESCE(
                        EXCLUDED.actual_value,
                        carbon_intensity.actual_value
                    ),
                    intensity_index = COALESCE(
                        EXCLUDED.intensity_index,
                        carbon_intensity.intensity_index
                    
                    ),
                    last_collected_at = NOW()
                WHERE
                    carbon_intensity.forecast_value
                        IS DISTINCT FROM EXCLUDED.forecast_value
                    OR carbon_intensity.actual_value
                        IS DISTINCT FROM COALESCE(
                            EXCLUDED.actual_value,
                            carbon_intensity.actual_value
                        )
                    OR carbon_intensity.intensity_index
                        IS DISTINCT FROM COALESCE(
                            EXCLUDED.intensity_index,
                            carbon_intensity.intensity_index
                        )
                        
                """,
                (
                    source_id,
                    record["from"],
                    record["to"],
                    intensity.get("forecast"),
                    intensity.get("actual"),
                    intensity.get("index")
                )
            )

            if result.rowcount == 1:
                if existing_row is None:
                    inserted_rows += 1
                else:
                    updated_rows += 1


    print("Carbon records processed:", len(records))
    print("Inserted rows:", inserted_rows)
    print("Updated rows:", updated_rows)
    return inserted_rows, updated_rows



def save_carbon_snapshots(records, collected_at):
    """Save historical carbon forecast snapshots."""
    if collected_at.tzinfo is None:
        raise ValueError("collected_at must include timezone")

    with psycopg.connect(**DB_CONFIG) as conn:
        source_row = conn.execute(
            """
            SELECT source_id
            FROM data_sources
            WHERE source_name = %s
            """,
            ("carbon_intensity",)
        ).fetchone()

        if source_row is None:
            raise ValueError("Carbon intensity source not found")

        source_id = source_row[0]
        saved_count = 0

        for record in records:
            forecast = record["intensity"].get("forecast")

            if forecast is None:
                continue

            intensity_row = conn.execute(
                """
                SELECT intensity_id
                FROM carbon_intensity
                WHERE source_id = %s
                  AND period_start = %s
                  AND period_end = %s
                """,
                (
                    source_id,
                    record["from"],
                    record["to"]
                )
            ).fetchone()

            if intensity_row is None:
                raise ValueError(
                    "Carbon intensity record not found for "
                    f"{record['from']} to {record['to']}"
                )

            intensity_id = intensity_row[0]

            result = conn.execute(
                """
                INSERT INTO carbon_forecast_snapshots (
                    intensity_id,
                    collected_at,
                    forecast_value
                )
                VALUES (%s, %s, %s)
                ON CONFLICT (intensity_id, collected_at)
                DO NOTHING
                RETURNING snapshot_id
                """,
                (
                    intensity_id,
                    collected_at,
                    forecast
                )
            ).fetchone()

            if result is not None:
                saved_count += 1

    print("Carbon snapshots saved:", saved_count)

def start_ingestion_run(source_name):
    """Create a running ingestion log entry."""
    with psycopg.connect(**DB_CONFIG) as conn:
        result = conn.execute(
            """
            INSERT INTO ingestion_runs (
                source_id,
                status
            )
            SELECT source_id, 'running'
            FROM data_sources
            WHERE source_name = %s
            RETURNING run_id
            """,
            (source_name,)
        ).fetchone()

        if result is None:
            raise ValueError(
                f"Data source not found: {source_name}"
            )

        return result[0]

def finish_ingestion_run(
    run_id,
    status,
    inserted_rows=0,
    updated_rows=0,
    error_message=None
):
    """Finish an ingestion run and record its result."""
    if status not in ("success", "failed"):
        raise ValueError("Invalid final ingestion status")

    if inserted_rows < 0 or updated_rows < 0:
        raise ValueError("Row counts cannot be negative")

    with psycopg.connect(**DB_CONFIG) as conn:
        result = conn.execute(
            """
            UPDATE ingestion_runs
            SET
                finished_at = NOW(),
                status = %s,
                inserted_rows = %s,
                updated_rows = %s,
                error_message = %s
            WHERE run_id = %s
              AND status = 'running'
            RETURNING run_id
            """,
            (
                status,
                inserted_rows,
                updated_rows,
                error_message,
                run_id
            )
        ).fetchone()

        if result is None:
            raise ValueError(
                f"No running ingestion found for run_id={run_id}"
            )


def run_live_carbon_ingestion(fetch_function=None):
    """Fetch, store, and log one live carbon ingestion run."""
    
    run_id = start_ingestion_run("carbon_intensity")

    try:
        if fetch_function is None:
            fetch_function = fetch_live_carbon

        records, collected_at = fetch_function()

        inserted, updated = ingest_carbon(records)

        save_carbon_snapshots(records, collected_at)

        finish_ingestion_run(
            run_id,
            "success",
            inserted_rows=inserted,
            updated_rows=updated
        )

        print("Carbon ingestion run completed:", run_id)

    except Exception as exc:
        finish_ingestion_run(
            run_id,
            "failed",
            error_message=str(exc)
        )
        raise


def ingest_generation(data=None):
    """Insert or update electricity generation mix records."""
    if data is None:
        data = load_json("generation_current.json")["data"]
    periods = [data] if isinstance(data, dict) else data

    with psycopg.connect(**DB_CONFIG) as conn:
        source_row = conn.execute(
            "SELECT source_id FROM data_sources WHERE source_name = %s",
            ("carbon_intensity",)
        ).fetchone()

        if source_row is None:
            raise ValueError("Carbon intensity source not found")

        source_id = source_row[0]

        fuel_rows = conn.execute(
            "SELECT fuel_code, fuel_id FROM fuel_types"
        ).fetchall()
        fuel_ids = {code: fuel_id for code, fuel_id in fuel_rows}

        
        count = 0
        inserted_rows = 0
        updated_rows = 0

        for period, item in (
            (period, item)
            for period in periods
            for item in period["generationmix"]
        ):
            fuel = item["fuel"]


            if fuel not in fuel_ids:
                raise ValueError(f"Unknown fuel type: {fuel}")

            existing_row = conn.execute(
                """
                SELECT 1
                FROM generation_mix
                WHERE source_id = %s
                  AND fuel_id = %s
                  AND period_start = %s
                  AND period_end = %s
                """,
                (
                    source_id,
                    fuel_ids[fuel],
                    period["from"],
                    period["to"]
                )
            ).fetchone()

            result = conn.execute(
             
                  """
                INSERT INTO generation_mix (
                    source_id, fuel_id, period_start,
                    period_end, percentage
                )
                VALUES (%s, %s, %s, %s, %s)
                ON CONFLICT (
                    source_id, fuel_id, period_start, period_end
                )
                DO UPDATE SET
                    percentage = EXCLUDED.percentage,
                    last_collected_at = NOW()
                WHERE generation_mix.percentage
                    IS DISTINCT FROM EXCLUDED.percentage

                """,
                (
                    source_id,
                    fuel_ids[fuel],
                    period["from"],
                    period["to"],
                    item["perc"]
                )
            )

            if result.rowcount == 1:
                if existing_row is None:
                    inserted_rows += 1
                else:
                    updated_rows += 1

            count += 1


    print("Generation records processed:", count)
    print("Generation inserted:", inserted_rows)
    print("Generation updated:", updated_rows)
    return inserted_rows, updated_rows

def run_live_generation_ingestion(cutover=None):
    """Fetch, store, and log one live generation ingestion run."""
    if cutover is None:
        cutover = os.getenv("GENERATION_HISTORY_FROM_UTC")
    start, end = _generation_window(datetime.now(timezone.utc), cutover)
    if start >= end:
        print("Generation response coverage: NOT_DUE (cutover has no closed hours)", flush=True)
        return

    run_id = start_ingestion_run("carbon_intensity")
    try:
        periods, coverage = fetch_live_generation(start, end)
        print("Generation response coverage: " + json.dumps(coverage), flush=True)
        if not periods:
            raise ValueError("No valid Generation periods in requested window")
        inserted, updated = ingest_generation(periods)

        finish_ingestion_run(
            run_id,
            "success",
            inserted_rows=inserted,
            updated_rows=updated
        )

        print("Generation ingestion run completed:", run_id)

    except Exception as exc:
        finish_ingestion_run(
            run_id,
            "failed",
            error_message=str(exc)
        )
        raise


def ingest_weather(weather_data=None):
    """Insert or update hourly weather records for three cities."""
    cities = ["London", "Manchester", "Edinburgh"]

    with psycopg.connect(**DB_CONFIG) as conn:
        source_row = conn.execute(
            "SELECT source_id FROM data_sources WHERE source_name = %s",
            ("open_meteo",)
        ).fetchone()

        if source_row is None:
            raise ValueError("Open-Meteo source not found")

        source_id = source_row[0]
        total = 0
        inserted_rows = 0
        updated_rows = 0


        for city in cities:
            location_row = conn.execute(
                """
                SELECT location_id, latitude, longitude
                FROM locations
                WHERE city = %s
                """,
                (city,)
            ).fetchone()


            if location_row is None:
                raise ValueError(f"Location not found: {city}")

            location_id, latitude, longitude = location_row
            if weather_data is None:
                data = fetch_live_weather(latitude, longitude)
            else:
                data = weather_data[city]
            hourly = data["hourly"]

            fields = [
                "wind_speed_80m",
                "wind_direction_80m",
                "wind_speed_180m",
                "wind_direction_180m",
                "sunshine_duration",
            ]

            times = hourly["time"]
            if any(len(hourly[field]) != len(times) for field in fields):
                raise ValueError(f"Hourly data length mismatch: {city}")

            for i, timestamp in enumerate(times):
                valid_at = datetime.fromisoformat(
                    timestamp.replace("Z", "+00:00")
                )

                if valid_at.tzinfo is None:
                    if data.get("utc_offset_seconds") != 0:
                        raise ValueError(
                            f"Expected UTC timestamps for {city}"
                        )
                    valid_at = valid_at.replace(tzinfo=timezone.utc)

                
                values = {
                    field: hourly[field][i]
                    for field in fields
                }

                if all(value is None for value in values.values()):
                    raise ValueError(
                        f"All weather measurements are missing for {city}: {timestamp}"
                    )


                for field in (
                    "wind_speed_80m",
                    "wind_speed_180m",
                    "sunshine_duration"
                ):
                    value = values[field]

                    if value is not None and (
                        not isinstance(value, (int, float))
                        or isinstance(value, bool)
                        or not 0 <= value < float("inf")
                    ):
                        raise ValueError(
                            f"Invalid {field} value for {city}: {value}"
                        )

                for field in (
                    "wind_direction_80m",
                    "wind_direction_180m"
                ):
                    value = values[field]

                    if value is not None and (
                        not isinstance(value, (int, float))
                        or isinstance(value, bool)
                        or not 0 <= value < float("inf")
                        or value > 360
                    ):
                        raise ValueError(
                            f"Invalid {field} value for {city}: {value}"
                        )

                existing_row = conn.execute(
                    """
                    SELECT 1
                    FROM weather_hourly
                    WHERE source_id = %s
                      AND location_id = %s
                      AND valid_at = %s
                    """,
                    (source_id, location_id, valid_at)
                ).fetchone()

                result = conn.execute(
                    """
                    INSERT INTO weather_hourly (
                        source_id, location_id, valid_at,
                        wind_speed_80m, wind_direction_80m,
                        wind_speed_180m, wind_direction_180m,
                        sunshine_duration_seconds
                    )
                    VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
                    ON CONFLICT (source_id, location_id, valid_at)
                   
                    DO UPDATE SET
                        wind_speed_80m = COALESCE(
                            EXCLUDED.wind_speed_80m,
                            weather_hourly.wind_speed_80m
                        ),
                        wind_direction_80m = COALESCE(
                            EXCLUDED.wind_direction_80m,
                            weather_hourly.wind_direction_80m
                        ),
                        wind_speed_180m = COALESCE(
                            EXCLUDED.wind_speed_180m,
                            weather_hourly.wind_speed_180m
                        ),
                        wind_direction_180m = COALESCE(
                            EXCLUDED.wind_direction_180m,
                            weather_hourly.wind_direction_180m
                        ),
                        sunshine_duration_seconds = COALESCE(
                            EXCLUDED.sunshine_duration_seconds,
                            weather_hourly.sunshine_duration_seconds
                        ),
                        last_collected_at = NOW()
                    WHERE
                        weather_hourly.wind_speed_80m IS DISTINCT FROM
                        COALESCE(
                            EXCLUDED.wind_speed_80m,
                            weather_hourly.wind_speed_80m
                        )
                        OR weather_hourly.wind_direction_80m IS DISTINCT FROM
                        COALESCE(
                            EXCLUDED.wind_direction_80m,
                            weather_hourly.wind_direction_80m
                        )
                        OR weather_hourly.wind_speed_180m IS DISTINCT FROM
                        COALESCE(
                            EXCLUDED.wind_speed_180m,
                            weather_hourly.wind_speed_180m
                        )
                        OR weather_hourly.wind_direction_180m IS DISTINCT FROM
                        COALESCE(
                            EXCLUDED.wind_direction_180m,
                            weather_hourly.wind_direction_180m
                        )
                        OR weather_hourly.sunshine_duration_seconds IS DISTINCT FROM
                        COALESCE(
                            EXCLUDED.sunshine_duration_seconds,
                            weather_hourly.sunshine_duration_seconds
                        )

                    """,
                    (
                        source_id,
                        location_id,
                        valid_at,
                        hourly["wind_speed_80m"][i],
                        hourly["wind_direction_80m"][i],
                        hourly["wind_speed_180m"][i],
                        hourly["wind_direction_180m"][i],
                        hourly["sunshine_duration"][i],
                    )
                )

                if result.rowcount == 1:
                    if existing_row is None:
                        inserted_rows += 1
                    else:
                        updated_rows += 1


            print(f"{city} weather records processed:", len(times))
            total += len(times)

    print("Total weather records processed:", total)
    print("Weather inserted:", inserted_rows)
    print("Weather updated:", updated_rows)
    return inserted_rows, updated_rows


def run_live_weather_ingestion():
    """Fetch, store, and log one live weather ingestion run."""
    run_id = start_ingestion_run("open_meteo")

    try:
        inserted, updated = ingest_weather()

        finish_ingestion_run(
            run_id,
            "success",
            inserted_rows=inserted,
            updated_rows=updated
        )

        print("Weather ingestion run completed:", run_id)

    except Exception as exc:
        finish_ingestion_run(
            run_id,
            "failed",
            error_message=str(exc)
        )
        raise


def run_live_pipeline():
    """Validate configuration before any live collection or database work."""
    cutover = os.getenv("GENERATION_HISTORY_FROM_UTC")
    _generation_cutover(cutover)
    test_connection()
    run_live_carbon_ingestion()
    run_live_generation_ingestion(cutover)
    run_live_weather_ingestion()


if __name__ == "__main__":
    run_live_pipeline()

