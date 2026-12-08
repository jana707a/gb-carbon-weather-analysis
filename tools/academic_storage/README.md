# Academic storage demonstration

This on-demand tool exports three committed PostgreSQL fact datasets and three lookups.
PostgreSQL remains canonical and Metabase continues to serve PostgreSQL. The comparator is
PostgreSQL 18.7 versus the Apache Parquet file format read by PyArrow 22.0.0, not two DBMSes.

The 48-hour instructor approval concerns forecast scope. The actual I03 collection was six
scheduled starts in the approved 3 December window. Rolling forecast origins yielded a union
that extends across three UTC dates. The export's **72-hour valid-time envelope**
`[2026-12-03T00:00Z, 2026-12-06T00:00Z)` includes those committed keys without implying
72 hours of collection, 72 hours of forecasts from any one response, or 72 hours of observed
Actuals. Generation has narrower operational coverage. NULL Actuals remain NULL.

## Build and export

Windows export uses CPython 3.12 amd64 and the local hash-pinned dependencies. The comparator
uses the separate Linux amd64 CPython 3.13 image definition in this directory. Neither changes
the collector. Install with `pip --require-hashes --only-binary=:all: -r requirements.lock`
into an isolated environment. Use a separate output directory outside the checkout and protect
it in the same way as the retained academic evidence.

```powershell
pwsh -NoProfile -File tools/academic_storage/export-central.ps1 -Python <python.exe> -Dependencies <dependency-directory> -Output <new-snapshot-path>
python -B tools/academic_storage/verify.py <published-snapshot-path>
```

The launcher checks the retained ACLs and accepted recovery baseline identity. The Python
exporter verifies the running PostgreSQL image, container ID and unpublished port. It uses
one connection and a read-only repeatable-read snapshot, one identity SELECT and two bounded
data SELECTs. Boundaries and column lists in the second extraction were authored separately.
Both sets are normalized to exact decimal scales, microsecond UTC timestamps and declared scalar
types before comparison. The command caps the aggregate at 1,200 typed rows, 4 MiB of output
and a 60-second deadline. Individual statements use a five-second timeout. A failed staging
directory is diagnostic evidence and is not a published snapshot.

Lookup datasets occupy their own dataset directories. Facts use `dataset=<table>/utc_date=YYYY-MM-DD/`.
The manifest records omitted empty fact dates, physical checksums, canonical logical fingerprints
and evidence references. Existing AC08 and M006 receipt evidence remains protected. The manifest
identifies representative provenance evidence without treating all rows as assigned by the same run.
Use `verify.py` offline to inspect partitions, exact typed arrays and the logical result. It does
not query PostgreSQL. The export itself verifies against the independent database extraction.

## Isolated comparison

Use the dedicated Compose project `gbcw-academic-storage`, an ACL-restricted scratch-only
password file and a verified snapshot mounted read-only. Set `ACADEMIC_SNAPSHOT_DIR` and
`ACADEMIC_SCRATCH_PASSWORD_FILE` to those paths. Provision only the declared internal network
and dedicated volumes. Refuse an existing trial target. Build the runner separately with the
pinned Python base. Both services then use only the internal scratch network, with no published
ports, Docker socket, production credential, or central mount.

```powershell
docker --context desktop-linux compose -f tools/academic_storage/compose.yaml build academic-runner
docker --context desktop-linux compose -f tools/academic_storage/compose.yaml up -d --wait --wait-timeout 45 --no-build academic-db
docker --context desktop-linux compose -f tools/academic_storage/compose.yaml run --rm --no-deps academic-runner
```

Use explicit reviewer approval for central export, dependency acquisition, scratch provisioning
and comparison execution. There is one bounded benchmark invocation and no automatic retry.
The runner has a 180-second deadline and a five-second database statement timeout. It checks
database identity and PostgreSQL durability settings before writes. It uses three scratch
schemas with typed columns, primary/foreign/unique keys and time indexes. Timing excludes
schema creation and input extraction. The independent expected read results come from the
verified input, and scratch result parity and size share four extra readbacks.

Materialization measures COPY through COMMIT, or Arrow serialization, file flush and staged
manifest creation. Verification is measured separately. Verified-ready includes the checks
and, for full Parquet materialization, the publish rename. The correction compares one keyed
UPDATE with one replacement of the affected partition in a disposable copy. The replacement
and manifest refresh are separate operations, so this case has no DBMS-equivalent publication
guarantee. Both data stores use dedicated Docker volumes. Report allocation versus file bytes
without WAL, filesystems and timing boundaries. PyArrow uses ZSTD level 3, no dictionary, and
single-thread query reading. PostgreSQL times include its local internal-network client
overhead. The sessions alternate store order and do not reset caches. These are small,
descriptive measurements and establish no general superiority. J-R7, B01 and A14 are context.

For I08, trigger the permitted export, open an actual dataset/date partition and its manifest,
and inspect a retained fact key and its established source/run evidence. This is the file
inspection limb of P2. The separately authorized pipeline, lineage and AC11 live
demonstrations remain distinct. AC04 remains PARTIAL: select dates in the calendar and verify
both displayed bounds before applying. The native widget can silently normalize invalid text.
