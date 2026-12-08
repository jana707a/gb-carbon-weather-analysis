## R03 — Data Freshness & Quality

### Scope and Approved References

Task ID: D5-R / R03 / V07.

References:

- Day5_Shared_Data_Contract_v01.md — Sections 2, 3 and 6.
- Day5_Final_Implementation_Plan_v01.md — Reema responsibilities and author deliverables.
- Day5_Excellent_Acceptance_Matrix_v01.md — V07 and AC06.
- D5-R-V02_generation.sql — CTEs `fuel_hour_stats`, `fuel_hour_coverage`, `fuel_hour_quality`, `hour_mix_base`, `hour_mix_quality`, `complete_mix_values` and `final_rows`; final projection preserves national-hour and per-fuel diagnostics before the optional Fuel Type predicate.
- D5-R-V07_coverage.sql — Lines 131–379 (expected grids, coverage derivation, final filter routing); output contract lines 386–440.

Only authorized analytical outputs and safe aggregate quality indicators may be displayed. No private metadata, raw payloads, detailed errors, credentials or administrative access are required.

Logical aliases defined below do not imply that physical database columns or views with those names already exist.

### R03-01 — Last Successful Collection or Observation

- Logical field: `last_successful_observation_utc`.
- Output type: TIMESTAMPTZ, nullable.
- Grain: Dataset and applicable approved analytical dimensions.
- Unit: UTC timestamp.
- Definition: Latest confirmed successful observation of the dataset, including successful observations without effective value changes.
- Required source: Approved dataset-level safe metadata.
- Display: UTC timestamp when available; otherwise PENDING or unavailable, as applicable.
- Do not derive this indicator from the latest expected valid-time period or MAX(last_collected_at) without an approved semantic mapping.
- Generation NOT_DUE must not advance this timestamp.

The separate contract field `last_successful_run_utc` requires its own approved mapping. Successful run time and successful observation time must not be treated as interchangeable.

**Mapping status: PENDING.**

### R03-02 — Last Change Time

- Logical field: `last_change_utc`.
- Output type: TIMESTAMPTZ, nullable.
- Grain: Dataset and applicable approved analytical dimensions.
- Unit: UTC timestamp.
- Definition: Latest confirmed effective change to analytical data.
- Required source: Approved dataset-level change metadata.
- A successful observation with unchanged values does not advance the last change timestamp.
- Do not infer collection failure from an unchanged timestamp.
- Do not assume last_collected_at has the required change-time semantics without an approved mapping.

**Mapping status: PENDING.**

### R03-03 — Data Availability

- Proposed presentation indicator: Data Availability.
- Output type: Text.
- Grain: Dataset, metric, time grain and applicable city or fuel.
- Source: R02 expected_count, stored_count, usable_count, coverage_status, mapping_status and coverage_basis.

Proposed display rules, evaluated in the following order:

| Condition | Display |
|---|---|
| Required mapping is pending | PENDING |
| Required reference is unavailable | UNAVAILABLE |
| Confirmed expected_count = 0 | N/A |
| Positive expected_count and stored_count = 0 | NO_DATA |
| Positive stored_count and usable_count = 0 | NO_USABLE_DATA |
| Positive usable_count below expected_count | PARTIAL |
| Usable_count equals positive expected_count | AVAILABLE |

A valid numeric zero is usable data. A stored NULL is not usable data, and a missing record is not equivalent to a stored NULL.

An empty analytical result must display No Data, except where an explicitly confirmed zero-due condition requires N/A.

Carbon and Weather requested-window availability must not be presented as operational due coverage.

Generation due availability remains pending approved mapping.

These labels are proposed presentation classifications, not new operational collection outcomes or physical database fields.

**Status: SPECIFIED — central display verification pending.**

### R03-04 — Collection Outcome

- Logical field: `outcome`.
- Output type: Text, nullable.
- Grain: Dataset-level collection outcome at the approved reporting scope.
- Definition: Latest confirmed collection outcome using authorized dataset-level metadata.
- Required source: Approved safe aggregate metadata.
- Preserve the approved outcome vocabulary.
- Carbon and Generation outcomes must remain independent even when sharing the same provider.
- Successful collection without effective value changes is not a failure.
- NOT_DUE must not be interpreted as a new successful Generation observation.
- Do not infer collection outcome from row counts, coverage ratios or change timestamps.
- Do not expose detailed errors, raw rejected records or private operational metadata.

