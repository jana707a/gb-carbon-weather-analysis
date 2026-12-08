# Clean Day 5 reproduction

Run this sequence once on a separately approved clean target. The proof target is an empty serving stack with the frozen configuration. Existing central state, live collection, restart persistence and benchmark results have separate evidence.

## Prerequisites

Use PowerShell 7.4+, Docker Engine 28+ in Linux amd64 mode, Compose 2.33.1+, and at least 5 GiB of free Docker and host disk. The Windows bootstrap uses the desktop-linux context, fixed Day 5 identities and loopback port 5305. Verify the target engine and that its relevant project, container, network and volume names, secret directory and port are unused. Check 10.251.53.0/28 and 10.199.253.0/28 against Docker allocations and host routes. Before any separately approved academic scratch provisioning, check 10.251.54.0/28 too.

- [Day 5 Compose](../../../compose.day5.yaml) pins PostgreSQL 18.7 and Metabase OSS v0.65.7 by digest for linux/amd64. Verify the Metabase build begins with a56b944.
- The [collector Dockerfile](../../../Dockerfile) pins Python 3.13-slim and installs [requirements.lock](../../../requirements.lock) with required hashes.
- The academic tools use a separate [Dockerfile](../../../tools/academic_storage/Dockerfile) and [lockfile](../../../tools/academic_storage/requirements.lock).
- Create fresh credentials and the encryption key outside the checkout in the protected target directory. Pull only missing pinned images.

## Installation order

1. Build the pinned collector image for release verification and keep it stopped.
2. Run `pwsh -NoProfile -File deploy/day5/bootstrap.ps1` once on the clean target. It sets up the project schema, migrations and roles, and the separate persistent Metabase application database. See the [SQL/Compose equivalents](../../../deploy/day5/README.md).
3. Verify the reader and application identities, effective grants, separate application database and JDBC. Bootstrap already applies the schema, M001–M006 and [access.sql](../../../deploy/day5/access.sql). Do not repeat them after a successful bootstrap.
4. Run `pwsh -NoProfile -File analytics/day5/v01/configure-metabase.ps1` once for the 15 baseline cards and three filters.
5. Install the [V07 serving view](../../../deploy/day5/v07-serving-proposed.sql) once as the clean target's bootstrap owner, following the [V07 install instructions](../../../analytics/day5/v01/V07_SERVING_PROPOSAL.md). Use that target's own deployment UUID, disabled history and clear latch. Use six pending slots starting `2026-12-03T08:10:00Z`, with Generation cutover `2026-12-03T08:00:00Z`, for the reference probes. These are inert view inputs.
6. Run `pwsh -NoProfile -File analytics/day5/v01/configure-metabase.ps1 -OperationalV07Only` once for the three operational questions and four native [Weather attribution cards](WEATHER_ATTRIBUTION.md). Expect pending outcomes and absent successful observations.

For an explicitly selected manual initialization route only, apply [schema.sql](../../../schema.sql), the migrations below in order and then [access.sql](../../../deploy/day5/access.sql). Use the [Day 5 manual instructions](../../../deploy/day5/README.md) for owner, role and database setup. Keep the bootstrap and manual routes separate.

| Order | Migration |
|---|---|
| M001 | [001_ingestion_metadata.sql](../../../migrations/001_ingestion_metadata.sql) |
| M002 | [002_ingestion_grants.sql](../../../migrations/002_ingestion_grants.sql) |
| M003 | [003_fetch_execution.sql](../../../migrations/003_fetch_execution.sql) |
| M004 | [004_carbon_reconciliation.sql](../../../migrations/004_carbon_reconciliation.sql) |
| M005 | [005_executed_lineage.sql](../../../migrations/005_executed_lineage.sql) |
| M006 | [006_generation_weather_lineage.sql](../../../migrations/006_generation_weather_lineage.sql) |

## Candidate byte identity

