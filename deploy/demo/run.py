"""Entry point for a separately approved isolated, supervised demo container."""

import argparse
import os
import re
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path
from stat import S_ISREG

from guard import (AttemptLedger, DispatchStopped, Profile, Refused, SITES, UTC, bounded_get,
                   durable_json, evidence_time, is_sha, read_document, sha, timestamp, utc)


def clock():
    return datetime.now(UTC)


class ManagedAttempt:
    """Observe the frozen fetcher's managed attempt without owning a connection."""

    def __init__(self, run):
        self.run = run
        self.operation = self.number = self.location = None
        self.run_id = run.run_id
        self.pending = False
        self.reservation = None
        self.response = None

    def fetch_operation(self, now, budget):
        deadline, self.operation = self.run.fetch_operation(now, budget)
        return deadline, self.operation

    def start_attempt(self, operation, number):
        if (type(operation) is not int or operation != self.operation or operation < 1
                or number != (1 if self.number is None else self.number + 1) or self.pending
                or type(self.run.run_id) is not int or self.run.run_id < 1 or number not in (1, 2)):
            raise Refused("unexpected managed attempt identity")
        self.number = number
        self.location = self.run.fetch_location_id
        self.reservation = self.response = None
        self.pending = True
        self.run.start_attempt(operation, number)

    def identity(self):
        return {"run_id": self.run_id, "operation": self.operation,
                "attempt": self.number, "weather_location_id": self.location}

    def check_identity(self, operation, number):
        if ((self.run.run_id, operation, number, self.run.fetch_location_id)
                != (self.run_id, self.operation, self.number, self.location)):
            raise Refused("managed attempt identity changed")

    def bind(self, key):
        task = self.run.dataset
        expected = {"carbon": "carbon", "generation": "generation"}
        if (not self.pending or self.reservation is not None or key[2] != self.number
                or self.run.fetch_location_id != self.location or self.run.run_id != self.run_id
                or (task in expected and (key[1] != expected[task] or self.location is not None or self.operation != 1))
                or (task == "weather" and (key[1] not in SITES or type(self.location) is not int or self.location < 1
                                          or self.operation not in (1, 2, 3)))
                or task not in {"carbon", "generation", "weather"}):
            raise Refused("provider reservation does not match the open managed attempt")
        self.reservation = key
        return self.identity()

    def record_attempt(self, operation, number, outcome, status, reason, delay, **observation):
        self.check_identity(operation, number)
        self.response = {"status": status, **observation}
        self.run.record_attempt(operation, number, outcome, status, reason, delay, **observation)
        self.pending = False

    def defer(self, stop):
        if (not self.pending or stop.key != self.reservation
                or stop.phase not in {"not_dispatched", "response_recorded"}
                or (stop.phase == "not_dispatched" and (stop.key is not None or stop.observation is not None))
                or (stop.phase == "response_recorded" and (stop.key is None or stop.observation is None))):
            raise Refused("attempt outcome requires reconciliation")
        observation = stop.observation
        if observation is None:
            args = {}
            status = None
        else:
            if observation["throttled"] is not True or not is_sha(observation["response_sha256"]):
                raise Refused("missing complete stop-response evidence")
            status = observation["status"]
            args = {"response_sha256": observation["response_sha256"]}
            for field in ("call_at", "receipt_at"):
                args[field] = evidence_time(observation[field], field)
        self.record_attempt(self.operation, self.number, "deferred", status, str(stop), None, **args)


def witnessed_ledger(ledger, *, fresh=False, allow_absence=False):
    """Use the live ledger's digest check and distinguish a missing file from I/O failure."""
    path = ledger.path

    def file_identity(info):
        return info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns

    try:
        before = path.lstat()
    except FileNotFoundError:
        try:
            if fresh or allow_absence:
                if (ledger._observed_digest != sha(b"") or not ledger.directory.is_dir()
                        or ledger.snapshot()):
                    return {"state": "UNVERIFIED", "sha256": None}
                try:
                    path.lstat()
                except FileNotFoundError:
                    return {"state": "ABSENT", "sha256": sha(b"")}
        except (OSError, Refused):
            pass
        return {"state": "UNVERIFIED", "sha256": None}
    except OSError:
        return {"state": "UNVERIFIED", "sha256": None}
    try:
        if not S_ISREG(before.st_mode):
            return {"state": "UNVERIFIED", "sha256": None}
        raw = ledger.snapshot()
        if raw and file_identity(before) == file_identity(path.lstat()):
            _, _, digest = ledger.parse_evidence(raw, allow_pending=True)
            return {"state": "PRESENT", "sha256": digest}
    except (OSError, Refused, ValueError, TypeError, KeyError):
        pass
    return {"state": "UNVERIFIED", "sha256": None}


