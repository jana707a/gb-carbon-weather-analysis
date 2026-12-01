# Storage and performance evidence

Great Britain Carbon Intensity and Weather Data Analysis  
J-R7 technical report | Jana | Repository documentation derived from the accepted J-R7 v01 handoff | 1 December 2026

## Bounded live collection

The retained evidence answers three distinct questions. The live cycle quantifies incoming data and the observed change in database storage. The B01 pilot times one protected insert transaction on synthetic Carbon data. The A14 series characterizes client latency for a fixed synthetic analytical SELECT. Each answers its own question under the conditions recorded below.

On 30 November 2026, the bounded collector cycle recorded five HTTP 200 responses and **20,213 B** of decoded response bodies. The dispatch, HTTP and body log records align one-to-one with five first-attempt receipts. The pinned retry implementation disables redirects. No retry or redirect appears in the retained cycle. The logged body fingerprints agree with the receipt fields. The live bodies themselves were unavailable for byte-level rehashing. The durations in the collector log and derived response table describe individual HTTP responses. The weather bodies were decoded from deflate. Decoded bytes exclude transport overhead and can differ from wire payload bytes. [L1, P1]

![Figure 1. Recorded decoded response sizes](figures/01_live_response_sizes.png)

| Source | Evidence from the bounded cycle |
|---|---|
| Carbon Intensity | 97 raw periods, including one left-touch boundary period. The requested window had 96/96 eligible periods, 96 forecasts and one accepted actual. Readback contained 96 fact rows and 96 forecast snapshots. |
| Generation Mix | 4/4 eligible half-hour periods with one outside record ignored. Readback contained 36 fuel-mix rows. The retained coverage check reported percentages within the configured band. |
| Open-Meteo | 48/48 forecast hours at each of three sites. Readback contained 144 hourly rows. The provider returned model grid coordinates, which differ slightly from some requested locations. |

All three tasks reported success. Readback counted serving origins of 193 for Carbon facts, 96 for Carbon snapshots, 36 for Generation and 720 for Weather. Those are origin counts, alongside the table counts above. The retained readback does not establish insert deltas for all four live relations. Historical ingestion was disabled, and this cycle establishes coverage only for these bounded forward and generation windows. [L1]

---

## Database growth and the B01 insert pilot

PostgreSQL size functions report database and relation disk use in bytes. Relation totals include table storage with TOAST and attached indexes. The before/after differences describe observed allocation over each evidence window. They do not establish per-row costs, physical I/O, compression, WAL growth or full-volume growth. [PG1, PG2]

| Evidence window and scope | Before (B) | After (B) | Change (B) |
|---|---:|---:|---:|
| Live cycle, whole database | 9,238,207 | 9,860,799 | +622,592 |
| Live cycle, four fact/snapshot relations with indexes | 98,304 | 253,952 | +155,648 |
| B01 pilot window, whole database | 9,295,551 | 9,598,655 | +303,104 |
| B01 pilot window, 21 project relations with indexes | 565,248 | 860,160 | +294,912 |

![Figure 2. Database growth accounted for within measured relation scopes](figures/02_storage_growth.png)

The four live relations account for 25.0% of observed database growth, leaving **466,944 B** unattributed. In B01, the 21-relation inventory accounts for 97.3%. Its growth consists of **139,264 B** in tables including TOAST and **155,648 B** in indexes, leaving **8,192 B** unattributed. Those two inventory scopes differ. The same 21 relation identities and types were present at both captures. The inventory change spans metadata and other work around the timed writer transaction. [L2, B1–B2]

### One committed protected write

B01 used a fresh isolated target and a 5,722 B decoded synthetic fixture with 48 contiguous half-hour records against a 96-period request. Coverage was 48/96 and the expected outcome was PARTIAL. Generation and Weather were skipped. Whole-table readback moved from 0 to 48 Carbon fact rows and 0 to 48 snapshots. The receipt and the persisted rows agree on 48 inserts of each kind, zero updates or no-ops, and 144 field origins across 48 receipt records. A synthetic HTTP response supplied the fixture. [B1–B2]

