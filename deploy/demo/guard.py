"""Deterministic admission and provider accounting for the separately approved demo."""

import hashlib
import json
import os
import re
import time
from collections import Counter
from dataclasses import dataclass
from decimal import Decimal
from datetime import datetime, timedelta, timezone
from urllib.parse import urlsplit
from uuid import UUID

UTC = timezone.utc
HOUR = timedelta(hours=1)
SITES = {
    "London": (51.51147, -0.13078),
    "Manchester": (53.48080, -2.24260),
    "Edinburgh": (55.95330, -3.18830),
}
CATEGORIES = {"carbon", "generation", *SITES}
LIMITS = {1: 8, 2: 18}
MAX_LEDGER_BYTES = 32768
MAX_READBACK_BYTES = 262144
RETRYABLE_STATUSES = {None, 408, 500, 502, 503, 504}


class Refused(RuntimeError):
    """The isolated demo did not meet a required safety condition."""


def utc(value):
    return value.isoformat(timespec="seconds").replace("+00:00", "Z")


def instant(value):
    if not isinstance(value, str) or not re.fullmatch(
        r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}Z", value
    ):
        raise Refused("expected a canonical UTC timestamp")
    try:
        return datetime.fromisoformat(value)
    except ValueError as exc:
        raise Refused("invalid Gregorian UTC timestamp") from exc


def evidence_time(value, field):
    """Parse UTC JSON timestamps at the precision produced by Python or PostgreSQL."""
    if not isinstance(value, str) or not re.fullmatch(
        r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}(?:\.[0-9]{1,6})?(?:Z|\+00:00)", value
    ):
        raise Refused(f"invalid UTC timestamp: {field}")
    try:
        return datetime.fromisoformat(value)
    except ValueError as exc:
        raise Refused(f"invalid Gregorian UTC timestamp: {field}") from exc


def timestamp(value):
    return value.isoformat(timespec="microseconds").replace("+00:00", "Z")


def is_sha(value):
    return isinstance(value, str) and re.fullmatch(r"[a-f0-9]{64}", value) is not None


def sha(data):
    return hashlib.sha256(data).hexdigest()


def uuid(value):
    try:
        if not isinstance(value, str) or str(UUID(value)) != value or UUID(value).int == 0:
            raise ValueError
    except ValueError as exc:
        raise Refused("expected a canonical nonzero deployment UUID") from exc
    return value


def unique_object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise Refused("duplicate JSON property")
        result[key] = value
    return result


def invalid_constant(_):
    raise Refused("nonstandard JSON numeric constant")


def read_document(path, limit=MAX_LEDGER_BYTES):
    with path.open("rb") as source:
        raw = source.read(limit + 1)
    if not raw or len(raw) > limit:
        raise Refused("unexpected evidence size")
    return json.loads(raw.decode("utf-8"), object_pairs_hook=unique_object,
                      parse_float=Decimal, parse_constant=invalid_constant), sha(raw)


def read_json(path):
    return read_document(path)[0]


def durable_json(path, value):
    with path.open("x", encoding="utf-8", newline="\n") as target:
        json.dump(value, target, sort_keys=True, separators=(",", ":"), allow_nan=False)
        target.write("\n")
        target.flush()
        os.fsync(target.fileno())


