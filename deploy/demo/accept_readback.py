"""Reconcile the guarded HTTP ledger, isolated database readback and lineage."""

import argparse
import re
from collections import Counter, defaultdict
from datetime import timedelta
from decimal import Decimal
from pathlib import Path

from guard import (
    MAX_READBACK_BYTES, AttemptLedger, Profile, Refused, SITES, claim_bounds,
    complete_generation_hours, durable_json, evidence_time, is_sha, read_document, utc, uuid,
)

TASKS = {"carbon", "generation", "weather"}
ASSIGNMENTS = {"ASSIGNED_ON_INSERT": "INSERT", "EFFECTIVE_CHANGE": "UPDATE"}


def amount(value, field):
    if type(value) is not int or value < 0:
        raise Refused(f"invalid count: {field}")
    return value


def tick(record, field):
    return evidence_time(record[field], field)


def key(record):
    identity = tuple(record[name] for name in ("run_id", "operation", "attempt"))
    if any(type(value) is not int or value < 1 for value in identity):
        raise Refused("invalid receipt or dispatch identity")
    return identity


def verify_execution(ledger, slot, claim, returned, evidence):
    profile = ledger.profile
    trigger, hour, deadline = claim_bounds(profile, slot, claim)
    done = tick(returned, "returned_utc")
    read_at = tick(evidence, "read_at")
    if ((returned["profile_sha256"], returned["slot"], returned["commit_confirmed"])
            != (profile.digest, slot, False)
            or (tick(evidence, "trigger_utc"), tick(evidence, "deadline_utc")) != (trigger, deadline)
            or not trigger <= done <= read_at):
        raise Refused("claim, return and database readback disagree")
    if evidence["database"] != "gbcw_day5_project" or evidence["login"] != "gbcw_day5_bootstrap":
        raise Refused("readback database or login mismatch")
    if (evidence["deployment_id"] != profile.deployment or evidence["history_enabled"] is not False
            or evidence["latch_clear"] is not True or evidence["history_operation"] != "disabled"
            or len(evidence["cycle_ids"]) != 1):
        raise Refused("isolated policy or unique committed cycle did not match")
    cycle_id = uuid(evidence["cycle_ids"][0])

    outcomes = {row["task_key"]: row for row in evidence["outcomes"]}
    if len(evidence["outcomes"]) != 3 or set(outcomes) != TASKS:
        raise Refused("expected three independent terminal dataset outcomes")
    run_ids = set()
    for task, row in outcomes.items():
        if task == "generation" and slot == 1:
            if (row["outcome"], row["reason"], row["run_id"]) != ("not_due", "cutover_has_no_closed_hours", None):
                raise Refused("preparation Generation NOT_DUE evidence did not match")
            continue
        if (row["outcome"] not in ({"success", "partial"} if task == "generation" else {"success"})
                or row["status"] != "success" or row["quarantine_failed"] is not False):
            raise Refused(f"{task}: terminal outcome or quarantine state is insufficient")
        if type(row["run_id"]) is not int or row["run_id"] < 1 or row["run_id"] in run_ids:
            raise Refused("task runs are not uniquely identified")
        run_ids.add(row["run_id"])
        if not trigger <= tick(row, "started_at") <= tick(row, "observed_at") <= tick(row, "finished_at") <= done:
            raise Refused(f"{task}: task timestamps are inconsistent")
        if row["source_name"] != ("open_meteo" if task == "weather" else "carbon_intensity"):
            raise Refused(f"{task}: unexpected source identity")

    # Only the launch and reservation must precede the dispatch deadline.
    # Response delivery, validation and commit may finish after it.
    attempts, attempts_sha = ledger.read_evidence()
    if any(item.throttled or candidate[0] > slot for candidate, item in attempts.items()):
        raise Refused("provider stop or later-slot attempt in reconciliation")
    local = {candidate[1:]: item for candidate, item in attempts.items() if candidate[0] == slot}
    rows = {}
    used = set()
    operations = {}
    for row in evidence["dispatches"]:
        task = row["task_key"]
        category = row["city"] if task == "weather" else task
        identity = key(row)
        route_key = category, identity[2]
        attempt = local.get(route_key)
        if (attempt is None or identity in rows or route_key in used or identity[0] != outcomes[task]["run_id"]
                or row["http_status"] != attempt.status or row["response_sha256"] != attempt.response_sha256):
            raise Refused("dispatch does not match a unique reservation and response digest")
        if (row["provider"] != ("Open-Meteo" if task == "weather" else "NESO")
                or (task != "weather" and (row["city"] is not None or row["weather_location_id"] is not None))
                or (task == "weather" and (
                    category not in SITES or type(row["weather_location_id"]) is not int
                    or row["weather_location_id"] < 1))):
            raise Refused("unexpected dispatch provider or site")
        if (operations.setdefault(category, identity[:2]) != identity[:2]
                or (task != "weather" and identity[1] != 1)):
            raise Refused("retry and logical operation identities disagree")
        if task in ("carbon", "generation"):
            if attempt.url != outcomes[task]["endpoint"]:
                raise Refused("requested route differs from committed task endpoint")
        elif attempt.url != "https://api.open-meteo.com/v1/forecast":
            raise Refused("unexpected Weather route in guard ledger")
        started, called, finished = (tick(row, field) for field in ("started_at", "call_at", "finished_at"))
        if not (tick(outcomes[task], "started_at") <= started <= called <= attempt.reserved < deadline
                and trigger <= called and attempt.completed <= finished <= tick(outcomes[task], "finished_at")):
            raise Refused("dispatch clocks did not match the authorized window and ledger")
        if attempt.status is None:
            if row["receipt_at"] is not None:
                raise Refused("transport error has a provider receipt time")
        elif (not attempt.completed <= tick(row, "receipt_at") <= finished
              or tick(outcomes[task], "observed_at") < tick(row, "receipt_at")):
            raise Refused("provider response and committed receipt clocks disagree")
        rows[identity] = row
        used.add(route_key)
    if used != set(local) or len(set(operations.values())) != len(operations):
        raise Refused("attempt inventory or logical-operation identity did not reconcile")
    eligible = {"carbon", *SITES} | ({"generation"} if slot == 2 else set())
    final_routes, successful = set(), {}
    for identity, row in rows.items():
        route = row["city"] if row["task_key"] == "weather" else row["task_key"]
        want = "retry" if (route, 2) in local and identity[2] == 1 else "received"
        if row["outcome"] != want or (want == "received" and row["http_status"] != 200):
            raise Refused("dispatch outcome did not match the route's terminal attempt")
        if want == "received":
            final_routes.add(route)
            successful[identity] = row
    if final_routes != eligible or len(successful) != len(eligible):
        raise Refused("unexpected committed successful route inventory")
    return hour, cycle_id, outcomes, successful, attempts_sha


