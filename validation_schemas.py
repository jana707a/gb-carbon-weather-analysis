"""Raw adapters and typed, non-coercing schemas for PostgreSQL fact batches."""

import re
from datetime import datetime, timedelta, timezone
from decimal import Decimal

import pandas as pd
import pandera.pandas as pa


HALF_HOUR = timedelta(minutes=30)
WEATHER_FIELDS = {
    "wind_speed_80m": Decimal("999999.99"),
    "wind_direction_80m": Decimal("360"),
    "wind_speed_180m": Decimal("999999.99"),
    "wind_direction_180m": Decimal("360"),
    "sunshine_duration": Decimal("3600"),
}
WEATHER_UNITS = {
    "wind_speed_80m": "km/h",
    "wind_direction_80m": "°",
    "wind_speed_180m": "km/h",
    "wind_direction_180m": "°",
    "sunshine_duration": "s",
}
CARBON_MAX = Decimal("9999999.99")
UTC = pd.DatetimeTZDtype(unit="ns", tz="UTC")


def _in_range(value, maximum):
    return isinstance(value, Decimal) and value.is_finite() and 0 <= value <= maximum


def _decimal_column(maximum, nullable=False):
    return pa.Column(
        object,
        checks=pa.Check(lambda value: _in_range(value, maximum), element_wise=True),
        nullable=nullable,
    )


def _exact_half_hours(frame):
    return (
        (frame["period_start"].dt.minute.isin((0, 30)))
        & (frame["period_start"] == frame["period_start"].dt.floor("min"))
        & (frame["period_end"] - frame["period_start"] == HALF_HOUR)
    )


CARBON_SCHEMA = pa.DataFrameSchema(
    {
        "period_start": pa.Column(UTC),
        "period_end": pa.Column(UTC),
        "forecast": _decimal_column(CARBON_MAX, nullable=True),
        "actual": _decimal_column(CARBON_MAX, nullable=True),
        "index": pa.Column(pa.String, nullable=True),
    },
    checks=pa.Check(_exact_half_hours),
    unique=["period_start", "period_end"],
    strict=True,
)

GENERATION_SCHEMA = pa.DataFrameSchema(
    {
        "period_start": pa.Column(UTC),
        "period_end": pa.Column(UTC),
        "fuel": pa.Column(pa.String),
        "percentage": _decimal_column(Decimal("100")),
    },
    checks=pa.Check(_exact_half_hours),
    unique=["period_start", "period_end", "fuel"],
    strict=True,
)

WEATHER_SCHEMA = pa.DataFrameSchema(
    {
        "valid_at": pa.Column(UTC),
        **{name: _decimal_column(limit, nullable=True) for name, limit in WEATHER_FIELDS.items()},
    },
    checks=[
        pa.Check(lambda frame: frame["valid_at"] == frame["valid_at"].dt.floor("h")),
        pa.Check(lambda frame: frame[list(WEATHER_FIELDS)].notna().any(axis=1)),
    ],
    unique=["valid_at"],
    strict=True,
)


class PayloadValidationError(ValueError):
    """Payload cannot enter a fact write. Messages omit the rejected raw values."""


def _validate_batch(schema, rows, dataset):
    if not rows:
        raise PayloadValidationError(f"{dataset}: empty batch")
    try:
        frame = pd.DataFrame(rows, columns=list(schema.columns), dtype=object)
        for name in ("period_start", "period_end", "valid_at"):
            if name in frame:
                frame[name] = pd.to_datetime(frame[name], utc=True).astype(UTC)
        schema.validate(frame)
    except (pa.errors.SchemaError, ValueError, TypeError, OverflowError) as exc:
        raise PayloadValidationError(f"{dataset}: invalid typed batch") from exc
    # Keep the original UTC datetime and Decimal objects for psycopg.
    return tuple(rows)


def required_fields(record, names, dataset):
    if not isinstance(record, dict) or not set(names) <= record.keys():
        raise PayloadValidationError(f"{dataset}: missing required fields")
    return record