The frozen base is `b7f06ebb805ebb0c17d454b7f52e905f01e5a794`. Preserve canonical LF blobs for a clean checkout. The original Windows release also retained seven CRLF working-byte pins. For these seven files the two form-specific hashes and the inherited Git blob are independently verifiable. Only CRLF→LF is the accepted normalization. Check both expected forms where used and reject any other change.

| Path | Windows byte SHA-256 | Canonical LF SHA-256 | Inherited Git blob |
|---|---|---|---|
| `migrations/001_ingestion_metadata.sql` | `d6172a5b73a0900812e6bdf0601ce6f878796e949bc5c2aa57d747cd4b31393b` | `01573cfd5cf32dd6c615fbc67be13f053ddc85b017f1b1a1c45b3a3c0dff02f8` | `5146acf418a6f51e8935bf00ad279d17b374f291` |
| `migrations/002_ingestion_grants.sql` | `5ca3285bcd7ba256c92f0e92099db0643cb348fa06b0c4c5b8441d9a2d563bad` | `8cb2332b180f11bb765654c616672991d36facd382e817a0094abc7482e7b62a` | `7ca9d78049655e9a151748e437426e5174e55b6d` |
| `migrations/003_fetch_execution.sql` | `2b2796c2aa8b378e2656b67357a662f47faed608e7d60a9031d32012f2c29d6b` | `aa33f122d8bf38df0c40993e541abe7cc8b7197cdfce243b1d35028753d03352` | `c75b4d5653f3494408c09b9eef0ce571fea7c467` |
| `migrations/004_carbon_reconciliation.sql` | `3992a6dce306ea11b10be14ea64b1926384308cdce602cf1862b3dcd1356c4cc` | `2f88d28fd9ca57734ff03bab6fcc6314bf6f2d624ad8f5c48e3b58c8688014f3` | `2b218f7571f4ed1cfc202bf23f39731be1e3c3a9` |
| `migrations/005_executed_lineage.sql` | `654842701aa65e2744f35254730e5ddc0e34a59e7f9442f6d88ad1f522be7085` | `050b3d45465df4b2fb7398fcfb55d4cfd4386a2680d1984b7b23ef03b615a7d7` | `074c1275de65ba6e4277a95b70a971fee03a55c9` |
| `migrations/006_generation_weather_lineage.sql` | `3b906c268299eef4621e0385f64e706a46cea6c7c8f3823930255f4373b95a4c` | `0913bab35262ac4ab595631ea296e43dd44f9862411e45b9d68b962a74021195` | `51fbeb730451a2bd8d53c4e8f3352e9043a0177d` |
| `schema.sql` | `bf7de8aebf778dd08e39f141778b118f3423543dd0fc82cf32071d3af30787e0` | `4863e22b1f6d66d975afb9ab5bc52683e5feef6d7be8e087cf74d32d4f97dc5a` | `39418d358536c68b173e79e0bc3d5130b60dc805` |

The measured rehearsal used the same Docker engine with separate resources, not an independent engine. Preserve the exact adapter transformations, image identity records and allowed topology for that target. A clean deployment target needs its own collision checks and private credential material. Verify pinned source against the actual image inventory before relying on an existing build. The independent observer and protected resource comparisons in the [demo instructions](../../../deploy/demo/README.md) are required for any newly approved evidence-complete rehearsal.

## Readback

Verify resolved images, app and analytics connectivity, effective privileges, PostgreSQL without a published port, and loopback-only Metabase. Verify 18 analytical questions, four Weather attribution cards with the two linked destinations, three filters, native SQL, visual settings, placements, mappings, defaults and the J02 cutoff by semantic identity. Fresh IDs can differ. Verify empty facts and expected pending results. Reconcile the live catalog against the [ERD](ERD.md).

Stop on collision, drift, partial initialization or ambiguous write. Preserve the diagnostic state. Repair and any future collection require their own approval.
