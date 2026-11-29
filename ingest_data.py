
# Great Britain Carbon Intensity and Weather Data Analysis
# Data ingestion pipeline

import json
import os
import re
from datetime import datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation
from pathlib import Path
from uuid import uuid4

import psycopg
from fetch_retry import fetch
from ingestion_metadata import PREREQUISITES, record_unrun_tasks, task_run
from validation_schemas import (
    HALF_HOUR,
    PayloadValidationError,
    carbon_batch,
    generation_batch,
    required_fields,
    utc_instant,
    weather_batch,
)

# Database connection
DB_CONFIG = {
    "dbname": os.getenv("PGDATABASE", "gb_energy_project"),
    "user": os.getenv("PGUSER", "jno"),
    "host": os.getenv("PGHOST", "localhost"),
    "port": int(os.getenv("PGPORT", "5432")),
    "password": os.getenv("PGPASSWORD") or None,
}

def _response_payload(response, run):
    try:
        return response.json(parse_float=Decimal)
    except ValueError as exc:
        if run is not None:
            run.received(None)
            run.provenance.append({"input": "unparseable JSON; response body omitted"})
        raise PayloadValidationError("Invalid provider JSON") from exc


def fetch_live_carbon(run=None):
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

    if run is not None:
        run.endpoint = url
        run.requested_start = stamp_time
        run.requested_end = stamp_time + timedelta(hours=48)

    response = fetch(
        url,
        run=run,
        headers={
            "Accept": "application/json",
            "User-Agent": "GB-Energy-Student-Project/1.0"
        },
    )

    payload = _response_payload(response, run)
    collected_at = datetime.now(timezone.utc)
    if run is not None:
        run.received(payload, collected_at)
    records = required_fields(payload, ("data",), "Carbon")["data"]
    if not isinstance(records, list) or not records:
        raise PayloadValidationError("Carbon: expected a nonempty data array")
    return records, collected_at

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


