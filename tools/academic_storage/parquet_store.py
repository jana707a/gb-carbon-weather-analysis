"""Write and independently read the small, immutable academic snapshot."""

import hashlib
import os
from pathlib import Path

from model import MAX_BYTES, MAX_ROWS, SPECS, columns, normalize


def schema(name):
    import pyarrow as pa

    def dtype(kind):
        kind = kind.rstrip("?")
        if kind.startswith("d"):
            return pa.decimal128(*map(int, kind[1:].split(".")))
        return {"i16": pa.int16(), "i64": pa.int64(), "s": pa.string(),
                "t": pa.timestamp("us", tz="UTC")}[kind]

    return pa.schema([pa.field(col, dtype(kind), nullable=kind.endswith("?"))
                      for col, kind in columns(name)])


def partitions(name, rows):
    key = SPECS[name][2]
    by_date = {}
    for row in rows:
        date = row[key].date().isoformat() if key else None
        by_date.setdefault(date, []).append(row)
    return by_date


def write_tables(root, data):
    import pyarrow as pa
    import pyarrow.parquet as pq

    size = 0
    inventory = []
    for name, rows in data.items():
        for day, group in sorted(partitions(name, rows).items()):
            folder = root / f"dataset={name}"
            if day:
                folder /= f"utc_date={day}"
            folder.mkdir(parents=True, exist_ok=True)
            file = folder / "part-000.parquet"
            with file.open("xb") as stream:
                pq.write_table(pa.Table.from_pylist(group, schema(name)), stream,
                               compression="zstd", compression_level=3,
                               use_dictionary=False, version="2.6")
                stream.flush()
                os.fsync(stream.fileno())
            size += file.stat().st_size
            if size > MAX_BYTES:
                raise ValueError("Parquet byte cap exceeded")
            inventory.append({"path": file.relative_to(root).as_posix(), "rows": len(group),
                              "bytes": file.stat().st_size,
                              "sha256": hashlib.sha256(file.read_bytes()).hexdigest()})
    return inventory


def read_tables(root):
    import pyarrow.parquet as pq

    files = sorted(root.rglob("*.parquet"))
    if sum(file.stat().st_size for file in files) > MAX_BYTES:
        raise ValueError("Parquet byte cap exceeded")
    data = {name: [] for name in SPECS}
    for file in files:
        parts = file.relative_to(root).parts
        name = parts[0].removeprefix("dataset=")
        if parts[0] != f"dataset={name}" or name not in SPECS or file.name != "part-000.parquet" or file.is_symlink():
            raise ValueError("Unexpected snapshot member")
        date_col = SPECS[name][2]
        if len(parts) != (3 if date_col else 2):
            raise ValueError("Unexpected partition path")
        reader = pq.ParquetFile(file)
        if not reader.schema_arrow.equals(schema(name), check_metadata=True):
            raise ValueError(f"{name}: Arrow schema differs")
        if reader.metadata.num_rows > MAX_ROWS - sum(map(len, data.values())):
            raise ValueError("Parquet row cap exceeded")
        rows = reader.read().to_pylist()
        if date_col and any(parts[1] != f"utc_date={row[date_col].date().isoformat()}"
                            for row in rows):
            raise ValueError(f"{name}: UTC partition differs from typed row")
        data[name].extend(rows)
    return normalize(data)


def manifest_matches(root, manifest):
    members = {entry["path"]: entry for entry in manifest["files"]}
    actual = {f.relative_to(root).as_posix(): f for f in root.rglob("*.parquet")}
    if (len(members) != len(manifest["files"]) or set(actual) != set(members)
            or sum(f.stat().st_size for f in actual.values()) > MAX_BYTES):
        raise ValueError("Manifest file inventory differs")
    for path, file in actual.items():
        entry = members[path]
        if file.stat().st_size != entry["bytes"] or hashlib.sha256(file.read_bytes()).hexdigest() != entry["sha256"]:
            raise ValueError("Manifest file integrity check failed")
