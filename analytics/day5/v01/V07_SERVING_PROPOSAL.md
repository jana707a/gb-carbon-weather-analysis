# V07 Freshness and operational due proposal

## Current capability

The BI reader can select `ingestion_meta.dataset_freshness` (dataset and last successful observation) and `ingestion_meta.carbon_field_freshness` (Carbon field-level observation times and last Actual change). The first view filters to observed successful ingestion runs. The second contains Carbon-specific fields. Neither gives the latest independent task outcome, complete dataset-level successful-run and change semantics, or the Generation due interval. The reader cannot select task outcomes, task runs or private operational evidence. R02 retains requested-window Carbon/Weather and `DUE_PENDING` Generation. The V02 warning Boolean already supports the distinct eligible-hour warning calculation.

## Exact migration for separate approval

Review [v07-serving-proposed.sql](../../../deploy/day5/v07-serving-proposed.sql). It creates one security-barrier view owned by the existing project bootstrap owner, revokes inherited default grants to PUBLIC and the BI reader on that view, then grants only SELECT to `gbcw_day5_bi`. The reader already has schema USAGE. The transaction adds no role, table, writer privilege, collector dependency or grant to the underlying relations. The output excludes internal identifiers and raw evidence.

| V07 measure | Implemented source and scope |
| --- | --- |
| Requested-window coverage and national warnings | Keep approved R02 and unfiltered V02. R02's Generation due pending rows retain their current meaning. Count V02 warnings once per evaluable national hour; leave the count NULL when no hour is evaluable. |
| Current dataset observation | Reuse `ingestion_meta.dataset_freshness`. Reuse `carbon_field_freshness` for the existing field measures and exact Carbon Actual change. These current measures should not be joined to older slots as historical as-of values. |
| Operational outcome | Use the authorized starts and Carbon forward-operation anchor, reject ambiguous matches, and require all three terminal outcomes with the latch released. Project each M003 outcome independently. Rows for unconfirmed slots keep NULL outcomes. |
| Last successful run and last data change | Track each independently through the displayed slot. Run completion uses the existing ingestion success status, including committed partial coverage when the stored ingestion status is success. Keep that run metric distinct from the displayed task outcome. Dataset change is the finish time of a run with recorded inserts, updates or Carbon snapshot inserts. Label it as a run-finish proxy. A successful no-op advances completion but leaves change unchanged; a confirmed NOT_DUE advances neither. |
| Generation operational due | Confirm zero only for a committed `not_due` with the accepted policy reason and an empty policy interval. For an attempted run, require exact agreement between its persisted request bounds and the cutover/anchor rule. Missing, skipped, conflicting and active-cycle evidence remains pending. Intervals are half-open. |

For Q1-04, derive E from generated UTC hours of confirmed intervals intersected with the selected valid-time window. Deduplicate the UTC hour keys before evaluating S/U against approved Generation diagnostics at the same national grain. If the selected reporting scope still contains unknown due slots, require an explicit pending state or clearly limit the result to a confirmed subset. A confirmed empty scope has E=0 and N/A coverage, with a NULL ratio. This mapping belongs in the V07 consumer. No change is needed to owner coverage SQL, M001–M006, or the launcher.

## Installation and rollback

After specific approval, run the SQL once with `psql -X -f` as the existing bootstrap owner in `gbcw_day5_project`, after M001–M006 and the Day 5 access rules. For this environment, use `first_slot_utc=2026-12-03T08:10:00Z`, `slot_count=6`, `generation_cutover_utc=2026-12-03T08:00:00Z` and the independently confirmed deployment ID. Supply the ID and credential through the private operator session. Record the file SHA-256 and approved schedule. Apply outside the armed collection window; a fresh environment follows the same opt-in step with its own approved schedule and ID. The regular bootstrap never applies this file.

The script refuses a mismatched deployment, enabled history, an active latch, invalid schedule shape or duplicate view name. The short lock timeout limits interference. A transaction error rolls back the grant and view together. To reverse a successful installation, first remove only any new V07 card references to it. As bootstrap owner, execute `BEGIN; REVOKE SELECT ON ingestion_meta.day5_v07_cycle_status FROM gbcw_day5_bi; DROP VIEW ingestion_meta.day5_v07_cycle_status RESTRICT; COMMIT;`. If a dependency remains, stop and resolve it without CASCADE. The rollback touches no data.

## Targeted verification

- **Before collection:** Executed the exact SELECT body in a read-only central owner transaction without installing the view. It returned 18 unique slot/dataset keys, all 18 outcomes absent, six Generation pending rows and zero non-NULL timestamp/due-bound indicators. A catalog read verified that the view was absent. Once installation is approved, check ownership, barrier, exact columns and grants; read the view as the actual BI login and verify denied raw relations, private schemas and write privileges. Check owner/reader results agree and retain only aggregate evidence.
- **After committed I03 outcomes:** Cross-check the first-slot zero-due result and unchanged Generation freshness against accepted readbacks, and a later due interval against its recorded request and anchor. Check independent outcomes, pending on missing or conflicting binding, overlap deduplication, the no-op versus change distinction, and N/A versus no data in the saved V07 card. Leave unavailable cases open.

The dedicated environment and controller admission window jointly identify these cycles. An unexpected competing cycle or incomplete latch cannot establish due coverage. The proposal relies on the separately accepted I03 controller for enforcement and on its readback for live acceptance.

The exact SQL was approved and installed before the armed window. [The I05 record](I05_PRELIVE.md) records the effective BI check and browser verification. Committed I03 outcomes are still required for live V07 and Q1-04 acceptance.