@dataclass(frozen=True)
class Profile:
    digest: str
    deployment: str
    project: str
    first_hour: datetime
    slots: int
    end: datetime

    @classmethod
    def load(cls, path, expected_sha):
        with path.open("rb") as source:
            raw = source.read(4097)
        if len(raw) > 4096 or sha(raw) != expected_sha:
            raise Refused("profile size or SHA-256 did not match the approved profile")
        data = json.loads(raw.decode("utf-8"), object_pairs_hook=unique_object)
        if set(data) != {
            "project", "deployment_id", "protected_deployment_ids",
            "first_hour_utc", "slots", "end_utc", "history_enabled",
        }:
            raise Refused("unexpected demo profile fields")
        project = data["project"]
        if not isinstance(project, str) or not re.fullmatch(r"gbcw-demo-[a-z0-9]{3,24}", project):
            raise Refused("demo project must have its isolated name")
        deployment = uuid(data["deployment_id"])
        protected = data["protected_deployment_ids"]
        if not isinstance(protected, list) or len(set(map(uuid, protected))) < 3:
            raise Refused("identify the protected deployments before approving the demo")
        if deployment in protected or data["history_enabled"] is not False:
            raise Refused("protected deployment or enabled history")
        first = instant(data["first_hour_utc"])
        if first != first.replace(minute=0, second=0, microsecond=0):
            raise Refused("cutover must be on the first UTC hour boundary")
        slots = data["slots"]
        if type(slots) is not int or slots not in LIMITS:
            raise Refused("only the one-slot fallback or two consecutive slots are supported")
        end = instant(data["end_utc"])
        final_hour = first + (slots - 1) * HOUR
        if first.year != 2026 or final_hour.year != 2026:
            raise Refused("profile is outside the frozen dashboard Date horizon")
        if not final_hour + timedelta(minutes=13) < end <= final_hour + timedelta(minutes=15):
            raise Refused("expiry must follow the last admission window and end by H+15")
        return cls(expected_sha, deployment, project, first, slots, end)

    def admit(self, now):
        if now.utcoffset() != timedelta(0):
            raise Refused("admission clock must be UTC")
        for index in range(self.slots):
            hour = self.first_hour + index * HOUR
            if hour + timedelta(minutes=10) <= now < min(self.end, hour + timedelta(minutes=13)):
                return index + 1, hour, min(self.end, hour + timedelta(minutes=15), now + timedelta(minutes=5))
        raise Refused("outside the approved slot admission window")

    def generation_bounds(self, slot):
        if slot == 1:
            return None
        if slot == 2 and self.slots == 2:
            return self.first_hour, self.first_hour + HOUR
        raise Refused("invalid slot")


def request_category(profile, slot, hour, url, options):
    if set(options) - {"allow_redirects", "params", "timeout", "headers"}:
        raise Refused("unexpected HTTP request option")
    headers = options.get("headers", {})
    if set(headers) - {"Accept", "User-Agent"}:
        raise Refused("unexpected HTTP request header")
    parts = urlsplit(url)
    if parts.scheme != "https" or parts.query or parts.fragment or options.get("allow_redirects") is not False:
        raise Refused("unexpected HTTP transport options")
    formatted = hour.strftime("%Y-%m-%dT%H:%MZ")
    if parts.netloc == "api.carbonintensity.org.uk" and not options.get("params"):
        if parts.path == f"/intensity/{formatted}/fw48h":
            return "carbon"
        bounds = profile.generation_bounds(slot)
        if bounds is not None:
            lower, upper = (value.strftime("%Y-%m-%dT%H:%MZ") for value in bounds)
            if parts.path == f"/generation/{lower}/{upper}":
                return "generation"
    if parts.netloc == "api.open-meteo.com" and parts.path == "/v1/forecast":
        params = options.get("params", {})
        weather = {
            "hourly": "wind_speed_80m,wind_direction_80m,wind_speed_180m,wind_direction_180m,sunshine_duration",
            "forecast_hours": 48, "timezone": "UTC", "wind_speed_unit": "kmh", "timeformat": "iso8601",
        }
        if set(params) == set(weather) | {"latitude", "longitude"} and all(
            params[key] == value for key, value in weather.items()
        ):
            location = (params["latitude"], params["longitude"])
            for city, coordinates in SITES.items():
                if location == coordinates:
                    return city
    raise Refused("unexpected provider, route or Weather location")


@dataclass(frozen=True)
class Attempt:
    url: str
    reserved: datetime
    completed: datetime
    status: int | None
    response_sha256: str | None
    throttled: bool


