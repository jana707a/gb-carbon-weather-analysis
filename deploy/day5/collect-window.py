"""Dispatch guard for the approved 2026-12-03 Day 5 collection only."""

import json
import os
import re
import sys
import tempfile
import time
from collections import Counter
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import urlsplit


CUTOVER = datetime(2026, 12, 3, 8, tzinfo=timezone.utc)
START = CUTOVER + timedelta(minutes=10)
END = CUTOVER + timedelta(hours=5, minutes=20)
SLOT_GRACE = timedelta(seconds=30)
CYCLE_LIMIT = timedelta(minutes=5)
MAX_BYTES = 131072
SITES = {
    "London": (51.51147, -0.13078),
    "Manchester": (53.48080, -2.24260),
    "Edinburgh": (55.95330, -3.18830),
}
CAPS = {"carbon": 12, "generation": 10, **dict.fromkeys(SITES, 12)}


class StopWindow(Exception):
    """A dispatch cannot be safely admitted."""


def utc(value):
    return value.strftime("%Y-%m-%dT%H:%M:%SZ")


def clock():
    return datetime.now(timezone.utc)


def slot_at(now):
    for index in range(6):
        start = START + timedelta(hours=index)
        if start <= now < start + SLOT_GRACE:
            return index, start
    raise StopWindow("outside the six scheduled admission slots")


def durable_json(path, value):
    with path.open("x", encoding="utf-8") as file:
        json.dump(value, file, separators=(",", ":"))
        file.write("\n")
        file.flush()
        os.fsync(file.fileno())


def ledger_rows(state):
    path = state / "attempts.jsonl"
    if not path.exists():
        return []
    if path.stat().st_size > MAX_BYTES:
        raise StopWindow("unexpected attempt ledger size")
    raw = path.read_text(encoding="utf-8")
    if raw and not raw.endswith("\n"):
        raise StopWindow("incomplete attempt ledger record")
    rows = [json.loads(line) for line in raw.splitlines()]
    held = set()
    closed = set()
    for row in rows:
        key = tuple(row["attempt"])
        if len(key) != 3 or key[1] not in CAPS or row["event"] not in {"reserved", "response", "transport_error"}:
            raise StopWindow("invalid attempt ledger record")
        if row["event"] == "reserved":
            if key in held:
                raise StopWindow("duplicated attempt reservation")
            held.add(key)
        else:
            if key not in held or key in closed:
                raise StopWindow("unexpected attempt completion")
            closed.add(key)
    if held != closed:
        raise StopWindow("a prior HTTP dispatch is uncertain")
    return rows


def append_event(state, event):
    with (state / "attempts.jsonl").open("a", encoding="utf-8") as file:
        file.write(json.dumps(event, separators=(",", ":")) + "\n")
        file.flush()
        os.fsync(file.fileno())


def route(url, kwargs, slot_hour):
    parts = urlsplit(url)
    if parts.scheme != "https" or parts.query or parts.fragment or kwargs.get("allow_redirects") is not False:
        raise StopWindow("unexpected HTTP dispatch settings")
    anchor = slot_hour.replace(minute=0)
    if parts.netloc == "api.carbonintensity.org.uk":
        if parts.path == f"/intensity/{anchor:%Y-%m-%dT%H:%MZ}/fw48h":
            return "carbon"
        start = max(CUTOVER, anchor - timedelta(hours=3))
        if start < anchor and parts.path == f"/generation/{start:%Y-%m-%dT%H:%MZ}/{anchor:%Y-%m-%dT%H:%MZ}":
            return "generation"
    if parts.netloc == "api.open-meteo.com" and parts.path == "/v1/forecast":
        params = kwargs.get("params", {})
        expected = {
            "hourly": "wind_speed_80m,wind_direction_80m,wind_speed_180m,wind_direction_180m,sunshine_duration",
            "forecast_hours": 48,
            "timezone": "UTC",
            "wind_speed_unit": "kmh",
            "timeformat": "iso8601",
        }
        if set(params) != set(expected) | {"latitude", "longitude"} or any(params[k] != v for k, v in expected.items()):
            raise StopWindow("unexpected Weather request parameters")
        for city, coordinates in SITES.items():
            if (params["latitude"], params["longitude"]) == coordinates:
                return city
    raise StopWindow("unexpected provider, route, or site")