def receipt_totals(ledger, cycle_id, outcomes, successful, receipts):
    totals = defaultdict(Counter)
    matched = set()
    for receipt in receipts:
        identity = key(receipt)
        dispatch = successful.get(identity)
        seal = receipt["receipt_sha256"]
        if (dispatch is None or identity in matched or not is_sha(seal)
                or seal != receipt["recomputed_receipt_sha256"]):
            raise Refused("committed receipt identity or document SHA-256 mismatch")
        matched.add(identity)
        task = dispatch["task_key"]
        binding = receipt["binding"]
        if (receipt["task_key"] != task or key(binding) != identity or type(receipt["version"]) is not int or receipt["version"] != 1
                or binding["deployment_id"] != ledger.profile.deployment or binding["cycle_id"] != cycle_id
                or binding["response_sha256"] != dispatch["response_sha256"]
                or receipt["status"] != outcomes[task]["outcome"]):
            raise Refused("receipt document is not bound to the current successful response")
        if task == "carbon":
            if (binding["mode"] != "FORWARD"
                    or tick(binding, "collected_at") != tick(outcomes[task], "observed_at")):
                raise Refused("Carbon receipt is not bound to the forward observation")
        elif ((binding["dataset"], binding["location_id"], binding["source_id"])
              != (task, dispatch["weather_location_id"], outcomes[task]["source_id"])
              or tick(binding, "received_at") != tick(dispatch, "receipt_at")):
            raise Refused("receipt is not bound to the dataset, location and provider receipt time")
        if receipt["assignments_match_origins"] is not True:
            raise Refused("a sealed field assignment lacks its current assigning origin")
        for field in ("records", "inserted", "updated", "unchanged", "assigned_nonnull", "snapshot_inserts"):
            totals[task][field] += amount(receipt[field], f"{task} receipt {field}")
    if matched != set(successful):
        raise Refused("missing committed receipt")
    result = {}
    for task, outcome in outcomes.items():
        if outcome["outcome"] == "not_due":
            continue
        accepted, inserted, updated = (amount(outcome[k], f"{task} {k}")
                                       for k in ("accepted_count", "inserted_rows", "updated_rows"))
        unchanged = accepted - inserted - updated
        item = totals[task]
        if (accepted <= 0 or unchanged < 0 or (task != "carbon" and outcome["unchanged_rows"] != unchanged)
                or (accepted, inserted, updated, unchanged)
                != (item["records"], item["inserted"], item["updated"], item["unchanged"])):
            raise Refused(f"{task}: accepted, inserted, updated and unchanged counts do not reconcile")
        if ((not inserted + updated and item["assigned_nonnull"])
                or item["assigned_nonnull"] > (inserted + updated) * {"carbon": 3, "generation": 1, "weather": 5}[task]
                or item["snapshot_inserts"] > (accepted if task == "carbon" else 0)):
            raise Refused(f"{task}: observed row effects and numeric assignments disagree")
        result[task] = {
            "accepted": accepted, "inserted": inserted, "updated": updated, "unchanged": unchanged,
            "assigned_nonnull_fields": item["assigned_nonnull"], "forecast_snapshot_inserts": item["snapshot_inserts"],
            "fact_result": "COMMITTED_FACT_CHANGES" if inserted + updated else "COMMITTED_FACT_NO_OP",
        }
    return result