class AttemptLedger:
    def __init__(self, directory, profile):
        self.directory = directory
        self.profile = profile
        self.path = directory / "attempts.jsonl"
        self._observed_digest = None

    def check_stop(self):
        if (self.directory / "STOP").exists() or (self.directory / "HALTED.json").exists():
            raise Refused("stop requested or prior check halted the profile")

    def snapshot(self):
        try:
            with self.path.open("rb") as source:
                raw = source.read(MAX_LEDGER_BYTES + 1)
        except FileNotFoundError:
            raw = b""
        if len(raw) > MAX_LEDGER_BYTES:
            raise Refused("attempt evidence exceeds its fixed size bound")
        if self._observed_digest is not None and self._observed_digest != sha(raw):
            raise Refused("attempt ledger was lost or changed between dispatches")
        return raw

    def append(self, entry):
        raw = self.snapshot()
        payload = (json.dumps(entry, separators=(",", ":"), allow_nan=False) + "\n").encode("utf-8")
        if len(raw) + len(payload) > MAX_LEDGER_BYTES:
            raise Refused("attempt evidence exceeds its fixed size bound")
        with self.path.open("ab") as target:
            target.write(payload)
            target.flush()
            os.fsync(target.fileno())
        self._observed_digest = sha(raw + payload)

    def read_evidence(self):
        complete, _, digest = self.parse_evidence(self.snapshot())
        return complete, digest

    def parse_evidence(self, raw, *, allow_pending=False):
        if not raw:
            return {}, {}, sha(raw)
        if not raw.endswith(b"\n"):
            raise Refused("incomplete attempt evidence")
        pending = {}
        complete = {}
        previous_time = None
        last_slot = 0
        for line in raw.decode("utf-8").splitlines():
            row = json.loads(line, object_pairs_hook=unique_object)
            key = tuple(row["key"])
            if len(key) != 3:
                raise Refused("invalid attempt key")
            slot, category, attempt = key
            if type(slot) is not int or not 1 <= slot <= self.profile.slots or category not in CATEGORIES:
                raise Refused("invalid attempt slot or endpoint")
            if type(attempt) is not int or attempt not in (1, 2) or (slot == 1 and category == "generation"):
                raise Refused("invalid attempt number or first-slot Generation")
            at = evidence_time(row["utc"], "ledger event")
            if (previous_time is not None and at < previous_time) or slot < last_slot:
                raise Refused("attempt evidence is out of chronological order")
            previous_time, last_slot = at, slot
            if row["event"] == "reserved":
                if pending or key in complete:
                    raise Refused("duplicate or overlapping reservation")
                if attempt == 2:
                    first = complete.get((slot, category, 1))
                    if first is None or first.status not in RETRYABLE_STATUSES or first.throttled:
                        raise Refused("out-of-order or prohibited retry")
                if any(result.throttled for result in complete.values()):
                    raise Refused("dispatch recorded after provider throttling")
                pending[key] = (row["url"], at)
            elif row["event"] in ("response", "transport_error") and key in pending:
                url, reserved = pending.pop(key)
                status, digest = row.get("status"), row.get("response_sha256")
                throttled = row.get("throttled", False)
                if row["event"] == "response":
                    if (type(status) is not int or not 100 <= status < 600 or not is_sha(digest)
                            or type(throttled) is not bool or (status in (403, 429) and not throttled)):
                        raise Refused("invalid HTTP completion evidence")
                elif status is not None or digest is not None or throttled is not False:
                    raise Refused("unexpected transport-error response evidence")
                complete[key] = Attempt(url, reserved, at, status, digest, throttled)
            else:
                raise Refused("completion without a unique prior reservation")
        if pending and not allow_pending:
            raise Refused("uncertain dispatch was charged and requires reconciliation")
        counts = Counter(key[0] for key in (*complete, *pending))
        if sum(counts.values()) > LIMITS[self.profile.slots] or counts[1] > 8 or counts[2] > 10:
            raise Refused("retained ledger exceeded the approved attempt budget")
        return complete, pending, sha(raw)

    def read(self):
        attempts, _ = self.read_evidence()
        return {key: value.status for key, value in attempts.items()}

    def claim(self, slot, now, hour, deadline):
        self.check_stop()
        if self.profile.admit(now) != (slot, hour, deadline):
            raise Refused("claim did not match the currently authorized admission")
        complete, digest = self.read_evidence()
        if any(key[0] >= slot for key in complete):
            raise Refused("current or future slot already has attempts")
        if slot == 2:
            verify_prior(self.directory, self.profile, complete, digest)
        durable_json(self.directory / f"slot-{slot}.claim.json", {
            "slot": slot, "profile_sha256": self.profile.digest, "trigger_utc": timestamp(now),
            "hour_utc": utc(hour), "dispatch_deadline_utc": timestamp(deadline),
        })
        self._observed_digest = digest

    def reserve(self, slot, category, now, url, *, before_append=None):
        self.check_stop()
        rows, _ = self.read_evidence()
        if any(key[0] > slot or attempt.throttled for key, attempt in rows.items()):
            raise Refused("later-slot evidence or a prior provider stop exists")
        if sum(key[0] == slot for key in rows) >= (8 if slot == 1 else 10) or len(rows) >= LIMITS[self.profile.slots]:
            raise Refused("attempt budget exhausted")
        prior = [key for key in rows if key[:2] == (slot, category)]
        if len(prior) == 2 or (prior and rows[prior[0]].status not in RETRYABLE_STATUSES):
            raise Refused("duplicate logical request or unsupported retry")
        key = (slot, category, len(prior) + 1)
        reservation = {"event": "reserved", "key": key, "utc": timestamp(now), "url": url}
        if before_append is not None:
            before_append(reservation)
        self.append(reservation)
        return key


