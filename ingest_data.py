
# Great Britain Carbon Intensity and Weather Data Analysis
# Data ingestion pipeline

import json
import os
import re
from datetime import datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation
from pathlib import Path
from uuid import UUID, uuid4

import psycopg
from psycopg.types.json import Jsonb

from fetch_retry import FetchFailure, fetch
from ingestion_metadata import CarbonRun, QuarantineUnavailable, record_unrun_tasks, task_run, transaction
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

def _reject_json_constant(value):
    raise ValueError("Nonstandard JSON numeric constant")


def _response_payload(response, run):
    try:
        return response.json(parse_float=Decimal, parse_constant=_reject_json_constant)
    except ValueError as exc:
        if run is not None:
            run.received(None)
            run.provenance.append({"input": "unparseable JSON; response body omitted"})
        raise PayloadValidationError("Invalid provider JSON") from exc


def fetch_live_carbon(run):
    """Read the exact window issued by the protected Carbon operation."""
    if not isinstance(run, CarbonRun) or run.endpoint is None:
        raise ValueError("Carbon acquisition requires a managed operation")
    url = run.endpoint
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


class CarbonCycleFailed(RuntimeError):
    """Carbon reached a known failed terminal outcome."""


def _run_carbon_operation(run, endpoint, start, end):
    run.endpoint, run.requested_start, run.requested_end = endpoint, start, end
    try:
        records, collected_at = fetch_live_carbon(run)
        rows = carbon_batch(records)
    except FetchFailure as error:
        run.fail_operation("deferred" if error.deferred else "transport")
        return "failed"
    except PayloadValidationError:
        run.reject_operation("invalid_payload")
        return "failed"

    # The database recomputes coverage and enforces the same boundary at the writer.
    wire = Jsonb([
        {"s": s.isoformat(), "e": e.isoformat(), "f": None if f is None else str(f),
         "a": None if a is None else str(a), "i": index}
        for s, e, f, a, index in rows
    ])
    unexpected = any(
        not (s >= start and e <= end) and e != start and s != end
        for s, e, *_ in rows
    )
    if unexpected:
        try:
            run.quarantine_operation(wire)
        except QuarantineUnavailable:
            run.fail_operation("quarantine_failed")
            return "failed"
    try:
        return run.apply_operation(wire, collected_at, len(records))
    except psycopg.DatabaseError as error:
        if error.sqlstate != "PCA01":
            raise
        run.reject_operation("snapshot_conflict")
        return "failed"


def run_live_carbon_ingestion(run, forward):
    """Execute both managed operations on the cycle's original connection."""
    status = _run_carbon_operation(run, *forward)
    if status in ("success", "partial"):
        with run.transaction() as conn:
            history, endpoint, start, end = conn.execute(
                "SELECT * FROM ingestion_meta.carbon_open_history(%s)", (run.run_id,)
            ).fetchone()
        if history == "open":
            run.operation = 2
            run.accepted_attempt = None
            run.payload = None
            _run_carbon_operation(run, endpoint, start, end)
    with run.transaction() as conn:
        status, = conn.execute(
            "SELECT ingestion_meta.carbon_finish(%s)", (run.run_id,)
        ).fetchone()
    if status == "failed":
        raise CarbonCycleFailed("Carbon failed; inspect durable operation outcomes")
    print("Carbon ingestion run completed:", run.run_id, status)


def _write_dataset(dataset, batches, run):
    if run is not None:
        return run.apply_dataset(batches)
    with transaction(DB_CONFIG) as conn:
        inserted, updated, _ = conn.execute(
            "SELECT * FROM ingestion_meta.dataset_lineage_apply(%s,NULL,%s,NULL)",
            (dataset, Jsonb(batches)),
        ).fetchone()
    return inserted, updated


