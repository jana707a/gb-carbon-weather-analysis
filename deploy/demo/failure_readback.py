"""Join bounded halt evidence without making a success or replay decision."""

import argparse
import json
from collections import Counter
from pathlib import Path
from stat import S_ISREG

from guard import (
    MAX_LEDGER_BYTES, MAX_READBACK_BYTES, SITES, AttemptLedger, Profile, Refused, claim_bounds,
    durable_json, evidence_time, is_sha, read_document, sha, unique_object, uuid, verify_prior,
)

TASKS = {"carbon", "generation", "weather"}
IDENTITY = ("run_id", "operation", "attempt", "weather_location_id")


def identity(row, fields=IDENTITY):
    item = tuple(row[name] for name in fields)
    if (any(type(value) is not int or value < 1 for value in item[:3])
            or (len(item) == 4 and item[3] is not None and (type(item[3]) is not int or item[3] < 1))):
        raise Refused("invalid managed attempt identity")
    return item


def verify_stop_witness(stop, profile, slot, claim_hash):
    if stop is None or "ledger_witness" not in stop:
        return None
    if (stop.get("deployment_id"), stop.get("claim_sha256"), stop["profile_sha256"], stop["slot"]) != (
            profile.deployment, claim_hash, profile.digest, slot):
        raise Refused("stop witness attribution mismatch")
    witness = stop["ledger_witness"]
    if not isinstance(witness, dict) or set(witness) != {"state", "sha256"}:
        raise Refused("invalid stop witness")
    status, digest = witness["state"], witness["sha256"]
    if not ((status == "PRESENT" and is_sha(digest)) or
            (status == "ABSENT" and digest == sha(b"") and slot == 1
             and stop.get("ledger_absent_at_entry") is True and stop["phase"] == "not_dispatched" and stop["key"] is None and stop["observation"] is None
             and stop["db"] is not None) or (status == "UNVERIFIED" and digest is None)):
        raise Refused("invalid stop witness state")
    if stop["db"] is not None:
        identity(stop["db"])
    return witness


def transport(directory, profile, slot, witness=None):
    def unavailable(state, digest=None):
        return {"available": False, "state": state, "sha256": digest,
                "charged_reservations": None, "slot_reservations": None, "attempts": []}

    ledger = AttemptLedger(directory, profile)
    try:
        if not S_ISREG(ledger.path.lstat().st_mode):
            return unavailable("INVALID")
    except FileNotFoundError:
        if slot == 1 and witness == {"state": "ABSENT", "sha256": sha(b"")} and directory.is_dir():
            return {"available": True, "state": "WITNESSED_FRESH_ABSENCE", "sha256": sha(b""),
                    "charged_reservations": 0, "slot_reservations": 0, "attempts": []}
        return unavailable("MISSING")
    except OSError:
        return unavailable("UNREADABLE")
    try:
        with ledger.path.open("rb") as source:
            raw = source.read(MAX_LEDGER_BYTES + 1)
    except OSError:
        return unavailable("UNREADABLE")

    digest = sha(raw)
    if not raw or len(raw) > MAX_LEDGER_BYTES:
        return unavailable("INVALID", digest)
    reserves = {}
    prior_end = 0
    cursor = 0
    try:
        complete, pending, _ = ledger.parse_evidence(raw, allow_pending=True)
        for line in raw.splitlines(keepends=True):
            event = json.loads(line, object_pairs_hook=unique_object)
            key = tuple(event["key"])
            cursor += len(line)
            if key[0] == 1:
                prior_end = cursor
            if event["event"] != "reserved":
                continue
            bound = identity(event["db"])
            if (bound[2] != key[2] or key in reserves or key[0] > slot
                    or (key not in complete and key not in pending)):
                raise Refused("invalid or duplicated charged reservation")
            reserved_at = evidence_time(event["utc"], "reservation")
            reserves[key] = {"key": list(key), "db": event["db"], "reserved_at": event["utc"],
                             "state": "RESERVATION_CHARGED_DISPATCH_UNRESOLVED"}
            if key in complete:
                response = complete[key]
                if response.reserved != reserved_at:
                    raise Refused("reservation timestamp discrepancy")
                reserves[key].update(state="RESPONSE_RECORDED" if response.status is not None else "TRANSPORT_ERROR",
                                     status=response.status, completed_at=response.completed.isoformat(),
                                     response_sha256=response.response_sha256, throttled=response.throttled)
        if len(reserves) != len(complete) + len(pending):
            raise Refused("charged attempt count did not reconcile")
    except (Refused, KeyError, TypeError, ValueError) as error:
        result = unavailable("INVALID", digest)
        result["reason"] = str(error) if isinstance(error, Refused) else type(error).__name__
        return result

    state = "VERIFIED_PRESENT_PENDING_DISPATCH" if pending else "VERIFIED_PRESENT"
    if witness is not None and witness != {"state": "PRESENT", "sha256": digest}:
        state = "WITNESS_MISMATCH"
    if slot == 2:
        try:
            verify_prior(directory, profile, {k: v for k, v in complete.items() if k[0] == 1}, sha(raw[:prior_end]))
        except (OSError, Refused, ValueError, TypeError, KeyError):
            state = "PRIOR_LEDGER_UNVERIFIED"
    available = state in {"VERIFIED_PRESENT", "VERIFIED_PRESENT_PENDING_DISPATCH"}
    slot_attempts = [entry for key, entry in reserves.items() if key[0] == slot]
    return {"available": available, "state": state, "sha256": digest,
            "charged_reservations": len(reserves) if available else None,
            "slot_reservations": len(slot_attempts) if available else None,
            "observed_reservations": len(reserves), "attempts": slot_attempts}


