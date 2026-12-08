# Isolated supervised demonstration

Stage B supplies an offline-reviewed profile, request guard, independent readback and
lifecycle recorder. A dated live profile, provisioning, credentials, image operations,
provider requests, and the presentation are separate approvals.

## Timing and accounting

Use a future UTC hour H within the dashboard's supported 2026 Date horizon. The
preferred profile grants a preparation opportunity at H+10:00 through H+12:59
and one assessed opportunity exactly one hour later. The one-slot fallback uses
only the first interval. Profile expiry is after the last admission interval and
no later than that hour's H+15:00. Dispatch ends at the earliest of H+15, the
approved expiry and five minutes from the actual trigger. An in-flight database
transaction is reconciled before shutdown. The deadline guards new HTTP dispatch,
not forced termination during a possibly unresolved commit.

| Slot | Carbon | Generation | Weather | Total logical | Max attempts |
|---|---:|---:|---:|---:|---:|
| Preparation / fallback | 1 | 0 | 3 | 4 | 8 |
| Assessed opportunity | 1 | 1 | 3 | 5 | 10 |
| Preferred total | 2 | 1 | 6 | 9 | 18 |

UTC cutover equals H. The first Generation outcome must be NOT_DUE and have no
dispatch. The assessed requested bounds are [H,H+1), and usability requires
both half-hours for each of nine fuels. Eligible provider data may be absent,
partial, or NULL. A successful HTTP response alone cannot close that limb.
Carbon → Generation → Weather uses the existing failure and dependency rules.
One retry is available per retryable logical request. Provider throttling,
Retry-After, unknown dispatch, lost evidence, incorrect endpoint, missed admission,
wrong date, failed prerequisite or unresolved latch blocks continuation.

Run one supervised process per slot. There is no scheduler, catch-up, restart
policy or automatic rerun. STOP blocks further dispatch. Keep recording approved
terminal evidence. Synchronous observation and the provider timeout are not a
hard process-kill mechanism.

## Deployment preflight to review before a live approval

1. Select a clean isolated target from the frozen release reproduction procedure.
   Record actual names, IDs, candidate and Docker image digests, Docker context,
   backend and egress attachment, free non-overlapping subnets and unused
   loopback port. The container runs non-root with a read-only root filesystem,
   no published ports, no Docker socket, and only the required project backend
   and separate provider egress. Mount final demo source and profile read-only,
   the dedicated protected credential read-only and a fresh bounded private
   evidence directory read-write. Verify no protected resource on either network.
2. Record the deployment UUID of each protected Day 5/rehearsal deployment. Capture
   and hash the full protected-resource baseline before provisioning, including
   benchmark infrastructure. Start the independent lifecycle observer first.
   Provisioning must not proceed until the stream and expected daemon are verified.
3. In the demo database, verify login, database, fresh scope, collection lock,
   unique deployment UUID, history false, clear latch, and separate collector,
   app and BI credentials. Configure the DB DNS alias as the demo project name
   plus "-db" on the private backend. Keep the app and PostgreSQL naming inside
   separate namespaces from every protected resource. Never copy protected
   credentials or operational state.
4. Copy the final approved profile bytes to a read-only mount at a path known
   to the operator. It is a UTF-8 JSON object with project, deployment_id,
   protected_deployment_ids, first_hour_utc, slots, end_utc and history_enabled.
   Require the exact agreed SHA-256. The first hour and expiry use
   YYYY-MM-DDTHH:MM:SSZ. Use slots 1 or 2 and history_enabled false. The project
   must match gbcw-demo plus a hyphen and 3–24 lowercase alphanumeric characters.
   Bind GBCW_DEMO_PROJECT to that exact name. First use the profile-check mode
   of run.py without --execute. Profile mode does not authenticate or use HTTP.
5. Once separately authorized, launch the guarded entry point in the verified
   container with PYTHONPATH=/app, the protected ASCII collector password at
   /run/demo-password and state at /demo-state. Run the mounted run.py with the
   profile, --profile-sha256 and --execute, once at the admitted time. Use the
   same verified source bytes, policy and state location for every step. Do not
   run historical collect-control or apply historical V07 slots to the new demo.

## Independent readback and release evidence

Read the single sanitized JSON result with psql -X -w -q -At against the demo
project DB via its existing protected bootstrap-login mechanism. Pass
trigger_utc and deadline_utc from the claim to readback.sql. Use a bounded host
wait and the script's five-second PostgreSQL statement timeout. Save the one
result create-only as slot-N.readback.json. Verify that file's readback hash and
run accept_readback.py with the approved profile, its SHA-256, state directory and
N. It matches each dispatch by slot/category/attempt and its actual decoded HTTP response
digest. PostgreSQL independently recomputes the M005/M006 receipt seal over the
original database JSONB serialization. Compare that seal to the stored receipt
seal and compare the response digest only to the receipt binding and transport
digest for the same run, operation and attempt. The readback emits allowlisted
projections, not source bodies or private receipt documents. This verifies the
trusted isolated database's sealed readback against the durable transport ledger;
it is not an offline recomputation from a redacted document.

Reservation and SQL call time must precede the approved deadline. Response,
validation, database commit and process return may legitimately follow it.
Use the exact claim trigger/deadline with microseconds and the isolated stack's
common UTC clock. Timestamp discrepancies stop the gate instead of being
concealed by a tolerance.

