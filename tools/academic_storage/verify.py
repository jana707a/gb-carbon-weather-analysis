"""Inspect a published academic snapshot and verify its local integrity."""

import argparse
import json
from pathlib import Path

from model import MAX_BYTES, digest
from parquet_store import manifest_matches, read_tables


def verified_snapshot(root):
    path = root / "manifest.json"
    if path.stat().st_size > MAX_BYTES:
        raise ValueError("Manifest size cap exceeded")
    manifest = json.loads(path.read_text(encoding="utf-8"))
    if manifest["contract"] != "day5-academic-facts-v01":
        raise ValueError("Unknown academic export contract")
    manifest_matches(root, manifest)
    data = read_tables(root)
    if (digest(data) != manifest["logical_sha256"]
            or {name: digest(rows) for name, rows in data.items()} != manifest["datasets_sha256"]
            or {name: len(rows) for name, rows in data.items()} != manifest["rows"]):
        raise ValueError("Snapshot counts or logical fingerprints disagree")
    return manifest, data


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("snapshot", type=Path)
    args = parser.parse_args()
    manifest, _ = verified_snapshot(args.snapshot)
    print(json.dumps({key: manifest[key] for key in ("valid_time_utc", "rows", "files",
                                                     "logical_sha256", "inputs")}, indent=2))