The single valid pilot measured **30,150,592 ns (30.150592 ms)** with zero warm-ups. The writer read a monotonic clock just before transaction context entry and immediately after successful COMMIT acknowledgement. It included protected writes and lineage. Fixture acquisition, decoding, subsequent readback and before/after storage observations fall outside that interval. The observed condition was one client with no cache reset. A distribution, stable throughput and production storage growth cannot be estimated from this sample. [B1–B2, P2, PY, PS1]

---

## A14 analytical SELECT

SQL-01A selected forecast snapshots collected strictly before 09:00 UTC on 1 January 2026 for four expected half-hour periods from 10:00 to 12:00 UTC. The synthetic starting-state readback had 2 source rows, 4 Carbon facts and 3 snapshots. There were two matched forecast/current-actual pairs, one selected forecast with a null actual, and one target period with no pre-cutoff snapshot. Overall coverage was **2/4 (50%)** and selected-snapshot cohort coverage was **2/3 (66.67%)**. Forecast and fixture baseline each had **10.00 gCO₂/kWh MAE** across the same two pairs. The chosen forecasts and supplied baseline values coincide for those pairs. Collection time is a lead-time proxy, and the query uses the current stored actual. The fixture exercises SQL semantics with limited eligibility and offers no estimate of real forecast accuracy. [S1–S4]

The retained campaign used one sequential reader session and one REPEATABLE READ, READ ONLY snapshot, UTC, and `prepare=False`. The client timer surrounded execute and complete `fetchall` materialization. Serialization, comparator and EXPLAIN were outside the sample boundary. All 23 attempts returned four rows and matched the Oracle. Three warm-ups had recorded durations and were excluded from the measured statistics. No cache reset was recorded. [S1–S3, PY, PS2]

![Figure 3. Sequence of 20 measured SELECT client latencies](figures/03_select_latency.png)

| Measured n | Mean (ms) | Median (ms) | Min (ms) | Max (ms) | P95 (ms) | Sample SD (ms) |
|---:|---:|---:|---:|---:|---:|---:|
| 20 | 3.296693 | 3.320152 | 1.964201 | 8.659225 | 4.100720 | 1.461438 |

Statistics were calculated from integer nanoseconds before unit conversion. P95 uses nearest rank, the ceiling of 0.95 × n, so it is the 19th sorted value here. Sample SD uses n − 1. Measured attempt 19 was the maximum and passed the checks. Its cause is unresolved. Small-sample P95 describes this sequence only. [S1]

The separate instrumented EXPLAIN reported **0.981 ms planning** and **0.354 ms execution** in the same snapshot. The root Sort returned four rows in one loop with 10 shared hit blocks, zero shared reads and zero temporary blocks read or written. EXPLAIN execution and client execute-through-fetch durations describe different boundaries. Shared-buffer hits from the plan do not identify the cause of any individual client trial. [S1, PG3]

---

## Provenance, controls and the comparison decision

### Conditions and evidence strength

The two synthetic cases used PostgreSQL 18.7, CPython 3.13.18 and Psycopg 3.3.9 on Linux/amd64 under WSL2, in separate scoped targets. The B01 writer probes record `fsync`, `synchronous_commit` and `full_page_writes` enabled before and after the measured transaction. The cache state was unverified. The A14 run used a read-only session; the SELECT evidence identifies Docker Engine 29.9.3 under Docker Desktop. The team reported 14 logical CPUs and 8,045,002,752 B (about 7.49 GiB) of available Docker memory, not exclusive workload resources. CPU model, background workload, per-query resource utilization, clock resolution and controlled cold-cache behavior were not captured. Detailed control records are retained privately. [B2, S2, I1, PG2]

The team confirmed that the registry descriptor was an OCI Image Index; the platform-specific child digest was not captured. The offline compatibility record retains its original NOT RUN status; separate campaign evidence supports the completed A14 run. These distinctions do not establish complete release equivalence. [I1, S1–S2, D1–D3]

### Interpretation for the course