def verify_admission(state, index):
    if (state / "STOP").exists() or (state / "HALTED").exists():
        raise StopWindow("stop requested or window already halted")
    for previous in range(index):
        accepted = json.loads((state / f"slot-{previous + 1}.accepted.json").read_text(encoding="utf-8-sig"))
        if accepted.get("slot") != previous + 1 or accepted.get("gate") != "passed":
            raise StopWindow("previous slot lacks committed readback")
    ledger_rows(state)


def guarded_get(state, index, start, original_get, stop_error, now=clock, monotonic=time.monotonic):
    until = min(start + CYCLE_LIMIT, END)
    monotonic_until = monotonic() + max(0, (until - now()).total_seconds())

    def get(url, **kwargs):
        try:
            current = now()
            if not start <= current < until or monotonic() >= monotonic_until:
                raise StopWindow("cycle dispatch deadline reached")
            if (state / "HALTED").exists():
                raise StopWindow("cycle halted")
            category = route(url, kwargs, start)
            rows = ledger_rows(state)
            counts = Counter(row["attempt"][1] for row in rows if row["event"] == "reserved")
            in_slot = [row for row in rows if row["event"] == "reserved" and row["attempt"][0] == index + 1]
            used = sum(row["attempt"][1] == category for row in in_slot)
            if used >= 2 or counts[category] >= CAPS[category] or counts.total() >= 58:
                raise StopWindow("HTTP attempt limit reached")
            if len(in_slot) >= (8 if index == 0 else 10):
                raise StopWindow("slot attempt limit reached")
            key = [index + 1, category, used + 1]
            append_event(state, {"event": "reserved", "attempt": key, "utc": utc(current)})
            if now() >= until or monotonic() >= monotonic_until:
                raise StopWindow("deadline crossed after reservation; charged conservatively")
        except (StopWindow, OSError, ValueError, TypeError, KeyError) as error:
            if not (state / "HALTED").exists():
                durable_json(state / "HALTED", {"reason": type(error).__name__})
            raise stop_error("Day 5 HTTP dispatch blocked", deferred=True) from None
        try:
            response = original_get(url, **kwargs)
        except Exception:
            append_event(state, {"event": "transport_error", "attempt": key, "utc": utc(now())})
            raise
        append_event(state, {"event": "response", "attempt": key, "utc": utc(now()), "status": response.status_code})
        if response.status_code in {403, 429} or response.headers.get("Retry-After"):
            durable_json(state / "HALTED", {"reason": "provider_limit_or_retry_after", "status": response.status_code})
        return response

    return get


def main():
    if sys.argv[1:] == ["--self-test"]:
        self_test()
        return
    import requests
    from fetch_retry import FetchFailure

    state = Path("/i03-state")
    index, start = slot_at(clock())
    verify_admission(state, index)
    durable_json(state / f"slot-{index + 1}.claimed.json", {"slot": index + 1, "start_utc": utc(start)})
    password = Path("/run/i03-password").read_text(encoding="ascii")
    if not re.fullmatch(r"D5a![A-Za-z0-9+/]{43}=", password):
        raise StopWindow("invalid private collector credential format")
    if os.environ.get("GENERATION_HISTORY_FROM_UTC") != utc(CUTOVER):
        raise StopWindow("invalid Generation cutover")
    os.environ["PGPASSWORD"] = password
    for name in ("HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY", "http_proxy", "https_proxy", "all_proxy"):
        os.environ.pop(name, None)
    requests.get = guarded_get(state, index, start, requests.get, FetchFailure)
    import ingest_data

    ingest_data.run_live_pipeline()