def quarantine_summary(snapshot):
    if snapshot is None or snapshot["cycle_match_count"] != 1 or len(snapshot["quarantine"]) > 256:
        return {"availability": "UNVERIFIED", "committed_count": None, "groups": [], "records": []}
    tasks = {row["run_id"]: row["task_key"] for row in snapshot["runs"]}
    operations = {(row["run_id"], row["operation"]) for row in snapshot["carbon_operations"]}
    attempts = {identity(row)[:3] for row in snapshot["attempts"]}
    counts = Counter()
    found = set()
    for row in snapshot["quarantine"]:
        r, op, n = row["run_id"], row["carbon_operation"], row["carbon_attempt"]
        qid = row["rejection_id"]
        if (type(qid) is not int or qid < 1 or qid in found or row["scope"] not in {"batch", "slot"}
                or r not in tasks or (tasks[r] != "carbon" and (op is not None or n is not None))
                or (op is not None and (r, op) not in operations)
                or (n is not None and (op is None or (r, op, n) not in attempts))):
            raise Refused("quarantine identity or scope cannot be attributed")
        found.add(qid)
        counts[(r, op, n, row["scope"])] += 1
    groups = [{"run_id": r, "operation": op, "attempt": n, "scope": scope, "committed_count": count,
               "granularity": "ATTEMPT" if n is not None else "OPERATION" if op is not None else "RUN"}
              for (r, op, n, scope), count in counts.items()]
    return {"availability": "VERIFIED_IN_QUERY_SNAPSHOT", "committed_count": len(found), "groups": groups,
            "records": snapshot["quarantine"]}


SNAPSHOT_FIELDS = {
    "runs": "run_id task_key cycle_id status started_at finished_at accepted_count inserted_rows updated_rows unchanged_rows quarantine_failed",
    "outcomes": "run_id task_key cycle_id outcome recorded_at",
    "carbon_operations": "run_id operation status accepted_attempt",
    "attempts": "run_id operation attempt weather_location_id city state http_status call_at receipt_at response_sha256 started_at finished_at",
    "receipts": "run_id operation attempt receipt_sha256 dataset",
    "quarantine": "rejection_id run_id scope carbon_operation carbon_attempt rejected_at",
}