The course allows PostgreSQL, and the bounded storage observations illustrate the space cost of retaining relational facts, snapshots, indexes and provenance within their measured scopes. The pilot demonstrates a correct committed path on a small fixture. A14 provides descriptive latency plus independent fixture correctness. PostgreSQL benchmarking and EXPLAIN guidance support the methodology and its limits. A matched empirical reference remains absent. Joori deferred both additional comparison arms and UPDATE, NO_OP and SQL-01B timing for the current scope. [I1, P2, PG3–PG4]

The seven-step brief and both rubrics supply no numeric timing threshold, required repeat count or second DBMS. The additional comparison request is recorded in team status and preparation notes, with the instructor's original message unavailable here. Current results establish volume, storage change, observed latency and fixture correctness. Whether the documented methodology and descriptive results satisfy the later efficiency comparison remains **pending central/instructor determination**. Repeated runs of equivalent workloads would address repeatability. Default pgbench figures, B01 versus A14, A14 forecast MAE and EXPLAIN execution time each answer a different question and cannot substitute for a matched numerical comparison. The whole-course gates remain tracked in the private accepted handoff and central project review. [I1, P2, PG4]

---

## References and evidence locators

### Primary project evidence

| ID | Retained team evidence |
|---|---|
| I1 | Original course requirements, report and presentation rubrics, project definition and team scope decisions. |
| L1–L2 | Bounded live collection logs, readback and storage bookends. |
| B1–B2 | B01 synthetic fixture, timing, readback and storage supplement. |
| P1–P2 | Pinned collector implementation and J-R7 V03 preparation. |
| S1–S2 | Retal's SELECT runtime evidence and shared supplement. |
| S3–S4 | Approved SELECT V03 tool and accepted T-R6 A14 correctness inputs and outputs. |

The accepted private handoff retains precise archive/member locators, fingerprints and validation records for team and academic review. The repository edition contains documentation and derived aggregate results only. It does not assert that the subsequently merged tree was the tested release.

### Official technical sources consulted

- **PG1** PostgreSQL 18, database object size functions. [Documentation](https://www.postgresql.org/docs/18/functions-admin.html#FUNCTIONS-ADMIN-DBSIZE)
- **PG2** PostgreSQL 18, write-ahead log settings and durability. [Documentation](https://www.postgresql.org/docs/18/runtime-config-wal.html)
- **PG3** PostgreSQL 18, EXPLAIN options and plan timing caveats. [EXPLAIN](https://www.postgresql.org/docs/18/sql-explain.html) · [Using EXPLAIN](https://www.postgresql.org/docs/18/using-explain.html)
- **PG4** PostgreSQL 18, pgbench default workload and practices for reproducible benchmarks. [Documentation](https://www.postgresql.org/docs/18/pgbench.html#PGBENCH-GOOD-PRACTICES)
- **PY** Python 3.13, monotonic performance counter and integer nanoseconds. [Library reference](https://docs.python.org/3.13/library/time.html#time.perf_counter_ns)
- **PS1** Psycopg 3.3.9, transaction contexts. [Tagged documentation](https://github.com/psycopg/psycopg/blob/3.3.9/docs/basic/transactions.rst)
- **PS2** Psycopg 3, prepared statements. The version-tagged preparation guide was unavailable in this lookup. The runner and session records establish the actual policy. [Official guide](https://www.psycopg.org/psycopg3/docs/advanced/prepare.html)
- **D1–D3** Docker containerd image store, Moby Engine 29.9.3 inspect implementation and OCI Image Index. [Docker](https://docs.docker.com/desktop/features/containerd/) · [Moby](https://github.com/moby/moby/blob/docker-v29.9.3/daemon/containerd/image_inspect.go#L651-L700) · [OCI](https://github.com/opencontainers/image-spec/blob/v1.1.1/image-index.md)

---

Publication note: Joori accepted the original J-R7 v01 and SELECT Evidence Mapping on 1 December 2026. This repository edition omits private operational and evidence details; numerical results, scientific scope and comparison limitations are unchanged. The original handoff is retained separately.
