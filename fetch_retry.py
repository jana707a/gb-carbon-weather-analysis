"""Bounded synchronous provider fetches. Validation and persistence are outside retry."""

from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from hashlib import sha256
import time

import requests
from urllib3.util import Timeout


TRANSIENT_HTTP = frozenset({408, 429, 500, 502, 503, 504})
FETCH_BUDGET_SECONDS = 75.0
ATTEMPT_SECONDS = 20.0
CONNECT_SECONDS = 5.0
DEFAULT_DELAY = 1.0


class FetchFailure(RuntimeError):
    """The provider response was not available within the fetch policy."""

    def __init__(self, message, *, deferred=False):
        super().__init__(message)
        self.deferred = deferred


def _retry_delay(value, now):
    if value:
        value = value.strip()
        if value and value.isascii() and value.isdecimal():
            return float(min(int(value.lstrip('0')[:12] or '0'), 10**12))
        try:
            instant = parsedate_to_datetime(value)
            if instant is not None and instant.utcoffset() is not None:
                return max(0.0, (instant - now).total_seconds())
        except (ValueError, TypeError, OverflowError):
            pass
    return DEFAULT_DELAY


def _transient(error):
    errors = requests.exceptions
    return not isinstance(error, (errors.SSLError, errors.ProxyError)) and isinstance(
        error, (errors.Timeout, errors.ConnectionError, errors.ChunkedEncodingError)
    )


def fetch(url, *, run=None, clock=None, sleep=None, wall_time=None, **kwargs):
    """Allow at most two GETs, with one deadline shared by all fetches in a task."""
    clock = time.monotonic if clock is None else clock
    sleep = time.sleep if sleep is None else sleep
    wall_time = (lambda: datetime.now(timezone.utc)) if wall_time is None else wall_time
    if run is None:
        deadline = clock() + FETCH_BUDGET_SECONDS
        operation = None
    else:
        deadline, operation = run.fetch_operation(clock(), FETCH_BUDGET_SECONDS)

    for attempt in (1, 2):
        remaining = deadline - clock()
        if remaining <= 0:
            raise FetchFailure("Fetch budget exhausted before dispatch", deferred=True)
        if run is not None:
            run.start_attempt(operation, attempt)
            remaining = deadline - clock()
            if remaining <= 0:
                record_attempt = getattr(type(run), "record_attempt", None)
                if record_attempt is not None:
                    record_attempt(run, operation, attempt, "budget_exceeded", None, "before_dispatch", None)
                else:
                    run.end_attempt(operation, attempt, "budget_exceeded", None, "before_dispatch", None)
                raise FetchFailure("Fetch budget exhausted before dispatch", deferred=True)
        timeout = min(ATTEMPT_SECONDS, remaining)
        response = None
        status = None
        delay = None
        reason = None
        record_attempt = getattr(type(run), "record_attempt", None)
        call_at = wall_time() if record_attempt is not None else None
        receipt_at = None
        response_sha256 = None
        try:
            response = requests.get(
                url, allow_redirects=False, timeout=Timeout(total=timeout, connect=min(CONNECT_SECONDS, timeout)),
                **kwargs,
            )
        except requests.RequestException as exc:
            retryable = _transient(exc)
            reason = type(exc).__name__
        else:
            if record_attempt is not None:
                receipt_at = wall_time()
                response_sha256 = sha256(response.content).hexdigest()
            status = response.status_code
            retryable = status in TRANSIENT_HTTP
            if not 200 <= status < 300:
                reason = "http_status"

        remaining = deadline - clock()
        if remaining <= 0:
            outcome = "budget_exceeded"
        elif reason is None:
            outcome = "received"
        elif not retryable:
            outcome = "permanent"
        elif attempt == 2:
            outcome = "exhausted"
        else:
            header = response.headers.get("Retry-After") if response is not None else None
            delay = _retry_delay(header, wall_time())
            if delay < remaining:
                outcome = "retry"
            else:
                outcome = "deferred"

        if record_attempt is not None:
            record_attempt(run, operation, attempt, outcome, status, reason, delay,
                           call_at=call_at, receipt_at=receipt_at, response_sha256=response_sha256)
        elif run is not None:
            run.end_attempt(operation, attempt, outcome, status, reason, delay)
        if outcome == "received":
            return response
        if outcome != "retry":
            raise FetchFailure(f"Provider fetch: {outcome}", deferred=outcome == "deferred")
        if delay >= deadline - clock():
            if record_attempt is not None:
                record_attempt(run, operation, attempt, "deferred", status, reason, delay)
            elif run is not None:
                run.end_attempt(operation, attempt, "deferred", status, reason, delay)
            raise FetchFailure("Provider fetch: deferred", deferred=True)
        sleep(delay)