def utc_instant(value, dataset, *, allow_naive=False):
    pattern = r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}(?::\d{2}(?:\.\d{1,6})?)?"
    offset = r"(?:Z|[+-](?:[01]\d|2[0-3]):[0-5]\d)"
    pattern += offset + ("?" if allow_naive else "")
    if not isinstance(value, str) or not re.fullmatch(pattern, value):
        raise PayloadValidationError(f"{dataset}: invalid timestamp format")
    try:
        stamp = datetime.fromisoformat(value)
        if allow_naive:
            # Open-Meteo's UTC response uses naive timestamps with a zero offset header.
            if stamp.utcoffset() not in (None, timedelta(0)):
                raise PayloadValidationError(f"{dataset}: expected UTC timestamps")
            stamp = stamp.replace(tzinfo=timezone.utc)
        return stamp.astimezone(timezone.utc)
    except (ValueError, OverflowError) as exc:
        raise PayloadValidationError(f"{dataset}: invalid UTC timestamp") from exc


def _nullable_decimal(value, dataset):
    if value is None:
        return None
    if type(value) not in (Decimal, int, float):
        raise PayloadValidationError(f"{dataset}: invalid numeric type")
    return Decimal(str(value))


def carbon_batch(records):
    if not isinstance(records, list) or not records:
        raise PayloadValidationError("Carbon: expected a nonempty data array")
    normalized = {}
    for row in records:
        required_fields(row, ("from", "to", "intensity"), "Carbon")
        measure = required_fields(row["intensity"], ("forecast", "actual", "index"), "Carbon")
        start = utc_instant(row["from"], "Carbon")
        end = utc_instant(row["to"], "Carbon")
        forecast = _nullable_decimal(measure["forecast"], "Carbon")
        actual = _nullable_decimal(measure["actual"], "Carbon")
        index = measure["index"]
        if index is not None and (not isinstance(index, str) or "\0" in index):
            raise PayloadValidationError("Carbon: invalid intensity index")
        if any(value is not None and not value.is_finite() for value in (forecast, actual)):
            raise PayloadValidationError("Carbon: non-finite measurement")
        key = (start, end)
        candidate = (*key, forecast, actual, index)
        if key in normalized and normalized[key] != candidate:
            raise PayloadValidationError("Carbon: conflicting duplicate interval")
        normalized[key] = candidate
    return _validate_batch(CARBON_SCHEMA, list(normalized.values()), "Carbon")


def generation_batch(rows):
    return _validate_batch(GENERATION_SCHEMA, rows, "Generation")


def weather_batch(payload, *, expected_hours=None):
    required_fields(payload, ("utc_offset_seconds", "hourly"), "Weather")
    if type(payload["utc_offset_seconds"]) is not int or payload["utc_offset_seconds"] != 0:
        raise PayloadValidationError("Weather: expected a zero UTC offset")
    units = payload.get("hourly_units")
    if not isinstance(units, dict) or not WEATHER_UNITS.keys() <= units.keys():
        raise PayloadValidationError("Weather: missing required hourly units")
    for name, expected in WEATHER_UNITS.items():
        if units[name] != expected:
            raise PayloadValidationError(f"Weather: incompatible unit for {name}")
    hourly = required_fields(payload["hourly"], ("time", *WEATHER_FIELDS), "Weather")
    times = hourly["time"]
    if not isinstance(times, list) or not times:
        raise PayloadValidationError("Weather: expected a nonempty hourly array")
    if expected_hours is not None and len(times) != expected_hours:
        raise PayloadValidationError("Weather: unexpected hourly timestamp count")
    if any(not isinstance(hourly[name], list) or len(hourly[name]) != len(times) for name in WEATHER_FIELDS):
        raise PayloadValidationError("Weather: inconsistent hourly array lengths")
    stamps = [utc_instant(value, "Weather", allow_naive=True) for value in times]
    if len(set(stamps)) != len(stamps):
        raise PayloadValidationError("Weather: duplicate normalized timestamp")
    if any(right < left for left, right in zip(stamps, stamps[1:])):
        raise PayloadValidationError("Weather: timestamps out of order")
    rows = [
        (stamp, *(_nullable_decimal(hourly[name][i], "Weather") for name in WEATHER_FIELDS))
        for i, stamp in enumerate(stamps)
    ]
    # Reject non-finite Decimal values before pandas can treat some as null.
    if any(value is not None and not value.is_finite() for row in rows for value in row[1:]):
        raise PayloadValidationError("Weather: non-finite measurement")
    return _validate_batch(WEATHER_SCHEMA, rows, "Weather")