Keep three results separate. Terminal execution with an exact receipt may be a
fact no-op, which can still insert Carbon forecast snapshots. Current non-NULL
assignments require insert/change decisions and matching persisted field origins
and values. Displayed fresh evidence requires a captured card result compared
by UTC, key and value with the exact contributors in this slot's verified
readback. The gate never claims the display itself. For the Generation due hour,
retain all 18 half-hour/fuel percentages and label independent eligibility,
current assignment, prior/unchanged provenance and missing rows separately.
A full hour mixing prior and current values is not a fully new hour. A valid
partial Generation result retains the physical run status success while
recording the independent task outcome partial.
Capture the claims, completion indicators, ledger, committed facts and field
origin evidence separately. The historical V07 dashboard stays attached to
its fixed reference slots for reproduction. The isolated readback owns the demo
window classification. Never infer a V07 slot mapping from a manual trigger.

The preparation gate must pass before the second trigger. Accept_readback records
a scoped technical acceptance bundle for the observed outcome. An assessed run
with no complete eligible hour demonstrates the observed limited result and
does not meet the complete Generation opportunity. The observer and an
independent reviewer reconcile new facts versus preparation data and distinguish
live retrieval, retained references, and synthetic quarantine evidence.
Use only the separately approved AC11 fixture in a separately isolated context.
A fallback using retained data is explicitly labelled and does not demonstrate
live retrieval or fabricate missing observations.

## Observer and image verification

Run observe.py in its own host process alongside the reviewed Docker context's
bounded lifecycle event stream, independent of setup and verification processes.
The input is one Docker JSON event per line with integer time and timeNano.
Establish readiness using an independently verified daemon event anchor and
the create-only lifecycle.ready.json written only after matching its exact
resource, action and nanosecond timestamp. Require the observer and producer to
remain active. A cached readiness file, a process handle, or a mere idle stream
is insufficient. Before approval confirm how this target yields a fresh anchor
or equivalent verified Engine stream acknowledgement. If unavailable, stop
before setup and report this specific dependency.

Record independent producer/observer exit and timestamps, stream cursor,
snapshot hashes, verified milestones immediately, controller shutdown and
final protected comparisons. Require confirmed event coverage from before
provisioning until final checks. On interruption preserve and hash segments
and backfill only from a legitimate source with precise coverage bounds.
Matching resource snapshots cannot prove continuous coverage. Historical
M42 v01 and v02 gaps remain historical. Event receipts and raw dashboard
semantic readbacks are stored separately with ACLs and reviewed redaction.

The collector image is built from the pinned base and lock and contains
ingest_data.py, run_hourly.py, validation_schemas.py, ingestion_metadata.py and
fetch_retry.py. Stage B does not change their bytes or the lock or Dockerfile.
At the future preflight require platform amd64, the accepted OCI
index / platform manifest / config relationship, and exact copies of the built
files and lock from the image against the final approved source inventory.
Verify mounted demo and dashboard script hashes separately. A changed image
input or unverifiable image is a stop for a separately reviewed pinned build;
these offline tests are not build or runtime evidence.

## Offline verification

From the isolated copy run python -B tools/stage_b/test_offline.py. No database,
HTTP client or Docker service is needed for those tests. Review the same
source, output baselines and permitted operations before granting access.

## Halted-run diagnostic

After a stop, retain the original claim, HALTED or STOP, attempts ledger and
optional stop-recording acknowledgement. Do not clear the stop files to run
the normal acceptance helper. With separately approved read-only access to the
same isolated deployment, use the validated claim's trigger and deadline with
failure_readback.sql and the same protected bootstrap login as successful
readback. Store the single bounded result as slot-N.failure-db.json. Run
failure_readback.py PROFILE PROFILE_SHA256 STATE N to create
slot-N.failure.json. Without a saved database result the diagnostic stays
unverified for database outcomes and quarantine. It has no success output
path, performs no SQL itself, and does not resume a collector.

The database attempt is opened by the frozen fetcher before its provider GET.
Confirmed refusal before reservation and a durably recorded stop-triggering
response can defer that exact attempt through the existing managed recording
call. The latter preserves the actual HTTP status, UTC receipt timestamp and
digest of the response body bytes returned by Requests. It never supplies
that body to analysis. A stop after reservation or a database write without a
confirmed return requires independent reconciliation. In these cases the
successful readback gate remains closed and an attempt charge is not reused.

The stop record binds the deployment, claim, slot and managed attempt to the
ledger digest when available. A missing file counts as witnessed fresh absence
only on slot one, with absence verified both before dispatch and at the
pre-reservation refusal. Unavailable, invalid and mismatched evidence cannot
establish absence. On slot two the retained preparation ledger prefix must
reconcile with the prior acceptance evidence. Pending reservations retain
their charges and do not allow retries.

For a stop-triggering HTTP response, the exact call and receipt instants in
the stop observation must match the database observation. The latter also
matches the ledger completion. Ordinary responses retain their distinct
sampling times and chronological checks. The SQL reports effective read-only
mode, repeatable-read isolation and its five-second timeout. A complete,
consistent snapshot can establish terminal tasks and clear latch. It cannot
establish that a particular close transaction was successfully committed.