def generation_coverage(rows, bounds, successful, result, generation_outcome):
    expected = {}
    current = []
    usable = []
    for row in rows:
        fact_id = row["generation_id"]
        if type(fact_id) is not int or fact_id < 1 or fact_id in expected:
            raise Refused("Generation fact identity is invalid or duplicated")
        expected[fact_id] = row
        percentage = row["percentage"]
        if percentage is not None:
            if type(percentage) not in (int, Decimal) or not Decimal(0) <= percentage <= 100:
                raise Refused("Generation percentage is outside the numeric contract")
            usable.append(row)
        origin = tuple(row[f"origin_{part}"] for part in ("run_id", "operation", "attempt"))
        observed = tuple(row[f"observation_{part}"] for part in ("run_id", "operation", "attempt"))
        if origin != (None, None, None) and any(type(value) is not int or value < 1 for value in origin):
            raise Refused("Generation origin identity is incomplete")
        if observed == (None, None, None):
            if origin in successful or any(row[field] is not None for field in
                                           ("row_effect", "field_effect", "source_path", "observed_percentage")):
                raise Refused("Generation row claims an assignment without current observation evidence")
            continue
        effect = row["field_effect"]
        if (any(type(value) is not int or value < 1 for value in observed)
                or observed not in successful or successful[observed]["task_key"] != "generation"
                or not isinstance(row["source_path"], str)
                or not re.fullmatch(r"/data/[0-9]+/generationmix/[0-9]+/perc", row["source_path"])
                or row["observed_percentage"] != percentage):
            raise Refused("Generation committed field does not match its current receipt observation")
        if effect in ASSIGNMENTS:
            if origin != observed or row["row_effect"] != ASSIGNMENTS[effect] or percentage is None:
                raise Refused("Generation assignment does not match the current receipt and fact")
            current.append(row)
        elif (effect not in {"EQUAL_OBSERVED", "RETAINED"} or row["row_effect"] != "NO_OP"
              or origin in successful):
            raise Refused("Generation unchanged field was misclassified as a current assignment")
    # Reject duplicate/misaligned keys including NULL-valued evidence.
    complete_generation_hours(rows, bounds)
    complete = complete_generation_hours(usable, bounds)
    fresh_hours = complete_generation_hours(current, bounds)
    if bounds is not None:
        observed = [r for r in rows if r["observation_run_id"] is not None]
        if (len(observed) != result["accepted"] or len(current) != result["assigned_nonnull_fields"]
                or sum(r["row_effect"] == "INSERT" for r in observed) != result["inserted"]
                or sum(r["row_effect"] == "UPDATE" for r in observed) != result["updated"]):
            raise Refused("Generation facts and current receipt row effects do not reconcile")
        if generation_outcome == "success" and len(observed) != 18:
            raise Refused("successful Generation did not observe the complete due hour")
    return complete, fresh_hours