def _select_generation_periods(payload, start, end, rejections=None):
    if not isinstance(payload, dict) or not isinstance(payload.get("data"), list):
        raise ValueError("Historical Generation response must contain a data array")
    slots = {start + i * HALF_HOUR: [] for i in range((end - start) // HALF_HOUR)}
    invalid, overlaps = set(), set()
    rejected_inputs = {}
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
            rejected_inputs.setdefault(slot, []).append(row)
        elif b <= start or a >= end:
            ignored += 1
        elif a in slots and b == a + HALF_HOUR:
            slots[a].append(row)
        else:
            affected = [slot for slot in slots if a < slot + HALF_HOUR and b > slot]
            overlaps.update(affected)
            for slot in affected:
                rejected_inputs.setdefault(slot, []).append(row)

    selected, missing, duplicates = [], [], []
    for a, rows in slots.items():
        reason = None
        if len(rows) > 1:
            duplicates.append(a)
            reason = "duplicate period"
        elif a in invalid or a in overlaps:
            reason = "invalid or overlapping interval"
        elif not rows:
            missing.append(a)
        else:
            try:
                fuels = _generation_fuels(rows[0].get("generationmix"))
            except ValueError:
                invalid.add(a)
                reason = "invalid fuel mix"
            else:
                selected.append({"from": a, "to": a + HALF_HOUR, "generationmix": fuels})
        if reason is not None and rejections is not None:
            rejections.append(("slot", reason, {
                "from": a.isoformat(), "to": (a + HALF_HOUR).isoformat(),
                "data": rows + rejected_inputs.get(a, []),
            }))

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


def fetch_live_generation(start, end, run=None, rejections=None):
    start_path = start.strftime("%Y-%m-%dT%H:%MZ")
    end_path = end.strftime("%Y-%m-%dT%H:%MZ")
    url = f"https://api.carbonintensity.org.uk/generation/{start_path}/{end_path}"
    if run is not None:
        run.endpoint = url
    response = fetch(
        url,
        run=run,
        headers={
            "Accept": "application/json",
            "User-Agent": "GB-Energy-Student-Project/1.0",
        },
    )
    if response.status_code != 200:
        raise ValueError(f"Unexpected Generation HTTP status: {response.status_code}")
    payload = _response_payload(response, run)
    if run is not None:
        run.received(payload)
    try:
        return _select_generation_periods(payload, start, end, rejections)
    except ValueError as exc:
        raise PayloadValidationError("Generation: response could not be assigned to slots") from exc

WEATHER_HOURS = 48
WEATHER_HOUR = timedelta(hours=1)


def _weather_utc_hour():
    return datetime.now(timezone.utc).replace(minute=0, second=0, microsecond=0)


def fetch_live_weather(latitude, longitude, run=None):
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
        "forecast_hours": WEATHER_HOURS,
        "timezone": "UTC",
        "wind_speed_unit": "kmh",
        "timeformat": "iso8601",
    }

    response = fetch(
        url,
        run=run,
        params=params,
        headers={"Accept": "application/json"},
    )

    return _response_payload(response, run)


# Location of saved API responses
SAMPLES_DIR = Path(__file__).resolve().parent / "api_samples"


def load_json(filename):
    """Load a saved API response from a JSON file."""
    file_path = SAMPLES_DIR / filename

    with file_path.open("r", encoding="utf-8") as file:
        return json.load(file, parse_float=Decimal)


def test_connection():
    """Check that Python can connect to PostgreSQL."""
    with psycopg.connect(**DB_CONFIG) as conn:
        print("Database connection OK")
        print("Database:", conn.info.dbname)


def _upsert_carbon(conn, source_id, row):
    start, end, forecast, actual, intensity_index = row
    result = conn.execute(
        """
        INSERT INTO carbon_intensity (
            source_id, period_start, period_end, forecast_value, actual_value, intensity_index
        )
        VALUES (%s, %s, %s, %s, %s, %s)
        ON CONFLICT (source_id, period_start, period_end)
        DO UPDATE SET
            forecast_value = EXCLUDED.forecast_value,
            actual_value = COALESCE(EXCLUDED.actual_value, carbon_intensity.actual_value),
            intensity_index = COALESCE(EXCLUDED.intensity_index, carbon_intensity.intensity_index),
            last_collected_at = NOW()
        WHERE carbon_intensity.forecast_value IS DISTINCT FROM EXCLUDED.forecast_value
           OR (EXCLUDED.actual_value IS NOT NULL
               AND carbon_intensity.actual_value IS DISTINCT FROM EXCLUDED.actual_value)
           OR (EXCLUDED.intensity_index IS NOT NULL
               AND carbon_intensity.intensity_index IS DISTINCT FROM EXCLUDED.intensity_index)
        RETURNING intensity_id, OLD.intensity_id IS NULL AS inserted
        """,
        (source_id, start, end, forecast, actual, intensity_index),
    ).fetchone()
    if result is not None:
        return result
    intensity_id, = conn.execute(
        """
        SELECT intensity_id FROM carbon_intensity
        WHERE source_id = %s AND period_start = %s AND period_end = %s
        """,
        (source_id, start, end),
    ).fetchone()
    return intensity_id, None


def _write_carbon_snapshot(conn, intensity_id, collected_at, forecast):
    saved = conn.execute(
        """
        INSERT INTO carbon_forecast_snapshots (intensity_id, collected_at, forecast_value)
        VALUES (%s, %s, %s)
        ON CONFLICT (intensity_id, collected_at) DO NOTHING
        RETURNING snapshot_id
        """,
        (intensity_id, collected_at, forecast),
    ).fetchone()
    if saved is None:
        same_forecast, = conn.execute(
            """
            SELECT forecast_value = %s::numeric(9,2)
            FROM carbon_forecast_snapshots
            WHERE intensity_id = %s AND collected_at = %s
            """,
            (forecast, intensity_id, collected_at),
        ).fetchone()
        if not same_forecast:
            raise PayloadValidationError("Carbon: conflicting forecast for existing snapshot")


def ingest_carbon(records=None, collected_at=None, *, run=None):
    """Commit one validated Carbon batch and its snapshots in the same transaction."""
    if records is None:
        records = load_json("carbon_48h.json")["data"]
    if collected_at is None and run is None:
        collected_at = datetime.now(timezone.utc)
    if not isinstance(collected_at, datetime) or collected_at.utcoffset() is None:
        raise PayloadValidationError("Carbon: collection time must be timezone-aware")
    collected_at = collected_at.astimezone(timezone.utc)
    rows = carbon_batch(records)

    if run is not None:
        run.accepted = len(rows)
        run.coverage = {
            "from": min(row[0] for row in rows).isoformat(),
            "to": max(row[1] for row in rows).isoformat(),
            "validated_intervals": len(rows),
        }

    inserted_rows = updated_rows = 0
    with psycopg.connect(**DB_CONFIG) as conn:
        source = conn.execute(
            "SELECT source_id FROM data_sources WHERE source_name = %s",
            ("carbon_intensity",),
        ).fetchone()
        if source is None:
            raise ValueError("Carbon intensity data source not found")

        # Lock conflicting business keys in a consistent order across writers.
        snapshots = []
        for row in sorted(rows, key=lambda row: row[:2]):
            intensity_id, inserted = _upsert_carbon(conn, source[0], row)
            inserted_rows += inserted is True
            updated_rows += inserted is False
            if row[2] is not None:
                snapshots.append((intensity_id, row[2]))
        for intensity_id, forecast in snapshots:
            _write_carbon_snapshot(conn, intensity_id, collected_at, forecast)

        if run is not None:
            run.success(conn, len(rows), inserted_rows, updated_rows)

    print("Carbon records processed:", len(rows))
    print("Inserted rows:", inserted_rows)
    print("Updated rows:", updated_rows)
    return inserted_rows, updated_rows


def run_live_carbon_ingestion(fetch_function=None, *, cycle_id=None):
    """Fetch, validate and commit the Carbon task."""
    with task_run(DB_CONFIG, "carbon", cycle_id) as run:
        if fetch_function is None:
            records, collected_at = fetch_live_carbon(run)
        else:
            records, collected_at = fetch_function()
            run.received(records, collected_at)
        ingest_carbon(records, collected_at, run=run)

    print("Carbon ingestion run completed:", run.run_id)


def ingest_generation(data=None, *, run=None):
    """Insert or update electricity generation mix records."""
    if data is None:
        data = load_json("generation_current.json")["data"]
    periods = [data] if isinstance(data, dict) else data
    if not isinstance(periods, list):
        raise PayloadValidationError("Generation: expected a period list")
    rows = []
    for period in periods:
        required_fields(period, ("from", "to", "generationmix"), "Generation")
        bounds = tuple(
            value.astimezone(timezone.utc)
            if isinstance(value, datetime) and value.utcoffset() is not None
            else utc_instant(value, "Generation")
            for value in (period["from"], period["to"])
        )
        fuels = _generation_fuels(period["generationmix"])
        rows.extend((*bounds, item["fuel"], item["perc"]) for item in fuels)
    rows = generation_batch(rows)
    if run is not None:
        run.accepted = len(rows)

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

        for period_start, period_end, fuel, percentage in rows:
            if fuel not in fuel_ids:
                raise ValueError(f"Unknown fuel type: {fuel}")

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
                RETURNING OLD.generation_id IS NULL AS inserted

                """,
                (
                    source_id,
                    fuel_ids[fuel],
                    period_start,
                    period_end,
                    percentage
                )
            )
            change = result.fetchone()
            if change is not None:
                inserted_rows += change[0]
                updated_rows += not change[0]
            count += 1

        if run is not None:
            run.success(conn, len(rows), inserted_rows, updated_rows)

    print("Generation records processed:", count)
    print("Generation inserted:", inserted_rows)
    print("Generation updated:", updated_rows)
    return inserted_rows, updated_rows

def run_live_generation_ingestion(cutover=None, *, cycle_id=None):
    """Fetch, quarantine rejected slots and persist the eligible Generation slots."""
    if cutover is None:
        cutover = os.getenv("GENERATION_HISTORY_FROM_UTC")
    start, end = _generation_window(datetime.now(timezone.utc), cutover)
    if start >= end:
        print("Generation response coverage: NOT_DUE (cutover has no closed hours)", flush=True)
        record_unrun_tasks(DB_CONFIG, cycle_id if cycle_id is not None else uuid4(),
                           ("generation",), "not_due", "cutover_has_no_closed_hours")
        return

    with task_run(DB_CONFIG, "generation", cycle_id, requested_start=start, requested_end=end) as run:
        rejections = []
        periods, coverage = fetch_live_generation(start, end, run, rejections)
        run.coverage = coverage
        run.partial = coverage["coverage"] == "PARTIAL"
        run.quarantine(rejections)
        print("Generation response coverage: " + json.dumps(coverage), flush=True)
        if not periods:
            run.accepted = 0
            raise ValueError("No valid Generation periods in requested window")
        ingest_generation(periods, run=run)

    print("Generation ingestion run completed:", run.run_id)


def _weather_site(city, latitude, longitude, payload, run):
    response = payload if isinstance(payload, dict) else {}
    grid = {}
    for key, bound in (("latitude", 90), ("longitude", 180)):
        value = response.get(key)
        if type(value) in (int, float, Decimal) and (type(value) is not Decimal or value.is_finite()) and -bound <= value <= bound:
            grid[key] = float(value)
    provenance = {
        "city": city,
        "requested": {"latitude": float(latitude), "longitude": float(longitude)},
        "returned_grid": grid or None,
        "forecast_hours": WEATHER_HOURS,
        "collected_at": run.observed_at.isoformat(),
    }
    model = response.get("model")
    if isinstance(model, str) and re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,59}", model):
        provenance["provider_model"] = model
    hourly = response.get("hourly")
    if isinstance(hourly, dict) and isinstance(hourly.get("time"), list):
        provenance["returned_timestamp_count"] = len(hourly["time"])
    run.provenance.append(provenance)
    return provenance


def _weather_coverage(rows, request_start, receipt_hour):
    """Test whether a provider current-hour window can contain every valid time."""
    first, last = rows[0][0], rows[-1][0]
    missing_between = (last - first) // WEATHER_HOUR + 1 - len(rows)
    coverage = {
        "returned_first_valid_at": first.isoformat(),
        "returned_last_valid_at": last.isoformat(),
        "validated_hours": len(rows),
        "missing_internal_hours": missing_between,
    }
    if request_start is not None:
        # forecast_hours includes the provider's current hour. A fetch or retry
        # crossing an hour may be evaluated by the provider on either side.
        earliest = max(request_start, last - (WEATHER_HOURS - 1) * WEATHER_HOUR)
        latest = min(receipt_hour, first)
        if earliest > latest:
            raise PayloadValidationError("Weather: timestamps outside the requested forecast window")
        coverage.update(
            expected_hours=WEATHER_HOURS,
            missing_requested_hours=WEATHER_HOURS - len(rows),
            coverage_status="complete" if len(rows) == WEATHER_HOURS else "partial",
        )
    return coverage


def ingest_weather(weather_data=None, *, run=None):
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


        batches = []
        if weather_data is not None:
            required_fields(weather_data, cities, "Weather")

        # Validate all city batches before the first fact write.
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
            if run is not None:
                run.payload = None
            request_start = receipt_hour = None
            if weather_data is None:
                request_start = _weather_utc_hour()
                payload = fetch_live_weather(latitude, longitude, run)
                receipt_hour = _weather_utc_hour()
            else:
                payload = weather_data[city]
            if run is not None:
                run.received(payload)
                site = _weather_site(city, latitude, longitude, payload, run)
                if request_start is not None:
                    site["earliest_requested_start"] = request_start.isoformat()
                    site["latest_requested_end_exclusive"] = (
                        receipt_hour + WEATHER_HOURS * WEATHER_HOUR
                    ).isoformat()
            rows = weather_batch(payload)
            if run is not None:
                site["returned_first_valid_at"] = rows[0][0].isoformat()
                site["returned_last_valid_at"] = rows[-1][0].isoformat()
            coverage = _weather_coverage(rows, request_start, receipt_hour)
            if run is not None:
                site.update(coverage)
                run.partial |= coverage.get("coverage_status") == "partial"
            batches.append((city, location_id, rows))

        if run is not None:
            run.accepted = sum(len(rows) for _, _, rows in batches)
            run.coverage = {
                "cities": len(batches),
                "validated_forecasts": run.accepted,
                "sites": run.provenance,
            }

        for city, location_id, rows in batches:
            for valid_at, speed_80m, direction_80m, speed_180m, direction_180m, sunshine in rows:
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
                    RETURNING OLD.weather_id IS NULL AS inserted
                    """,
                    (
                        source_id,
                        location_id,
                        valid_at,
                        speed_80m,
                        direction_80m,
                        speed_180m,
                        direction_180m,
                        sunshine,
                    )
                )

                change = result.fetchone()
                if change is not None:
                    inserted_rows += change[0]
                    updated_rows += not change[0]

            print(f"{city} weather records processed:", len(rows))
            total += len(rows)

        if run is not None:
            run.success(conn, total, inserted_rows, updated_rows)

    print("Total weather records processed:", total)
    print("Weather inserted:", inserted_rows)
    print("Weather updated:", updated_rows)
    return inserted_rows, updated_rows