**Mapping status: PENDING.**

### R03-05 — Coverage Status

- Existing analytical field: `coverage_status`.
- Output type: Text.
- Grain: Dataset, metric, time grain and applicable city or fuel.
- Source: D5-R-V07_coverage.sql.

Preserve the existing R02 definitions:

| Status | Interpretation |
|---|---|
| COMPLETE | All positive expected keys are usable |
| PARTIAL | Stored data exists, but not all expected keys are usable |
| NO_DATA | Positive expected count and no stored records |
| N/A | Confirmed expected count equals zero |
| PENDING_MAPPING | Required analytical mapping is pending |
| UNAVAILABLE | Required source or reference mapping is unavailable |

Preserve coverage_basis to distinguish requested-window completeness from operational due coverage.

Generation due coverage remains pending approved safe mapping.

Weather coverage counts assume the approved uniqueness constraint on source_id, location_id and valid_at. Central constraint verification remains pending.

**Status: EXISTING R02 OUTPUT — central verification pending.**

### R03-06 — Generation Mix Deviation Warning

- Existing analytical field: `sum_warning` from `D5-R-V02_generation.sql`.
- Supporting fields: `hour_utc`, `sum_pct`, `fuel_set_complete`, `generation_sum_status`.
- Output type: Boolean, nullable; supporting status is text.
- Grain: National UTC hour.
- Unit: Percentage-point deviation from 100%.

The authoritative warning is calculated in V02 from the raw weighted numerator before division:

`ABS(total_weighted_percentage_seconds - 360000) > 3600`

Do not recompute the warning from the displayed or divided `sum_pct`. The strict comparison means exact 99.000% and 101.000% totals are FALSE; only values below 99% or above 101% are TRUE. Incomplete nine-fuel mixes remain NULL / not evaluable.

V02 repeats national-hour fields across the nine fuel rows. Any aggregate must first deduplicate to one record per `hour_utc`, then calculate:
- `eligible_warning_hours`: COUNT of distinct national `hour_utc` where `sum_warning IS NOT NULL`.
- `warning_hours`: COUNT of distinct national `hour_utc` where `sum_warning IS TRUE`.

Presentation must distinguish:
- `eligible_warning_hours = 0`: `NO ELIGIBLE HOURS` (not a zero-warning result).
- `eligible_warning_hours > 0` and `warning_hours = 0`: `ZERO WARNINGS`.
- `warning_hours > 0`: display the count of distinct warning hours.

Evaluate the complete nine-fuel mix before applying Fuel Type filtering. NULL is not FALSE. Do not normalize or remove valid percentages solely because of a deviation warning.

**Status: LOCAL SQL VERIFICATION COMPLETED — V02 warning rule and warning-hour derivations passed within the tested synthetic scope.** Phase 2 records 101/101 V02 SQL probes, 28/28 Fuel-invariance assertions, and 3/3 distinct national warning-count derivations as PASS. The comment-only V07 Freshness specification itself was not executed. Approved safe metadata mappings, full Freshness execution, central Metabase display/filter verification and central acceptance remain PENDING.

### Timestamp and Outcome Separation

Preserve the following independent concepts:

- Valid time: Period represented by the analytical data.
- Successful observation time: Confirmed successful dataset observation.
- Successful run time: Confirmed successful execution, when safely mapped.
- Last change time: Confirmed effective analytical data change.

Future forecast validity must not be interpreted as recent collection.

A successful unchanged observation may advance observation time while preserving last change time.

Generation NOT_DUE must preserve the previous successful Generation observation timestamp.

### Central Integration Requirements

| Logical field | Required approved mapping | Status |
|---|---|---|
| last_successful_observation_utc | Successful dataset observation, excluding Generation NOT_DUE | PENDING |
| last_successful_run_utc | Confirmed successful dataset run | PENDING |
| last_change_utc | Confirmed effective analytical data change | PENDING |
| outcome | Independent dataset-level collection outcome | PENDING |

Integration must confirm the authorized source identities, actual field mappings, reporting scope and outcome vocabulary.

Date Range applies to valid-time analytical measures. City and Fuel Type filters apply only to relevant dimensions. Dataset-level freshness and outcome must not be reassigned to individual cities or fuels without an approved dimension-level mapping.