def reconcile(ledger, slot, claim, returned, evidence):
    hour, cycle_id, outcomes, successful, attempts_sha = verify_execution(ledger, slot, claim, returned, evidence)
    totals = receipt_totals(ledger, cycle_id, outcomes, successful, evidence["receipts"])
    bounds = ledger.profile.generation_bounds(slot)
    if bounds is not None:
        generation = outcomes["generation"]
        if tuple(tick(generation, name) for name in ("requested_start", "requested_end")) != bounds:
            raise Refused("assessed Generation requested bounds differ from the approved due hour")
    complete, fresh_hours = generation_coverage(
        evidence["generation_rows"], bounds, successful, totals.get("generation"), outcomes["generation"]["outcome"]
    )
    return {
        "profile_sha256": ledger.profile.digest, "deployment_id": ledger.profile.deployment, "slot": slot,
        "hour_utc": utc(hour), "cycle_closed": True, "latch_clear": True, "cycle_id": cycle_id,
        "carbon": outcomes["carbon"]["outcome"], "generation": outcomes["generation"]["outcome"],
        "weather": outcomes["weather"]["outcome"], "attempts_sha256": attempts_sha,
        "fact_effects": totals, "generation_complete_hours_utc": complete,
        "generation_fully_assigned_hours_utc": fresh_hours,
        "displayed_fresh_value_verified": False,
    }, complete


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("profile", type=Path)
    parser.add_argument("profile_sha256")
    parser.add_argument("state", type=Path)
    parser.add_argument("slot", type=int, choices=(1, 2))
    args = parser.parse_args()
    profile = Profile.load(args.profile, args.profile_sha256)
    ledger = AttemptLedger(args.state, profile)
    ledger.check_stop()
    base = args.state / f"slot-{args.slot}"
    claim, claim_sha = read_document(base.with_suffix(".claim.json"))
    returned, returned_sha = read_document(base.with_suffix(".returned.json"))
    evidence, readback_sha = read_document(base.with_suffix(".readback.json"), MAX_READBACK_BYTES)
    gate, complete = reconcile(ledger, args.slot, claim, returned, evidence)
    gate.update(claim_sha256=claim_sha, returned_sha256=returned_sha, readback_sha256=readback_sha)
    durable_json(base.with_suffix(".accepted.json"), gate)
    print(f"Verified slot {args.slot}; Generation complete hours={len(complete)}; displayed fresh value pending")


if __name__ == "__main__":
    try:
        main()
    except Refused as error:
        raise SystemExit(f"Readback stopped: {error}") from None
    except (KeyError, TypeError, ValueError, OSError) as error:
        raise SystemExit(f"Readback stopped ({type(error).__name__})") from None