def self_test():
    """Use a fake sender only. There is no database or network use in this mode."""
    class Blocked(Exception):
        def __init__(self, message, deferred=False):
            super().__init__(message)

    class Response:
        status_code = 200
        headers = {}

    def request(category, start):
        anchor = start.replace(minute=0)
        if category == "carbon":
            return f"https://api.carbonintensity.org.uk/intensity/{anchor:%Y-%m-%dT%H:%MZ}/fw48h", {}
        if category == "generation":
            lower = max(CUTOVER, anchor - timedelta(hours=3))
            return f"https://api.carbonintensity.org.uk/generation/{lower:%Y-%m-%dT%H:%MZ}/{anchor:%Y-%m-%dT%H:%MZ}", {}
        latitude, longitude = SITES[category]
        return "https://api.open-meteo.com/v1/forecast", {"params": {
            "latitude": latitude, "longitude": longitude, "forecast_hours": 48,
            "timezone": "UTC", "wind_speed_unit": "kmh", "timeformat": "iso8601",
            "hourly": "wind_speed_80m,wind_direction_80m,wind_speed_180m,wind_direction_180m,sunshine_duration",
        }}

    def must_fail(action, errors):
        try:
            action()
        except errors:
            return
        raise AssertionError("expected a fail-closed admission")

    assert slot_at(START) == (0, START)
    for value in (START - timedelta(seconds=1), START + SLOT_GRACE, END):
        must_fail(lambda: slot_at(value), StopWindow)
    assert slot_at(START + timedelta(hours=5))[0] == 5
    for category in CAPS:
        with tempfile.TemporaryDirectory() as tmp:
            state = Path(tmp)
            index = 1 if category == "generation" else 0
            start = START + timedelta(hours=index)
            url, params = request(category, start)
            attempts = []
            get = guarded_get(state, index, start, lambda *a, **k: attempts.append(1) or Response(),
                              Blocked, now=lambda: start, monotonic=lambda: 0)
            for _ in range(2):
                get(url, allow_redirects=False, **params)
            must_fail(lambda: get(url, allow_redirects=False, **params), Blocked)
            assert len(attempts) == 2
    with tempfile.TemporaryDirectory() as tmp:
        state = Path(tmp)
        for index in range(6):
            start = START + timedelta(hours=index)
            get = guarded_get(state, index, start, lambda *a, **k: Response(),
                              Blocked, now=lambda: start, monotonic=lambda: 0)
            for category in CAPS:
                if index == 0 and category == "generation":
                    continue
                url, params = request(category, start)
                for _ in range(2):
                    get(url, allow_redirects=False, **params)
        counts = Counter(row["attempt"][1] for row in ledger_rows(state) if row["event"] == "reserved")
        assert counts == CAPS and counts.total() == 58
    with tempfile.TemporaryDirectory() as tmp:
        state = Path(tmp)
        marks = [START, START, START + CYCLE_LIMIT]
        get = guarded_get(state, 0, START, lambda *a, **k: (_ for _ in ()).throw(AssertionError("outbound")),
                          Blocked, now=lambda: marks.pop(0), monotonic=lambda: 0)
        url, params = request("carbon", START)
        must_fail(lambda: get(url, allow_redirects=False, **params), Blocked)
        must_fail(lambda: ledger_rows(state), StopWindow)
    with tempfile.TemporaryDirectory() as tmp:
        state = Path(tmp)
        attempts = []
        reply = Response()
        reply.status_code = 429
        get = guarded_get(state, 0, START, lambda *a, **k: attempts.append(1) or reply,
                          Blocked, now=lambda: START, monotonic=lambda: 0)
        url, params = request("carbon", START)
        get(url, allow_redirects=False, **params)
        must_fail(lambda: get(url, allow_redirects=False, **params), Blocked)
        assert len(attempts) == 1
    with tempfile.TemporaryDirectory() as tmp:
        state = Path(tmp)
        path = state / "slot-1.claimed.json"
        durable_json(path, {"slot": 1})
        must_fail(lambda: durable_json(path, {"slot": 1}), FileExistsError)
        must_fail(lambda: verify_admission(state, 1), FileNotFoundError)
        append_event(state, {"event": "reserved", "attempt": [1, "carbon", 1]})
        must_fail(lambda: ledger_rows(state), StopWindow)
        must_fail(lambda: route("https://api.carbonintensity.org.uk/generation/2026-12-03T07:00Z/2026-12-03T08:00Z",
                                {"allow_redirects": False}, START), StopWindow)
    print("Day 5 orchestration self-test passed with synthetic dispatches only.")


if __name__ == "__main__":
    main()