No additional physical tables, private schemas, administrative privileges or writer functions are requested.

### T07 — Shared Generation Cross-Query Static Review

**Prior status: COMPLETED — STATIC REVIEW ONLY for the original shared output set.**

The earlier static review compared Reema V02 with Retal's independently maintained V05/V06. It established the original mappings and rules below. The D5-R v03 source package added follow-up diagnostics in response to Jana's review. The Phase 2 handoff subsequently records Retal's static alignment review of Reema v03 with no new static discrepancy; this is a handoff-reported static review, not a separate Retal approval of Reema v04. Phase 2 then executed synthetic SQL comparisons across the shared outputs. No central or production equivalence is claimed.

#### Source-name uniqueness

The referenced Physical Schema definition specifies:

`source_name TEXT NOT NULL UNIQUE`

On that documented schema basis, V02's `matching_source_count = 1` check and V05/V06 direct joins by `source_name` are logically compatible. Verification that the published central database actually enforces this constraint remains the responsibility of central integration and is **PENDING**.

#### Agreed output field mapping — retained

| Reema V02 output | Retal V05/V06 output | Mapping interpretation |
|---|---|---|
| `sum_pct` | `generation_sum_pct` | Generation percentage sum for the eligible complete national UTC hour |
| `sum_warning` | `generation_sum_warning` | Boolean warning from the strict raw weighted-numerator threshold; NULL when not evaluable |
| `common_interval_boundaries_match` | `common_interval_boundaries` | Diagnostic-only common-boundary indicator; not an independent completeness rejection rule |
| `nonstandard_interval_flag` | Per-fuel `nonstandard_interval_flag` | Nonstandard-source warning for the individual fuel row |

#### Added national and coverage diagnostics in this package

| Reema V02 output | Grain / derivation | Cross-query interpretation |
|---|---|---|
| `any_nonstandard_source_interval` | National UTC hour; `BOOL_OR` across all nine expected fuel rows in `hour_mix_base`, before Fuel Type filtering | Matches the national all-fuel warning described in Jana's review note; do not substitute the selected fuel's `nonstandard_interval_flag` |
| `common_interval_boundary_status` | National UTC hour; derived from `signature_fuel_count`, `expected_fuel_count` and `distinct_interval_sets` | `MISSING FUEL INTERVAL SET`, `COMMON INTERVAL SEGMENTS`, or `INCONSISTENT FUEL INTERVAL SEGMENTS`; diagnostic only |
| `covered_minutes` | Per fuel/hour; exact length of the union of clipped ranges using `range_agg` | Physical coverage duration; overlaps counted once |
| `summed_interval_minutes` | Per fuel/hour; sum of each clipped interval duration | Source-interval duration total; may exceed union coverage when overlap exists |

`common_interval_boundary_status` supplements, and does not replace, the existing nullable Boolean `common_interval_boundaries_match`. The Phase 2 `Shared_Field_Map.md` records `common_interval_boundary_status` as the shared textual output for J04, V02 and V05/V06; the 51/51 four-query comparisons matched the applicable diagnostics. This confirms the projected output alias within the tested synthetic Phase 2 scope. It does not certify untested Retal code paths, central schema deployment or production behavior.

The update retains: exact 60-minute eligibility, timestamp precision with no minute tolerance, no overlap/no gap, seconds-based duration weighting, nine-fuel completeness before Fuel Type filtering, unexpected/unmapped/NULL fuel detection within the accepted schema, no automatic normalization, and preservation of NULL, missing and valid-zero distinctions. National warning and diagnostics are calculated before the optional Fuel Type filter.

Reema's and Retal's SQL, Validation files, evidence and ZIP packages remain independently owned. Retal's files were used for read-only comparison only; no files were merged or substituted.

**Updated T07 delta status:** V02 changes implemented and statically inspected in Reema's v03 source package. The Phase 2 handoff records Retal's static alignment review of Reema v03 with no new static discrepancy. Phase 2 then executed shared synthetic SQL comparisons; the four-query comparison set passed 51/51 within its tested scope. The out-of-schema G1-13 defensive branch remains NOT RUN. No Retal files were changed or merged.

