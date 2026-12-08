# I04 central integration record

**Disposition: PARTIAL.** Archive identity, owner import, central PostgreSQL compatibility and the relevant deployed constraints passed. I05 can start with V01–V06 and V07 requested-window coverage. Full V07 requires a separate serving approval. Central verification performed 2 December 2026 at 20:34 UTC.

## Handoff and independent review

- Team Assembly v02 SHA-256 `18a66b180bf4841f206b03caaa53d4ae691ba1d43f9433150f90e18812e08166`. Verified exact manifest coverage and 230 member hashes across 12 ZIP occurrences, pinned owner archive hashes and byte equality of the external and embedded reconciliation TSV.
- Imported 17 exact owner files, including 10 executable statements, six configuration/notes documents and the one comment-only Freshness spec. The [owner inventory](OWNER_SOURCES.tsv) records each archive member and file hash. Owner archives and validation evidence remain in the original handoff.
- Reviewed the central checklist, reconciliation, shared Phase 2 results and applicable peer-review dispositions. Reema's corrected R06 covers the preserved Jana J04/J05 bytes. Jana's J07 and Rital's review evidence support the recorded SQL scope. The historical pending v15 documentation re-review does not change the imported SQL: all four statements retain their tested bytes. The archive distinguishes Phase 1 357, Phase 2 169, four-query comparisons 51, Fuel invariance 28, coverage dimension invariance 8 and warning derivations 3. These evidence units are scoped and non-additive. No historical tests reran.
- Checkout HEAD `539c4f201efcae7c3277a4a921a3c2d73442fba8`. `schema.sql` matches the handoff schema fingerprint `bf7de8aebf778dd08e39f141778b118f3423543dd0fc82cf32071d3af30787e0`. Used the accepted I02 migration record and corroborated the deployed M005/M006 relation signatures and the analytical relations needed by the queries.

## Read-only PostgreSQL checks

Central project database, existing `gbcw_day5_bi` login, PostgreSQL 18.7, explicit read-only transaction, UTC, 8-second statement timeout and 1-second lock timeout. Seed readback matched two expected sources, three approved cities and nine fuels. Used the verified empty pre-collection interval [2026-12-01 10:00Z, 12:00Z), including the relevant lookback and H+1 input. J02 used a probe cutoff at 09:00Z. This is compatibility evidence. Use a separately recorded real cohort cutoff for I05.

Executed the owner SELECT bodies with typed PostgreSQL prepared parameters. At the probe boundary, Metabase templates were translated into prepared timestamp values and their optional predicates omitted or applied as supplied with London and/or wind. This verifies SQL parameter shape; pinned Metabase widget tests remain open. All 26 observed probes matched the expected counts below.

| Output | Default rows | With applicable selectors | Empty range |
| --- | ---: | ---: | ---: |
| J01, J03, J04 | 2 each | — | 0 each |
| J02 as-of | 4 half-hour keys | — | 0 |
| V02 Generation | 18 | 2 (wind) | 0 |
| V03–V06 | 6 each | 2 each (London) | 0 each |
| V07 Coverage | 26 | 8 (London and wind) | 0 |

V02 produced zero non-NULL shares or warnings in the empty-fact window, including under the Fuel selector. V07 preserved nine Generation rows with NULL E and coverage and `DUE_PENDING` / `PENDING_MAPPING`; the selector retained the one applicable Generation row in that state. This is not a confirmed zero-due result.

The deployed catalog reports `generation_mix.fuel_id` as NOT NULL and its validated FK as `FOREIGN KEY (fuel_id) REFERENCES fuel_types(fuel_id)`. T07-GEN-10 remains constraint-only PARTIAL and G1-13 remains constrained NOT RUN for the unreachable analyzer branch. No fixtures were written.

Effective reader privileges and actual SELECTs passed on both safe freshness views. The empty dataset freshness read returned zero rows; Carbon field freshness returned one aggregate row. The reader had no SELECT on task outcomes/runs, ingestion runs, quarantine, the Carbon operation audit, serving-input origins or private lineage receipts/policy. No write privilege appeared on checked relations, and the two private schemas denied USAGE.

## Remaining central acceptance

| Item | Next evidence |
| --- | --- |
| AC03–AC04, F01–F04 and R04 | Save questions and verify the Date Range predicate/UTC alias, City and Fuel subscriptions, empty-state rendering and exact card mappings in pinned Metabase. |
| AC05–AC06 and Q1-04/R03 | Use committed data where available for bounded analytical readbacks. Approve and validate the [V07 projection](V07_SERVING_PROPOSAL.md) for operational due and freshness. Keep sample adequacy separate from SQL readiness. |
| AC02/AC07–AC08/AC10/AC13 | Retain connected live figures, committed refresh and runtime/cache behavior, approved lineage evidence, separately authorized restart persistence and observed response times at the appropriate gates. |
| AC12 | Reuse dated owner confirmations, corrected peer reviews and the scoped reconciliation. Complete remaining team accountability and academic evidence separately. |

I04 did not create cards, change the collector or touch its scheduled configuration. PostgreSQL and Metabase resources, roles, volume and data were preserved. No external source requests were made by I04.