def claim_bounds(profile, slot, claim):
    trigger = evidence_time(claim["trigger_utc"], "claim trigger")
    deadline = evidence_time(claim["dispatch_deadline_utc"], "claim deadline")
    admitted, hour, limit = profile.admit(trigger)
    if ((claim["profile_sha256"], claim["slot"], claim["hour_utc"], admitted, limit)
            != (profile.digest, slot, utc(hour), slot, deadline)):
        raise Refused("retained claim does not match the approved slot")
    return trigger, hour, deadline


def verify_prior(directory, profile, attempts, digest):
    claim, claim_sha = read_document(directory / "slot-1.claim.json")
    returned, returned_sha = read_document(directory / "slot-1.returned.json")
    gate = read_json(directory / "slot-1.accepted.json")
    trigger, _, _ = claim_bounds(profile, 1, claim)
    if ((returned["profile_sha256"], returned["slot"], returned["commit_confirmed"])
            != (profile.digest, 1, False)
            or evidence_time(returned["returned_utc"], "prior return") < trigger):
        raise Refused("previous slot return does not match its claim")
    if (gate.get("profile_sha256"), gate.get("deployment_id"), gate.get("slot"), gate.get("hour_utc"),
            gate.get("cycle_closed"), gate.get("latch_clear"),
            gate.get("carbon"), gate.get("generation"), gate.get("weather"),
            gate.get("attempts_sha256"), gate.get("claim_sha256"), gate.get("returned_sha256")) != (
            profile.digest, profile.deployment, 1, utc(profile.first_hour), True, True,
            "success", "not_due", "success", digest, claim_sha, returned_sha):
        raise Refused("previous slot lacks a reconciled committed readback")
    _, readback_sha = read_document(directory / "slot-1.readback.json", MAX_READBACK_BYTES)
    if readback_sha != gate.get("readback_sha256"):
        raise Refused("previous readback evidence identity did not match")
    successful_routes = {key[1] for key, result in attempts.items() if key[0] == 1 and result.status == 200}
    if successful_routes != {"carbon", *SITES} or any(key[0] != 1 or result.throttled
                                                       for key, result in attempts.items()):
        raise Refused("first-slot request accounting does not reconcile")


class DispatchStopped(Refused):
    """Evidence for a refused or incomplete provider dispatch."""

    def __init__(self, reason, phase, *, key=None, observation=None):
        super().__init__(reason)
        self.phase = phase
        self.key = key
        self.observation = observation