**Runtime status (updated v04):** PostgreSQL 18.7 synthetic isolated execution was performed by Jana/Codex. Reema V02: 101/101 SQL probes PASS and 28/28 Fuel invariance assertions PASS. Reema V07 Coverage: 38/38 SQL probes PASS and 8/8 dimension invariance assertions PASS. This does not execute V07 Freshness, does not test central production data, and does not imply Metabase acceptance. Owner-level 25/41 cases are PASS; 16/41 remain NOT RUN or constrained as recorded in the consolidated Validation.

### R06 — Jana Carbon Analytics Peer Review

The earlier R06 review covered Jana v02 and is retained as historical context only. The updated v05 delta review is recorded in `06_R06_Updated_Peer_Review.md`, covering only changed J04 and J05. The reviewed archive and file hashes are recorded there. No material analytical incompatibility was found within the reviewed static scope. J04's 10 Phase 2 SQL probes and the 51 four-query comparisons provide scoped synthetic runtime evidence; J05's actual Metabase rendering, saved-card parameter wiring and central dashboard behavior remain NOT RUN.

### Verification Status

- R01 V02: updated for national nonstandard warning, union coverage, summed interval duration, common-boundary text status, and strict raw-numerator warning.
- R02 Coverage SQL: unchanged in this update.
- R03 Freshness: comment-only specification updated to reuse V02 `sum_warning`; safe metadata mappings remain PENDING.
- R04 Dashboard Configuration: aligned with J05 unstacked multiline chart and new companion quality fields.
- Consolidated Reema Validation: 41 unique cases; 25 scoped SQL cases PASS and 16 full cases remain NOT RUN or constrained (G1 16/17, Q1 9/10, R03 0/11 full, R04 0/3).
- R06 updated static peer review of Jana v05 J04/J05: COMPLETED within the reviewed analytical scope; actual Metabase UI remains NOT RUN.
- T07 prior static mapping retained; Phase 2 handoff records Retal's static review of Reema v03, and shared four-query runtime parity is 51/51 within tested scope.
- Local PostgreSQL 18.7 synthetic runtime: executed by Jana/Codex; V02 and V07 Coverage scoped probes passed. V07 Freshness and Metabase remain NOT RUN.
- Central metadata mapping: PENDING.
- Metabase display verification: PENDING.
- Leader acceptance: PENDING.


## Phase 2 owner reconciliation — Reema v04

**Evidence source:** `03_Validation/Phase2_Evidence/` and the preserved `D5-R_Reema_Phase2_Evidence_and_R06_Review_v01.zip` (SHA-256 `b645aa8dd44f688a3d1cf117d5923dcb664f6d9e94a68876f43cc51a3e6ec509`).

### Actual shared execution

| Evidence unit | Result | Scope |
|---|---:|---|
| Phase 1 retained | 357/357 | Historical checks preserved; not rerun in Phase 2 |
| Phase 2 SQL probes | 169/169 PASS | V02 101; V07 Coverage 38; J04 10; V05 10; V06 10 |
| Four-query comparisons | 51/51 PASS | 54 national hours; 41 reuse identity-matched Phase 1 counterpart records, 10 compare four current query outputs |
| Additional assertions | 39/39 PASS | 28 Fuel invariance; 8 V07 dimension invariance; 3 distinct national warning-count derivations |
| Runtime lifecycle | VERIFIED | PostgreSQL 18.7, isolated private cluster, Unix socket only, no TCP, verified shutdown |

### Reema owner case disposition

- G1: 16 PASS, G1-13 NOT RUN (defensive branch not executable under archived FK/NOT NULL constraints).
- Q1: 9 PASS, Q1-04 NOT RUN (approved operational due mapping absent).
- R03: all 11 full cases NOT RUN. F07 has partial R02 requested-window evidence. F09/F10 have three supporting warning-count derivations PASS and underlying V02 warning probes PASS; the comment-only Freshness artifact was not executed.
- R04: all 3 NOT RUN; no actual Metabase UI or saved-card execution.
- Total: 25 PASS, 16 NOT RUN. See the main and subsidiary Validation CSVs for case-by-case evidence and limits.

### Source-name uniqueness and filter invariance

The Phase 2 source archive reports 28/28 Fuel invariance assertions and 8/8 V07 dimension assertions PASS. V02 Fuel Type filtering does not alter full-mix national diagnostics; V07 retains unrelated national/NULL-dimension rows as tested. This remains synthetic SQL behavior, not a Metabase control wiring result.

