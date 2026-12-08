"""Independent reference calculations. Inputs are typed factual rows, never owner SQL results."""

from collections import defaultdict
from datetime import datetime, timedelta, timezone
from decimal import Decimal, ROUND_HALF_UP

UTC = timezone.utc
HOUR = timedelta(hours=1)
HALF = HOUR / 2
FUELS = frozenset(("biomass", "coal", "imports", "gas", "nuclear", "other", "hydro", "solar", "wind"))
CITIES = ("London", "Manchester", "Edinburgh")
J02_START = datetime(2026, 12, 3, 11, tzinfo=UTC)
J02_KEYS = tuple(J02_START + i * HALF for i in range(4))


def keyed(rows, key):
    result = {}
    for row in rows:
        identity = key(row)
        if identity in result:
            raise ValueError("non-unique factual key")
        result[identity] = row
    return result


def grid(start, end):
    if (start.utcoffset() != timedelta(0) or end.utcoffset() != timedelta(0)
            or start != start.replace(minute=0, second=0, microsecond=0)
            or end != end.replace(minute=0, second=0, microsecond=0) or end <= start):
        raise ValueError("ordered UTC hour bounds required")
    return tuple(start + i * HOUR for i in range((end - start) // HOUR))


def coverage(values):
    count, total = sum(value is not None for value in values), len(values)
    return {"usable": count, "expected": total, "pct": Decimal(100) * count / total if total else None}


def carbon_hours(rows, hours):
    rows = tuple(rows)
    facts = keyed(rows, lambda row: (row["period_start"], row["period_end"]))
    halfhours = {}
    for hour in hours:
        exact = {(hour, hour + HALF), (hour + HALF, hour + HOUR)}
        unexpected = any(
            (row["period_start"], row["period_end"]) not in exact
            and row["period_start"] < hour + HOUR and row["period_end"] > hour
            for row in rows
        )
        halfhours[hour] = [facts.get((start, end), {}) if not unexpected else {}
                           for start, end in sorted(exact)]

    def mean(hour, column):
        values = [row.get(column) for row in halfhours[hour]]
        return sum(values) / Decimal(2) if all(value is not None for value in values) else None

    return {hour: {field: mean(hour, f"{field}_value") for field in ("forecast", "actual")} for hour in hours}


def moving_actual(hours, carbon):
    result = {}
    for time in hours:
        values = [carbon[time - offset * HOUR]["actual"] for offset in (2, 1, 0)]
        usable = sum(value is not None for value in values)
        result[time] = {"complete_hours": usable, "mean": sum(values) / Decimal(3) if usable == 3 else None}
    return result


def generation_hours(rows, hours):
    result = {}
    for hour in hours:
        high = hour + HOUR
        segments = defaultdict(list)
        for row in rows:
            first, last = max(hour, row["period_start"]), min(high, row["period_end"])
            if first < last:
                segments[row["fuel"]].append((first, last, row["percentage"]))
        weights = {}
        for fuel, values in segments.items():
            cursor, weighted = hour, Decimal(0)
            for first, last, pct in sorted(values, key=lambda row: (row[0], row[1])):
                if first != cursor or pct is None:
                    break
                duration = last - first
                seconds = Decimal(duration.days * 86400 + duration.seconds) + Decimal(duration.microseconds) / 1000000
                weighted += Decimal(pct) * seconds
                cursor = last
            else:
                if cursor == high:
                    weights[fuel] = weighted
        complete = weights.keys() == FUELS and segments.keys() == FUELS
        warning = abs(sum(weights.values()) - Decimal(360000)) > 3600 if complete else None
        result[hour] = {
            "shares": {fuel: weights[fuel] / 3600 if complete else None for fuel in sorted(FUELS)},
            "complete": complete, "warning": warning,
        }
    return result


def carbon_wind_context(hours, carbon, generation):
    """Compare the two independent Carbon branches against fixed national Wind."""
    output = {}
    for hour in hours:
        wind = generation[hour]["shares"]["wind"]
        output[hour] = {
            "wind_share_pct": wind,
            "paired_actual_gco2_kwh": carbon[hour]["actual"] if wind is not None else None,
            "paired_latest_forecast_gco2_kwh": carbon[hour]["forecast"] if wind is not None else None,
        }
    return {
        "rows": output, "actual": coverage([row["paired_actual_gco2_kwh"] for row in output.values()]),
        "forecast": coverage([row["paired_latest_forecast_gco2_kwh"] for row in output.values()]),
    }


def weather_hours(rows, hours, cities=CITIES):
    facts = keyed(rows, lambda row: (row["city"], row["valid_at"]))
    output = {}
    for city in cities:
        for hour in hours:
            current = facts.get((city, hour), {})
            following = facts.get((city, hour + HOUR), {})
            output[city, hour] = {
                "wind80": current.get("wind_speed_80m"),
                "wind180": current.get("wind_speed_180m"),
                "direction80": current.get("wind_direction_80m"),
                "direction180": current.get("wind_direction_180m"),
                "sunshine": following.get("sunshine_duration_seconds"),
            }
    return output


def pairs(generation, weather):
    columns = {"wind80": "wind", "wind180": "wind", "sunshine": "solar"}
    result = {column: [] for column in columns}
    for (city, hour), values in weather.items():
        for field, fuel in columns.items():
            share = generation[hour]["shares"][fuel]
            if share is not None and values[field] is not None:
                result[field].append((city, hour, share, values[field]))
    return result


def j02(rows, snapshots):
    facts = keyed(rows, lambda row: (row["period_start"], row["period_end"]))
    by_fact = defaultdict(list)
    for snapshot in snapshots:
        if snapshot["collected_at"] < J02_START:
            by_fact[snapshot["intensity_id"]].append(snapshot)
    cohort = {}
    for hour in J02_KEYS:
        fact = facts.get((hour, hour + HALF), {})
        selection = max(by_fact[fact.get("intensity_id")],
                        key=lambda row: (row["collected_at"], row["snapshot_id"]), default={})
        cohort[hour] = selection.get("forecast_value"), fact.get("actual_value")
    return cohort


def accuracy(cohort):
    errors = [forecast - actual for forecast, actual in cohort.values() if forecast is not None and actual is not None]
    n = len(errors)
    scale = Decimal("0.000000000001")
    return {
        "pairs": n,
        "mae": (sum(map(abs, errors)) / n).quantize(scale, rounding=ROUND_HALF_UP) if n else None,
        "bias": (sum(errors) / n).quantize(scale, rounding=ROUND_HALF_UP) if n else None,
    }
