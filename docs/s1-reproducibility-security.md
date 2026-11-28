# S1 reproducibility and security

The collector is verified on **Linux amd64 with CPython 3.13.18**. S1 prepares the dependency, build and configuration baseline. The ingestion and scheduler source, schema, business keys, time windows and historical decisions are unchanged.

## Image and dependency identities

| Component | Verified input |
|---|---|
| Python | `python:3.13-slim@sha256:7249d5587b78209a006dc4a3b5340678f84ea729239193aa559962cd8c1fce50` |
| PostgreSQL | `postgres:18@sha256:eb63372c1e05c755f55fa30cbd07aecc443676fc6c0fa90b9002d01537841e1a` |
| Verified S1 collector image | `gb-carbon-s1-verification:20261128-r1`, local image ID `sha256:65f4a3c1d17fa33bc6d1dba1a23a89012659115651d258f27fda28c7a5688db8` |
| Core packages | Pandera 0.36.0 with pandas support, pandas 3.1.1, NumPy 2.5.5, requests 2.34.2, psycopg and psycopg-binary 3.3.9 |

`requirements.txt` expresses direct requirements. `requirements.lock` freezes all 21 resolved wheels with their SHA-256 hashes for Linux amd64 and CPython 3.13. Install from the lock with binary-only and hash enforcement. Psycopg uses its binary wheel and packaged libpq 18.6, replacing the floating build-time apt installation of libpq5.

Run the following commands on the documented platform against an authorized isolated version of the source:

```sh
docker build --no-cache --platform linux/amd64 --tag gb-carbon-s1-verification:local .
docker run --rm --network none --read-only --entrypoint python gb-carbon-s1-verification:local -m pip check
```

To refresh the lock, resolve the direct requirements on the selected pinned Python image with pip's `--dry-run --ignore-installed --only-binary=:all: --report` options against the approved public index. Record every resolved wheel's name, version and SHA-256 in the lock. Keep the Pandera pandas extra and Psycopg binary extra on their respective pins. Rebuild without the install cache and compare installed versions, repeat the basic Pandera exercise and recheck application compatibility. Review new base digests and bundled native libraries during dependency updates.

The verified build uses digest-pinned OS layers and makes no apt downloads. A future build still requires the retained base images and access to the referenced wheels or an independently preserved wheel mirror. BuildKit metadata and attestations may differ across builds. The lock is platform-specific. Other platforms or Python versions require their own resolution and review.

## Configuration and isolation

- Copy `.env.example` to a private file for the intended Compose project. Set the relevant password locally. The main and test Compose files require separate password inputs. Blank values fail interpolation. Review exported environment settings before running Compose because shell variables can take precedence over the private file. Do not archive or share resolved Compose output containing real credentials.
- Set `GENERATION_HISTORY_FROM_UTC` to an approved hour in the form `YYYY-MM-DDTHH:00:00Z`. Leave it empty in templates. Select the approved activation boundary for the actual environment. S1 verified valid parsing and rejection of missing, blank, offset-free, nonhour and malformed inputs before DB/HTTP access.
- The collector build context allows only its Dockerfile, lock and runtime Python files. The collector runs as numeric UID/GID 65532, receives only named settings and drops all capabilities with no-new-privileges. Neither Compose file publishes a database port. Main and test volumes/networks are project-scoped. Test validation can render configuration without starting services.
- The init SQL executes only on a fresh PostgreSQL volume. Existing data requires a separately authorized, backed-up migration. A readiness health check indicates service readiness. Authenticated connectivity and permissions require runtime evidence.

## Database responsibilities and remaining acceptance

| Responsibility | Required database access |
|---|---|
| Bootstrap/operator | Own initialization, reviewed migration, roles and backup/restore; restrict credentials to authorized operators. |
| Collector | Dedicated runtime login limited to connector needs: CONNECT, schema usage, reference SELECT and necessary fact/run reads and writes plus relevant identity sequence access. Future restricted quarantine write access depends on the approved design. Keep DDL and role administration with operators. |
| Future analytics reader | Dedicated login with CONNECT, schema usage and SELECT on approved relations only. Deny writes, DDL and private quarantine reads. Day 5 is deferred. |

The current Compose variables retain the existing bootstrap-backed runtime defaults until role creation and grants are separately approved. No runtime role enforcement or database privileges were exercised in S1. Creating and testing roles, backing up PostgreSQL, verifying a restore and running migrations require separate authorization. Inline production Pandera schemas and Carbon transaction changes belong to S2.

## S1 validation and academic traceability

Observed results include a clean wheel-only build, pip dependency consistency, five core imports, lock-to-runtime comparison, a stand-alone Pandera accept/reject check, byte equality for embedded runtime files, cutover guards, synthetic Compose configuration checks and default-deny build-context canaries. The app, scheduler, provider API calls and PostgreSQL services were not run during validation.

This work strengthens **M03–M05**, **M09**, **M17–M19**, **M23/M39**, and **M35/M40/M42** where associated with tooling, container execution, configuration and reproducibility. It contributes evidence to **R1**, **R3**, **R6**, **P2** and **P3**. Integrated Pandera contracts, runtime DB privilege proof and final rubric assessment remain separate.


Git checkout line-ending settings can affect raw worktree bytes and image-layer identity. S1 compared the exact built files with the tested worktree and separately confirmed that the collector and scheduler Git blobs were unchanged.