@contextmanager
def guarded_transport(ledger, slot, hour, deadline, wall_clock=clock, *, collector):
    import requests
    from fetch_retry import FetchFailure
    from urllib3.util import Timeout

    current = None
    _, claim_hash = read_document(ledger.directory / f"slot-{slot}.claim.json")
    fresh_absence = slot == 1 and witnessed_ledger(ledger, fresh=True)["state"] == "ABSENT"

    def bind_attempt(key):
        if current is None:
            raise Refused("attempt binding missing")
        return current.bind(key)

    def stop_evidence(reason, phase, *, key=None, observation=None):
        directory = ledger.directory
        halt = directory / "HALTED.json"
        if not halt.exists():
            durable_json(halt, {"slot": slot, "reason": reason})
        detail = directory / f"slot-{slot}.stop.json"
        if not detail.exists():
            db = current.identity() if current and current.number else None
            witnessed_absence = (fresh_absence and phase == "not_dispatched"
                                 and key is None and observation is None and db is not None)
            durable_json(detail, {"profile_sha256": ledger.profile.digest,
                                  "deployment_id": ledger.profile.deployment, "claim_sha256": claim_hash,
                                  "slot": slot, "reason": reason, "phase": phase, "key": key,
                                  "db": db, "observation": observation, "ledger_absent_at_entry": fresh_absence,
                                  "ledger_witness": witnessed_ledger(ledger, allow_absence=witnessed_absence)})

    with requests.Session() as session:
        session.trust_env = False

        def send(url, remaining, **options):
            timing = options.pop("timeout")
            total = min(remaining, timing.total)
            options["timeout"] = Timeout(total=total, connect=min(total, timing.connect_timeout))
            return session.get(url, **options)

        dispatch = bounded_get(ledger, slot, hour, deadline, send, wall_clock, bind_attempt=bind_attempt)
        original_get, original_fetch = requests.get, collector.fetch

        def managed_fetch(url, *, run=None, **options):
            nonlocal current
            if current is not None or run is None:
                raise Refused("a unique managed fetch is required")
            current = ManagedAttempt(run)
            try:
                return original_fetch(url, run=current, **options)
            except DispatchStopped as stop:
                stop_evidence(str(stop), stop.phase, key=stop.key, observation=stop.observation)
                if stop.phase in {"not_dispatched", "response_recorded"}:
                    try:
                        current.defer(stop)
                        durable_json(ledger.directory / f"slot-{slot}.stop-recording.json",
                                     {"profile_sha256": ledger.profile.digest, "slot": slot,
                                      "db": current.identity(), "outcome": "deferred"})
                    except Exception:
                        raise Refused("managed stopped-attempt recording requires reconciliation") from None
                    raise FetchFailure("Isolated demo dispatch refused", deferred=True) from None
                raise Refused("isolated dispatch requires reconciliation") from None
            except FetchFailure:
                if not current.pending:
                    raise
                stop_evidence("managed fetch failed with an open attempt", "database_unresolved",
                              key=current.reservation)
                raise Refused("isolated attempt requires reconciliation") from None
            except Exception as error:
                observation = ({"status": current.response["status"],
                                "call_at": utc_value(current.response.get("call_at")),
                                "receipt_at": utc_value(current.response.get("receipt_at")),
                                "response_sha256": current.response.get("response_sha256")}
                               if current.response is not None else None)
                stop_evidence(type(error).__name__, "database_unresolved", key=current.reservation,
                              observation=observation)
                raise Refused("managed fetch state requires reconciliation") from None
            finally:
                current = None

        requests.get, collector.fetch = dispatch, managed_fetch
        try:
            yield
        finally:
            requests.get, collector.fetch = original_get, original_fetch


def utc_value(value):
    return timestamp(value) if value is not None else None


def live(profile):
    # These are dedicated container mounts. The operator preflight verifies their
    # identities, the network, the image, the effective role and disabled history.
    if os.environ.get("GBCW_DEMO_PROJECT") != profile.project:
        raise Refused("wrong demo deployment environment")
    directory = Path("/demo-state")
    if not directory.is_dir() or not Path("/run/demo-password").is_file():
        raise Refused("isolated demo mounts are missing")
    now = clock()
    slot, hour, deadline = profile.admit(now)
    ledger = AttemptLedger(directory, profile)
    ledger.claim(slot, now, hour, deadline)
    try:
        password = Path("/run/demo-password").read_text(encoding="ascii")
        if not re.fullmatch(r"D5a![A-Za-z0-9+/]{43}=", password):
            raise Refused("invalid protected demo credential format")
        for name in tuple(os.environ):
            if name.startswith("PG") or name.lower() in {"http_proxy", "https_proxy", "all_proxy", "no_proxy"}:
                os.environ.pop(name)
        os.environ.update(
            PGHOST=f"{profile.project}-db",
            PGPORT="5432",
            PGDATABASE="gbcw_day5_project",
            PGUSER="gbcw_day5_collector",
            PGPASSWORD=password,
            GENERATION_HISTORY_FROM_UTC=utc(profile.first_hour),
            CARBON_EXPECTED_DEPLOYMENT_ID=profile.deployment,
        )
        import ingest_data

        with guarded_transport(ledger, slot, hour, deadline, collector=ingest_data):
            ingest_data.run_live_pipeline()
        durable_json(directory / f"slot-{slot}.returned.json", {
            "slot": slot, "profile_sha256": profile.digest, "returned_utc": timestamp(clock()),
            "commit_confirmed": False,
        })
    except Exception as error:
        halt = directory / "HALTED.json"
        if not halt.exists():
            durable_json(halt, {"slot": slot, "reason": type(error).__name__})
        # Runtime exceptions can contain connection details. Emit only the class
        # and keep the claimed slot closed pending independent reconciliation.
        raise Refused(f"demo stopped: {type(error).__name__}") from None
    finally:
        os.environ.pop("PGPASSWORD", None)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("profile", type=Path)
    parser.add_argument("--profile-sha256", required=True)
    parser.add_argument("--execute", action="store_true",
                        help="requires separate approval and verified isolated container")
    args = parser.parse_args()
    profile = Profile.load(args.profile, args.profile_sha256)
    if args.execute:
        live(profile)
    else:
        print(f"Verified profile {profile.digest}; slots={profile.slots}; expiry={utc(profile.end)}")


if __name__ == "__main__":
    try:
        main()
    except (Refused, ValueError, OSError) as error:
        raise SystemExit(f"Demo stopped ({type(error).__name__})") from None