def verify_projection(snapshot):
    scalar = ("database login deployment_id read_at trigger_utc deadline_utc history_enabled active_cycle "
              "latch_clear cycle_match_count cycle_id transaction_read_only transaction_isolation statement_timeout")
    if set(snapshot) != set(scalar.split()) | SNAPSHOT_FIELDS.keys():
        raise Refused("unexpected failure snapshot fields")
    for kind, keys in SNAPSHOT_FIELDS.items():
        if type(snapshot[kind]) is not list or any(type(row) is not dict or set(row) != set(keys.split())
                                                  for row in snapshot[kind]):
            raise Refused("unexpected failure projection row fields")
        if any(type(value) not in (str, int, bool, type(None)) for row in snapshot[kind] for value in row.values()):
            raise Refused("unexpected data type in failure projection")
    for name in scalar.split():
        if type(snapshot[name]) not in (str, int, bool, type(None)):
            raise Refused("unexpected scalar type in failure snapshot")


TERMINAL = {"success", "partial", "failed", "skipped", "not_due"}
ATTEMPT_STATES = {"received", "retry", "deferred", "exhausted", "permanent", "budget_exceeded"}
TERMINAL_SNAPSHOT = "Terminal tasks and clear latch observed in snapshot"


def scoped_runs(snapshot):
    if type(snapshot["cycle_match_count"]) is not int or snapshot["cycle_match_count"] != 1:
        return None
    cycle = uuid(snapshot["cycle_id"])
    runs = {r["task_key"]: r for r in snapshot["runs"]}
    ids = {r["run_id"] for r in snapshot["runs"]}
    if (len(runs) != len(ids) or len(ids) != len(snapshot["runs"]) or "carbon" not in runs
            or not runs.keys() <= TASKS
            or any(type(r["run_id"]) is not int or r["run_id"] < 1
                   or r["cycle_id"] != cycle for r in snapshot["runs"])):
        return None
    return runs


def terminal_tasks(snapshot, runs, attempts, receipts):
    if runs is None or snapshot["active_cycle"] is not None or snapshot["latch_clear"] is not True:
        return False
    outcomes = {row["task_key"]: row for row in snapshot["outcomes"]}
    if len(snapshot["outcomes"]) != len(TASKS) or outcomes.keys() != TASKS:
        return False
    for task, row in outcomes.items():
        result = row["outcome"]
        if row["cycle_id"] != snapshot["cycle_id"] or result not in TERMINAL:
            return False
        run = runs.get(task)
        if result in {"skipped", "not_due"}:
            if (task == "carbon" or (result == "not_due" and task != "generation")
                    or row["run_id"] is not None or run is not None):
                return False
        elif (run is None or type(row["run_id"]) is not int or row["run_id"] != run["run_id"]
              or run["status"] != ("failed" if result == "failed" else "success")
              or run["finished_at"] is None):
            return False

    carbon_id = runs["carbon"]["run_id"]
    ops = {row["operation"]: row for row in snapshot["carbon_operations"]}
    if (len(ops) != len(snapshot["carbon_operations"]) or 1 not in ops or not ops.keys() <= {1, 2}
            or any(type(row["operation"]) is not int or row["run_id"] != carbon_id
                   for row in snapshot["carbon_operations"])):
        return False
    carbon_result = outcomes["carbon"]["outcome"]
    if carbon_result == "failed":
        if ops[1]["status"] not in {"failed", "deferred"} or 2 in ops:
            return False
    elif ops[1]["status"] != carbon_result or ops.get(2, {}).get("status") != "disabled":
        return False

    task_ids = {r["run_id"]: task for task, r in runs.items()}
    for key, row in attempts.items():
        run, operation, number, site = key
        task = task_ids.get(run)
        if (task is None or number not in {1, 2} or row["state"] not in ATTEMPT_STATES
                or row["finished_at"] is None
                or (task == "carbon" and operation not in ops)
                or (task == "generation" and operation != 1)
                or (task == "weather" and (operation not in {1, 2, 3} or site is None or row["city"] not in SITES))
                or (task != "weather" and (site is not None or row["city"] is not None))):
            return False
    projected_attempts = {key[:3]: row for key, row in attempts.items()}
    if len(projected_attempts) != len(attempts):
        return False
    for operation, row in ops.items():
        accepted = row["accepted_attempt"]
        if (accepted is not None and (type(accepted) is not int
                or projected_attempts.get((carbon_id, operation, accepted), {}).get("state") != "received")):
            return False
        if row["status"] in {"success", "partial"} and accepted is None:
            return False
    if not any(key[0] == carbon_id and key[1] == 1 for key in attempts):
        return False
    return all(key in projected_attempts and projected_attempts[key]["state"] == "received"
               and row["dataset"] == task_ids.get(key[0]) for key, row in receipts.items())