### Version identity and SQL references — v05

- Prior owner package: v04 ZIP SHA-256 `2edccc9be51d2674ab7f6147904da39a76b3e0b250694067baf6202a994774a4`.
- Internal V02 SQL revision header: v04; SQL SHA-256 `94b15089327cb37662ce24b006655c3d679665f83efacf863b8ebd089f03c104`.
- Current owner package: v05. V02 and V07 Coverage SQL bytes are unchanged from the tested v03-reviewed inputs; only documentation and validation provenance files changed in v05.
- Current V02 references: union/summed logic lines 114–207; national diagnostics lines 285–326; final output/filter lines 344–427.
- V07 Coverage: lines 131–379; output contract lines 386–440.
- V07 Freshness remains a comment-only specification; no executable query or approved metadata mapping was supplied.
- Prior v03-reviewed Freshness reference SHA-256 recorded by Jana v05: `e7c98f0eb8c3b45d9df0176e40d46ce2ce73d80e5be33168b75af839a3d8a22f`.
- Current v05 Freshness file SHA-256: `0fdb3dbc6072d9d9d3b838b01a3dab1c10f8075e7a6e635452898a4d410b556b`. The current file contains comments only; no executable SQL remains after stripping SQL comments. The difference is documented as version/comment/provenance text only. The earlier raw file is not separately embedded, so the old hash is retained as recorded provenance rather than claimed as a new byte-level comparison.

### Retal review record

The Phase 2 contribution log and owner findings record Retal's static alignment review of Reema v03 as finding no new discrepancy. This is a static-review statement only. The shared Phase 2 comparison set separately tested V05/V06 outputs against J04/V02. Neither item is a Retal approval of this v05 package or central deployment approval.


### R03-F09 / R03-F10 evidence-reference correction — v05

The full R03-F09 and R03-F10 cases remain **NOT RUN**. The partial evidence references are classified as follows, based on the canonical `Runtime_Probe_Index.csv` and corresponding `executed.json` records:

- Runtime records **110–137** are 28 SQL probes distributed across all four queries: seven V02, seven J04, seven V05 and seven V06. They are not all V02 executions.
- Runtime records **200, 201, 203, 204, 206 and 207** are six V02 SQL probes.
- Runtime records **202, 205 and 208** are the three `R03_warning_count_derivation` additional assertions. Their observed cases are: 2 eligible / 1 warning; 1 eligible / 0 warnings; and 0 eligible / NULL warning count.
- The three derivations are partial support for the V02 warning-count calculation only. They do not execute the comment-only V07 Freshness specification, establish safe metadata mappings or close either full R03 case.

Both the consolidated Validation and R03 subsidiary Validation use this corrected classification. Status remains NOT RUN for R03-F09 and R03-F10.

### Phase 1 and Phase 2 collaboration provenance

Jana's v05 archive preserves the Phase 1 historical bundle, including the 357/357 run, fixture/harness files and the 41 historical J04/V05/V06 parity observations used as counterpart evidence in 41 of the 51 Phase 2 comparisons. The retained Phase 1 `executed.json` does not identify an individual executor; this package credits Jana for supplying/preserving and coordinating that evidence, without attributing the Phase 1 execution to a named individual.

For Phase 2, Jana/Codex's contribution is explicitly recorded in Jana's v05 Contribution Log: preparing the isolated synthetic PostgreSQL environment, adapters and expected outputs; running the 169 SQL probes, 51 comparisons and 39 assertions; checking the result evidence and verified shutdown. The run includes V02 (101), V07 Coverage (38), J04 (10), V05 (10) and V06 (10). Jana's historical review also records the read-only J07 review of Retal v13. These are not Reema execution contributions.

### Owner confirmation — Reema v05

Reema's owner confirmation is limited to the local synthetic scope: Phase 1 historical and Phase 2 evidence relevant to the assigned work was reviewed; the 41-case map was reconciled; 25 scoped cases are PASS and 16 remain NOT RUN or constrained; V02 and V07 Coverage are preserved unchanged; Freshness remains comment-only; and R06 Jana v05 J04/J05 static peer review is complete. No central mapping, actual Metabase, real-data adequacy, deployment or leader acceptance is claimed.