def _generation_input_paths(payload, selected):
    paths = {}
    for row_index, period in enumerate(payload["data"]):
        start, end = (_generation_utc(period[name]) for name in ("from", "to"))
        if (start, end) not in selected:
            continue
        for fuel_index, row in enumerate(period["generationmix"]):
            key = (start, end, row["fuel"])
            if key in paths:
                raise RuntimeError("Ambiguous accepted Generation source field")
            paths[key] = f"/data/{row_index}/generationmix/{fuel_index}/perc"
    return paths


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

    with transaction(DB_CONFIG, run.session if run is not None else None) as conn:
        fuel_ids = dict(conn.execute("SELECT fuel_code, fuel_id FROM fuel_types").fetchall())

    if run is not None:
        if run.received_attempt is None:
            raise RuntimeError("Generation has no exact successful fetch attempt")
        operation, attempt = run.received_attempt
        paths = _generation_input_paths(run.payload, {(start, end) for start, end, _, _ in rows})
    else:
        operation = attempt = None
    records = []
    for start, end, fuel, percentage in rows:
        if fuel not in fuel_ids:
            raise ValueError(f"Unknown fuel type: {fuel}")
        record = {"fuel_id": fuel_ids[fuel], "period_start": start.isoformat(),
                  "period_end": end.isoformat(), "percentage": str(percentage)}
        if run is not None:
            record["paths"] = {"percentage": paths[(start, end, fuel)]}
        records.append(record)
    count = len(records)
    if records:
        inserted_rows, updated_rows = _write_dataset("generation", [{
            "operation": operation, "attempt": attempt, "rows": records,
        }], run)
    elif run is None:
        inserted_rows = updated_rows = 0
    else:
        raise ValueError("No validated Generation rows")
    print("Generation records processed:", count)
    print("Generation inserted:", inserted_rows)
    print("Generation updated:", updated_rows)
    return inserted_rows, updated_rows

def run_live_generation_ingestion(cutover=None, *, cycle_id, session):
    """Fetch, quarantine rejected slots and persist the eligible Generation slots."""
    if cutover is None:
        cutover = os.getenv("GENERATION_HISTORY_FROM_UTC")
    start, end = _generation_window(datetime.now(timezone.utc), cutover)
    if start >= end:
        print("Generation response coverage: NOT_DUE (cutover has no closed hours)", flush=True)
        record_unrun_tasks(DB_CONFIG, cycle_id if cycle_id is not None else uuid4(),
                           ("generation",), "not_due", "cutover_has_no_closed_hours", session=session)
        return

    with task_run(DB_CONFIG, "generation", cycle_id, requested_start=start, requested_end=end,
                  session=session) as run:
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
    if run is not None and weather_data is not None:
        raise ValueError("A managed Weather write requires successful HTTP receipts")

    with transaction(DB_CONFIG, run.session if run is not None else None) as conn:
        sites = {
            city: conn.execute(
                "SELECT location_id, latitude, longitude FROM locations WHERE city = %s", (city,)
            ).fetchone()
            for city in cities
        }

    total = 0


    batches = []
    if weather_data is not None:
        required_fields(weather_data, cities, "Weather")

    # Validate all city batches before the first fact write.
    for city in cities:
        location_row = sites[city]


        if location_row is None:
            raise ValueError(f"Location not found: {city}")

        location_id, latitude, longitude = location_row
        if run is not None:
            run.payload = None
        request_start = receipt_hour = None
        if weather_data is None:
            if run is not None:
                run.fetch_location_id = location_id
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
        field_names = ("wind_speed_80m", "wind_direction_80m", "wind_speed_180m",
                       "wind_direction_180m", "sunshine_duration_seconds")
        source_names = (*field_names[:4], "sunshine_duration")
        operation = attempt = None
        records = []
        if run is not None:
            if run.received_attempt is None:
                raise RuntimeError("Weather site has no exact successful fetch attempt")
            operation, attempt = run.received_attempt
            slots = {utc_instant(stamp, "Weather", allow_naive=True): index
                     for index, stamp in enumerate(payload["hourly"]["time"])}
        for stamp, *values in rows:
            record = dict(zip(field_names, (None if v is None else str(v) for v in values), strict=True))
            record["valid_at"] = stamp.isoformat()
            if run is not None:
                record["paths"] = {
                    field: f"/hourly/{source}/{slots[stamp]}"
                    for field, source in zip(field_names, source_names, strict=True)
                }
            records.append(record)
        batches.append({"operation": operation, "attempt": attempt, "location_id": location_id,
                        "site_provenance": site if run is not None else None, "rows": records})

    if run is not None:
        run.accepted = sum(len(batch["rows"]) for batch in batches)
        run.coverage = {
            "cities": len(batches),
            "validated_forecasts": run.accepted,
            "sites": run.provenance,
        }

    inserted_rows, updated_rows = _write_dataset("weather", batches, run)
    for city, batch in zip(cities, batches, strict=True):
        print(f"{city} weather records processed:", len(batch["rows"]))
        total += len(batch["rows"])
    print("Total weather records processed:", total)
    print("Weather inserted:", inserted_rows)
    print("Weather updated:", updated_rows)
    return inserted_rows, updated_rows