def response_matches(stored, entry, stop, witness, receipts):
    key = identity(entry["db"])
    if (stored is None or entry["state"] != "RESPONSE_RECORDED"
            or stored["state"] not in ATTEMPT_STATES
            or (key[3] is not None and stored["city"] != entry["key"][1])
            or (stored["http_status"], stored["response_sha256"]) != (entry["status"], entry["response_sha256"])):
        return False
    try:
        clock = lambda item, field: evidence_time(item[field], field)
        started, call, receipt, finished = (clock(stored, f) for f in (
            "started_at", "call_at", "receipt_at", "finished_at"))
        reserved, complete = clock(entry, "reserved_at"), clock(entry, "completed_at")
        if not entry["throttled"]:
            return started <= call <= reserved <= complete <= receipt <= finished
        if (stop is None or witness is None or stop["phase"] != "response_recorded"
                or stored["state"] != "deferred" or key[:3] in receipts
                or stop["key"] != entry["key"] or stop["db"] is None or identity(stop["db"]) != key):
            return False
        observed = stop["observation"]
        return ((observed["status"], observed["response_sha256"], observed["throttled"])
                == (entry["status"], entry["response_sha256"], True)
                and call == clock(observed, "call_at") and receipt == clock(observed, "receipt_at") == complete
                and started <= reserved <= call <= receipt <= finished)
    except (Refused, KeyError, TypeError, ValueError):
        return False