def run_live_weather_ingestion(*, cycle_id=None):
    with task_run(DB_CONFIG, "weather", cycle_id) as run:
        ingest_weather(run=run)
    print("Weather ingestion run completed:", run.run_id)


def run_live_pipeline():
    """Validate configuration before any live collection or database work."""
    cutover = os.getenv("GENERATION_HISTORY_FROM_UTC")
    _generation_cutover(cutover)
    test_connection()
    cycle_id = uuid4()
    tasks = {
        "carbon": run_live_carbon_ingestion,
        "generation": lambda **kwargs: run_live_generation_ingestion(cutover, **kwargs),
        "weather": run_live_weather_ingestion,
    }
    completed = set()
    for dataset, action in tasks.items():
        prerequisite = PREREQUISITES[dataset]
        if prerequisite is not None and prerequisite not in completed:
            raise RuntimeError("Pipeline dependency order is invalid")
        try:
            action(cycle_id=cycle_id)
        except Exception as error:
            downstream = tuple(name for name in tasks if name not in completed and name != dataset)
            try:
                record_unrun_tasks(DB_CONFIG, cycle_id, downstream, "skipped", f"upstream_{dataset}_failed")
            except Exception:
                error.add_note("Downstream skips could not be recorded")
            raise
        completed.add(dataset)


if __name__ == "__main__":
    run_live_pipeline()