def run_live_weather_ingestion(*, cycle_id, session):
    with task_run(DB_CONFIG, "weather", cycle_id, session=session) as run:
        ingest_weather(run=run)
    print("Weather ingestion run completed:", run.run_id)


def run_live_pipeline():
    """Run one cycle on a single authenticated session; never reconnect to continue it."""
    cutover = os.getenv("GENERATION_HISTORY_FROM_UTC")
    _generation_cutover(cutover)
    try:
        deployment_id = UUID(os.getenv("CARBON_EXPECTED_DEPLOYMENT_ID", ""))
    except ValueError as error:
        raise ValueError("Set the approved CARBON_EXPECTED_DEPLOYMENT_ID") from error
    cycle_id = uuid4()
    with psycopg.connect(**DB_CONFIG, autocommit=True) as conn:
        identity = conn.execute("SELECT current_user = session_user, session_user").fetchone()
        if not identity[0] or identity[1] != DB_CONFIG["user"]:
            raise RuntimeError("Collector must use the approved authenticated login")
        with conn.transaction():
            started = conn.execute(
                "SELECT * FROM ingestion_meta.carbon_begin_cycle(%s,%s)",
                (cycle_id, deployment_id),
            ).fetchone()
        if started is None:
            print("Ingestion skipped: another session owns the cycle lock", flush=True)
            return

        run_id, *forward = started
        run = CarbonRun(DB_CONFIG, conn, run_id, cycle_id)
        tasks = (
            ("carbon", lambda: run_live_carbon_ingestion(run, forward)),
            ("generation", lambda: run_live_generation_ingestion(cutover, cycle_id=cycle_id, session=conn)),
            ("weather", lambda: run_live_weather_ingestion(cycle_id=cycle_id, session=conn)),
        )
        for index, (dataset, action) in enumerate(tasks):
            try:
                action()
            except Exception as error:
                downstream = [name for name, _ in tasks[index + 1:]]
                try:
                    record_unrun_tasks(DB_CONFIG, cycle_id, downstream, "skipped",
                                       f"upstream_{dataset}_failed", session=conn)
                    if isinstance(error, (CarbonCycleFailed, PayloadValidationError,
                                          QuarantineUnavailable, FetchFailure, ValueError)):
                        _close_cycle(conn, cycle_id)
                except Exception:
                    error.add_note("Cycle termination could not be confirmed; reconciliation required")
                raise
        _close_cycle(conn, cycle_id)


def _close_cycle(conn, cycle_id):
    with conn.transaction():
        conn.execute("SELECT ingestion_meta.carbon_close_cycle(%s)", (cycle_id,))


if __name__ == "__main__":
    run_live_pipeline()