def build_report(profile, slot, state, db=None):
    if not ((state / "HALTED.json").is_file() or (state / "STOP").is_file()):
        raise Refused("no stop evidence")
    claim, claim_hash = read_document(state / f"slot-{slot}.claim.json")
    trigger, _, deadline = claim_bounds(profile, slot, claim)
    stop_path = state / f"slot-{slot}.stop.json"
    stop, stop_sha = read_document(stop_path) if stop_path.is_file() else (None, None)
    if stop is not None and (stop["profile_sha256"], stop["slot"]) != (profile.digest, slot):
        raise Refused("stop record identity mismatch")
    witness = verify_stop_witness(stop, profile, slot, claim_hash)
    traffic = transport(state, profile, slot, witness)
    ack_path = state / f"slot-{slot}.stop-recording.json"
    ack, ack_sha = read_document(ack_path) if ack_path.is_file() else (None, None)
    if ack is not None and (stop is None or (ack["profile_sha256"], ack["slot"], ack["db"], ack["outcome"])
            != (profile.digest, slot, stop["db"], "deferred")):
        raise Refused("attempt recording acknowledgement mismatch")
    snapshot, db_sha = read_document(db, MAX_READBACK_BYTES) if db is not None else (None, None)
    comparisons = []
    open_ids = None
    undispatched = None
    cycle = "UNVERIFIED"
    runs = None
    if snapshot is not None:
        verify_projection(snapshot)
        if ((snapshot["database"], snapshot["login"], snapshot["deployment_id"],
             snapshot["transaction_read_only"], snapshot["transaction_isolation"], snapshot["statement_timeout"])
                != ("gbcw_day5_project", "gbcw_day5_bootstrap", profile.deployment, "on", "repeatable read", "5s")
                or snapshot["history_enabled"] is not False
                or evidence_time(snapshot["trigger_utc"], "readback trigger") != trigger
                or evidence_time(snapshot["deadline_utc"], "readback deadline") != deadline
                or evidence_time(snapshot["read_at"], "snapshot time") < trigger):
            raise Refused("failure readback identity, transaction or time scope mismatch")
        runs = scoped_runs(snapshot)
        attempts = {identity(row): row for row in snapshot["attempts"]}
        if len(attempts) != len(snapshot["attempts"]) or len({k[:3] for k in attempts}) != len(attempts):
            raise Refused("duplicate database attempt")
        receipts = {identity(row, IDENTITY[:3]): row for row in snapshot["receipts"]}
        if len(receipts) != len(snapshot["receipts"]) or any(not is_sha(r["receipt_sha256"]) for r in receipts.values()):
            raise Refused("invalid database receipt inventory")
        if runs is not None:
            open_ids = [row for row in attempts.values() if row["state"] == "started"]
            cycle = TERMINAL_SNAPSHOT if terminal_tasks(snapshot, runs, attempts, receipts) else "UNRESOLVED_IN_QUERY_SNAPSHOT"
        if (stop is not None and stop["phase"] == "not_dispatched" and stop["key"] is None
                and stop["observation"] is None and stop["db"] is not None and runs is not None):
            key = identity(stop["db"])
            row = attempts.get(key)
            charged = any(identity(item["db"]) == key for item in traffic["attempts"])
            if charged:
                undispatched = False
            elif witness is not None and traffic["state"] in {"VERIFIED_PRESENT", "WITNESSED_FRESH_ABSENCE"}:
                undispatched = bool(row and row["state"] == "deferred" and key[:3] not in receipts
                                    and any(run["run_id"] == key[0] for run in runs.values())
                                    and all(row[field] is None for field in (
                                        "http_status", "response_sha256", "call_at", "receipt_at")))
        for row in traffic["attempts"]:
            key = identity(row["db"])
            checked = (runs is not None and traffic["available"]
                       and any(run["run_id"] == key[0] for run in runs.values())
                       and response_matches(attempts.get(key), row, stop, witness, receipts))
            comparisons.append({"key": row["key"], "db": row["db"], "matched": checked,
                                "receipt_present": key[:3] in receipts if runs is not None else None})
    return {"kind": "DIAGNOSTIC_ONLY", "slot": slot, "profile_sha256": profile.digest,
            "claim_sha256": claim_hash, "stop_sha256": stop_sha, "db_snapshot_sha256": db_sha,
            "stop": stop, "stop_recording_sha256": ack_sha, "unissued_attempt_matched": undispatched,
            "transport": traffic, "database": snapshot, "attempt_comparisons": comparisons,
            "open_attempts": open_ids, "cycle": cycle, "quarantine": quarantine_summary(snapshot if runs is not None else None)}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("profile", type=Path)
    parser.add_argument("profile_sha256")
    parser.add_argument("state", type=Path)
    parser.add_argument("slot", type=int, choices=(1, 2))
    args = parser.parse_args()
    profile = Profile.load(args.profile, args.profile_sha256)
    base = args.state / f"slot-{args.slot}"
    database = base.with_suffix(".failure-db.json")
    report = build_report(profile, args.slot, args.state, database if database.is_file() else None)
    durable_json(base.with_suffix(".failure.json"), report)
    print("Failure diagnostic saved. Provider admission remains closed.")


if __name__ == "__main__":
    try:
        main()
    except (Refused, OSError, KeyError, TypeError, ValueError) as error:
        raise SystemExit(f"Failure readback stopped ({type(error).__name__})") from None
