"""Typed, capped academic snapshot contract shared by the two readers."""

import hashlib
import json
from datetime import datetime, timezone
from decimal import Decimal

START = "2026-12-03T00:00:00Z"
END = "2026-12-06T00:00:00Z"
MAX_ROWS = 1200
MAX_BYTES = 4 * 1024 * 1024
MAX_SECONDS = 60

# Column descriptors follow schema.sql. Serving values retain Decimal and UTC µs.
SPECS = {
    "data_sources": ("source_id:i16 source_name:s", "source_id", None),
    "fuel_types": ("fuel_id:i16 fuel_code:s", "fuel_id", None),
    "locations": ("location_id:i16 city:s latitude:d8.5 longitude:d8.5", "location_id", None),
    "carbon_intensity": (
        "intensity_id:i64 source_id:i16 period_start:t period_end:t forecast_value:d9.2? "
        "actual_value:d9.2? intensity_index:s? last_collected_at:t",
        "source_id period_start period_end", "period_start",
    ),
    "generation_mix": (
        "generation_id:i64 source_id:i16 fuel_id:i16 period_start:t period_end:t "
        "percentage:d5.2? last_collected_at:t",
        "source_id fuel_id period_start period_end", "period_start",
    ),
    "weather_hourly": (
        "weather_id:i64 source_id:i16 location_id:i16 valid_at:t wind_speed_80m:d8.2? "
        "wind_direction_80m:d6.2? wind_speed_180m:d8.2? wind_direction_180m:d6.2? "
        "sunshine_duration_seconds:d8.2? last_collected_at:t",
        "source_id location_id valid_at", "valid_at",
    ),
}


def columns(name):
    return [tuple(c.split(":")) for c in SPECS[name][0].split()]


def load_json(text):
    return json.loads(text, parse_float=Decimal)


def timestamp(value):
    if isinstance(value, str):
        value = datetime.fromisoformat(value)
    if not isinstance(value, datetime) or value.utcoffset() is None:
        raise ValueError("Offset-aware timestamp required")
    return value.astimezone(timezone.utc)


def typed(kind, value):
    if value is None:
        if kind.endswith("?"):
            return None
        raise ValueError("Unexpected NULL in required column")
    kind = kind.rstrip("?")
    if kind == "t":
        return timestamp(value)
    if kind == "s" and isinstance(value, str):
        return value
    if kind in {"i16", "i64"} and type(value) is int:
        bits = int(kind[1:])
        if -(2 ** (bits - 1)) <= value < 2 ** (bits - 1):
            return value
    if kind.startswith("d") and isinstance(value, (int, Decimal)) and not isinstance(value, bool):
        precision, scale = map(int, kind[1:].split("."))
        number = Decimal(value)
        scaled = number.quantize(Decimal(1).scaleb(-scale))
        if number.is_finite() and scaled == number and abs(scaled) < 10 ** (precision - scale):
            return scaled
    raise ValueError(f"Invalid value for column type {kind}")


def normalize(data):
    if set(data) != set(SPECS):
        raise ValueError("Unexpected dataset inventory")
    if sum(len(rows) for rows in data.values()) > MAX_ROWS:
        raise ValueError("Snapshot row cap exceeded")
    out = {}
    for name, (_, key, date_col) in SPECS.items():
        spec = columns(name)
        fields = {col for col, _ in spec}
        rows = []
        for raw in data[name]:
            if set(raw) != fields:
                raise ValueError(f"{name}: projection shape differs")
            row = {col: typed(kind, raw[col]) for col, kind in spec}
            if date_col and not timestamp(START) <= row[date_col] < timestamp(END):
                raise ValueError(f"{name}: valid time out of scope")
            if "period_end" in row and row["period_end"] <= row["period_start"]:
                raise ValueError(f"{name}: invalid interval")
            rows.append(row)
        ids = {row[spec[0][0]] for row in rows}
        keys = [tuple(row[k] for k in key.split()) for row in rows]
        if not rows or len(ids) != len(rows) or len(set(keys)) != len(rows):
            raise ValueError(f"{name}: empty dataset or duplicate identifier/business key")
        out[name] = [row for _, row in sorted(zip(keys, rows), key=lambda pair: pair[0])]
    for name, field in (("data_sources", "source_name"), ("locations", "city"), ("fuel_types", "fuel_code")):
        if len({row[field] for row in out[name]}) != len(out[name]):
            raise ValueError(f"{name}: duplicate natural lookup key")
    for field, lookup, facts in (
        ("source_id", "data_sources", ("carbon_intensity", "generation_mix", "weather_hourly")),
        ("fuel_id", "fuel_types", ("generation_mix",)),
        ("location_id", "locations", ("weather_hourly",)),
    ):
        valid = {row[field] for row in out[lookup]}
        if any(row[field] not in valid for fact in facts for row in out[fact]):
            raise ValueError(f"{field}: missing lookup")
    return out


def independent_rows(data):
    """Convert the separately authored PostgreSQL array projection by schema order."""
    if set(data) != set(SPECS):
        raise ValueError("Independent dataset inventory differs")
    for name, rows in data.items():
        fields = [col for col, _ in columns(name)]
        if any(not isinstance(row, list) or len(row) != len(fields) for row in rows):
            raise ValueError(f"{name}: independent projection shape differs")
    return normalize({
        name: [dict(zip([col for col, _ in columns(name)], row)) for row in rows]
        for name, rows in data.items()
    })


def stringify(value):
    if isinstance(value, datetime):
        return value.isoformat(timespec="microseconds").replace("+00:00", "Z")
    if isinstance(value, Decimal):
        return format(value, "f")
    raise TypeError(type(value).__name__)


def canonical(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"), default=stringify).encode()


def digest(value):
    return hashlib.sha256(canonical(value)).hexdigest()