def bounded_get(ledger, slot, hour, deadline, send, clock, monotonic=time.monotonic,
                *, bind_attempt=None):
    claim = read_json(ledger.directory / f"slot-{slot}.claim.json")
    trigger, claimed_hour, claimed_deadline = claim_bounds(ledger.profile, slot, claim)
    if (hour, deadline) != (claimed_hour, claimed_deadline):
        raise Refused("transport does not match its slot claim")
    monotonic_deadline = monotonic() + max(0, (deadline - clock()).total_seconds())

    def get(url, **options):
        phase = "not_dispatched"
        key = None
        observation = None

        def before_append(reservation):
            nonlocal phase, key
            if bind_attempt is not None:
                phase = "identity_unverified"
                binding = bind_attempt(tuple(reservation["key"]))
                reservation["db"] = binding
            key = tuple(reservation["key"])
            phase = "reservation_unresolved"

        try:
            now = clock()
            if now < trigger or now >= deadline or monotonic() >= monotonic_deadline:
                raise Refused("dispatch deadline reached")
            category = request_category(ledger.profile, slot, hour, url, options)
            ledger.reserve(slot, category, now, url, before_append=before_append)
            phase = "reserved"
            ledger.check_stop()
            remaining = min((deadline - clock()).total_seconds(), monotonic_deadline - monotonic())
            if remaining <= 0:
                raise Refused("deadline after reservation")
            call_at = clock()
            if not now <= call_at < deadline or monotonic() >= monotonic_deadline:
                raise Refused("dispatch clock changed after reservation")
            phase = "dispatch_unresolved"
            result = send(url, remaining, **options)
            receipt_at = clock()
            status = result.status_code
            if type(status) is not int or not 100 <= status < 600 or receipt_at < call_at:
                raise Refused("invalid response clock or HTTP status")
            observation = {"call_at": timestamp(call_at), "receipt_at": timestamp(receipt_at),
                           "status": status, "response_sha256": None}
            digest = sha(result.content)
            observation["response_sha256"] = digest
            throttled = status in (403, 429) or "Retry-After" in result.headers
            observation["throttled"] = throttled
            ledger.append({"event": "response", "key": key, "utc": timestamp(receipt_at),
                           "status": status, "response_sha256": digest, "throttled": throttled})
            if throttled:
                phase = "response_recorded"
                durable_json(ledger.directory / "HALTED.json", {"reason": "provider_limit", "status": status})
                raise Refused("provider throttle or Retry-After")
        except Exception as error:
            # Requests failures after send begins may follow an on-wire request.
            # Keep the reservation charged and unresolved rather than retrying it.
            reason = str(error) if isinstance(error, Refused) else type(error).__name__
            if not (ledger.directory / "HALTED.json").exists():
                durable_json(ledger.directory / "HALTED.json", {"reason": reason})
            raise DispatchStopped(reason, phase, key=key, observation=observation) from None
        return result

    return get


def complete_generation_hours(rows, bounds):
    """Independently count the required half-hours for each of the nine fuels."""
    if bounds is None:
        if rows:
            raise Refused("NOT_DUE slot must have no Generation result records")
        return []
    fuels = {"biomass", "coal", "imports", "gas", "nuclear", "other", "hydro", "solar", "wind"}
    left, right = bounds
    keys = set()
    for row in rows:
        start, end, fuel = instant(row["from"]), instant(row["to"]), row["fuel"]
        key = (start, fuel)
        if not (left <= start < end <= right) or start.minute not in (0, 30) or start.second:
            raise Refused("Generation record outside the aligned due interval")
        if end - start != timedelta(minutes=30) or fuel not in fuels or key in keys:
            raise Refused("Generation interval is duplicated or outside the source contract")
        keys.add(key)
    return [utc(left)] if all((left + offset, fuel) in keys
                               for offset in (timedelta(0), timedelta(minutes=30)) for fuel in fuels) else []
