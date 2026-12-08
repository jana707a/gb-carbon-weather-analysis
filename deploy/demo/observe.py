"""Persist sanitized Docker lifecycle evidence from an independently started stream."""

import argparse
import hashlib
import json
import os
import re
import sys
from pathlib import Path

MAX_EVENT_BYTES = 131072
MAX_EVENTS = 30000
MAX_EVIDENCE_BYTES = 8 * 1024 * 1024
RESOURCE_TYPES = {"container", "image", "network", "volume", "daemon"}
ATTRIBUTES = {"name", "image", "type", "container", "driver", "com.docker.compose.project",
              "com.docker.compose.service", "com.docker.compose.network", "com.docker.compose.volume"}


def safe_text(value, limit):
    if not isinstance(value, str) or not re.fullmatch(r"[A-Za-z0-9.:_/@ -]{1," + str(limit) + "}", value):
        raise ValueError("unexpected sanitized event identity")
    return value


def project(event):
    timestamp = event["timeNano"]
    if type(timestamp) is not int or not 0 < timestamp < 2**63 or timestamp // 10**9 != event["time"]:
        raise ValueError("inconsistent Docker event timestamp")
    event_type = event["Type"]
    if event_type not in RESOURCE_TYPES:
        return None
    actor = event["Actor"]
    attributes = actor.get("Attributes", {})
    return {
        "type": event_type, "action": safe_text(event["Action"], 96),
        "id": safe_text(actor["ID"], 160), "time_nano": timestamp,
        "attributes": {key: safe_text(value, 160) for key, value in attributes.items() if key in ATTRIBUTES},
    }


def record(target, evidence):
    payload = (json.dumps(evidence, sort_keys=True, separators=(",", ":")) + "\n").encode("utf-8")
    target.write(payload)
    target.flush()
    os.fsync(target.fileno())
    return payload


def observe(stream, directory, since, anchor):
    total = 0
    count = 0
    digest = hashlib.sha256()
    saw_anchor = False
    with (directory / "lifecycle.jsonl").open("xb") as output:
        while raw := stream.readline(MAX_EVENT_BYTES + 1):
            if count >= MAX_EVENTS or len(raw) > MAX_EVENT_BYTES or not raw.endswith(b"\n"):
                raise ValueError("Docker event evidence exceeded its parse bounds")
            row = project(json.loads(raw))
            if row is None:
                continue
            if row["time_nano"] < since:
                raise ValueError("event fell before the requested replay cursor")
            if total > MAX_EVIDENCE_BYTES - MAX_EVENT_BYTES:
                raise ValueError("durable lifecycle evidence exceeded its size bound")
            payload = record(output, row)
            digest.update(payload)
            total += len(payload)
            count += 1
            if not saw_anchor and (row["type"], row["action"], row["id"], row["time_nano"]) == anchor:
                with (directory / "lifecycle.ready.json").open("xb") as ready:
                    record(ready, {"since_nano": since, "anchor": row, "first_segment_sha256": digest.hexdigest()})
                saw_anchor = True
    # EOF is never proof of uninterrupted capture. Correlate this digest and
    # count with the host process status, durable baseline and boundary records.
    with (directory / "lifecycle.eof.json").open("xb") as result:
        record(result, {"anchor_observed": saw_anchor, "records": count, "bytes": total, "sha256": digest.hexdigest()})
    return saw_anchor


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("output", type=Path)
    parser.add_argument("--since-nano", required=True, type=int)
    parser.add_argument("--anchor-time-nano", required=True, type=int)
    parser.add_argument("--anchor-type", required=True, choices=sorted(RESOURCE_TYPES))
    parser.add_argument("--anchor-action", required=True)
    parser.add_argument("--anchor-id", required=True)
    args = parser.parse_args()
    try:
        anchor = args.anchor_type, args.anchor_action, args.anchor_id, args.anchor_time_nano
        if not 0 < args.since_nano <= args.anchor_time_nano:
            raise ValueError("invalid replay cursor or anchor")
        if not observe(sys.stdin.buffer, args.output, args.since_nano, anchor):
            return 1
    except (ValueError, OSError, KeyError, TypeError) as error:
        print(f"Lifecycle recorder stopped ({type(error).__name__})", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
