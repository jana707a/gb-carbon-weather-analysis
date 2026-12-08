# D5-R — Dashboard Configuration (R04)

Author: Reema | Revision: v04 package update (2026-12-02) | Scope: V02 and V07 only

## 1. References and implementation boundary

- Day5_Shared_Data_Contract_v01.md, sections 2, 3, 5 and 6.
- Day5_Final_Implementation_Plan_v01.md, central integration and author deliverables.
- Day5_Excellent_Acceptance_Matrix_v01.md, V02, V07, AC03–AC06.
- D5-J J05 Dashboard Configuration, V02 national generation shares and filter-routing rules.
- 01_SQL/D5-R-V02_generation.sql, current output and interpretation (union/summed duration logic lines 114–207; national mix diagnostics lines 285–326; final output and Fuel Type filter lines 344–427 in the v04 owner package).
- 01_SQL/D5-R-V07_coverage.sql, output and integration specification (lines 131–379).
- 05_Integration_Notes.md, R03 safe indicator specifications.

### Revision v03 — J05 visual alignment and Generation diagnostic outputs

- Aligned V02 chart type, axes and series with Jana's J05 dashboard reference.
- Added national `any_nonstandard_source_interval` and `common_interval_boundary_status` to the companion quality specification.
- Distinguished union `covered_minutes` from `summed_interval_minutes`.
- Preserved the original filters, national grain, units and central-integration boundary. No Metabase deployment is claimed.

This is an author configuration specification, not a deployed dashboard. Jori owns actual saved questions, card IDs, layout, parameter wiring, refresh and persistent application state. No SQL changes, new database objects or additional privileges are requested.

## 2. V02 — Great Britain — Hourly Electricity Generation Mix

| Setting | Specification |
|---|---|
| Source | D5-R-V02_generation.sql; logical generation_hour_fuel output |
| Chart | Unstacked multiline chart (J05-aligned; no stacking or 100% normalization) |
| X axis | hour_utc, chronological UTC hour, ascending |
| Y axis | share_pct, electricity generation share (%) as returned for each fuel series; do not stack or sum line heights |
| Series | fuel_code; stable distinct colors and legend |
| Grain/key | National UTC hour and fuel_code; one value per hour/fuel |
| Date filter | Required start_utc inclusive and end_utc exclusive, offset-aware UTC, whole hours, positive window up to 48 hours |
| Fuel filter | Optional fuel_type, exact approved fuel code; absent = all nine; applied after full mix validation |
| City filter | Not connected; national data |
| Value format | Numeric percentage with percent suffix, no additional multiplication by 100 |

Series: biomass, coal, imports, gas, nuclear, other, hydro, solar, wind. Each share is the SQL duration-weighted percentage for a complete hour (sum of percentage × actual clipped seconds divided by 3600). Do not sum across hours, average incomplete hours, or express shares as MW/MWh. A selected fuel displays its original contribution, not a renormalized 100% total. The national full-mix sum and warnings remain unchanged when one fuel is selected; line heights are not stacked.

### Missing values and warning companion table

Preserve the expected hourly grid. Missing/invalid complete mix yields NULL share_pct and a visible gap; disable zero filling, interpolation and connecting across missing intervals. A genuine zero remains 0%. If no usable hour exists, show No Data and retain available quality information; invalid date input should prompt a valid range rather than imply a collection failure. If the renderer cannot show gaps reliably, use the companion table to explicitly identify incomplete hours. Do not substitute synthetic values in the final dashboard.

Suggested companion title: Generation Mix — Hourly Quality and Warnings. Type: table (axes/series not applicable). Show national-hour fields once per `hour_utc`: `fuel_set_complete`, `sum_pct`, `sum_warning`, `generation_sum_status`, `common_interval_boundaries_match`, `common_interval_boundary_status`, `distinct_interval_sets`, `unexpected_fuel_count`, `unexpected_fuel_codes`, `any_nonstandard_source_interval`, `expected_fuel_count`, `referenced_fuel_count`, `complete_fuel_count`, and `matching_source_count`. For per-fuel diagnostics retain `hour_utc/fuel_code` and show `complete_hour`, `covered_minutes` (union minutes), `summed_interval_minutes` (sum of clipped interval minutes), `has_gap`, `has_overlap`, `nonstandard_interval_flag`, `interval_count` and `null_percentage_count` as applicable. Keep national flags independent of Fuel filtering; do not infer the national nonstandard flag from only the selected fuel. Show source mapping unavailable when matching_source_count is not 1; distinguish missing fuel references from incomplete facts.

- Incomplete mix: fuel_set_complete = FALSE; share_pct and sum_pct unavailable, no partial stack presented as complete.
- Deviation: display the `sum_warning` emitted by V02, which compares the raw weighted numerator before division (`ABS(total_weighted_percentage_seconds - 360000) > 3600`). TRUE means deviation is strictly greater than one percentage point; exact 99% and 101% are FALSE; NULL means not evaluable. Do not recalculate from display `sum_pct`; never normalize, suppress or delete valid values solely for deviation.
- Nonstandard intervals: show per-fuel `nonstandard_interval_flag` and national-hour `any_nonstandard_source_interval` separately. The national flag is BOOL_OR across the nine expected fuels before Fuel Type filtering. Both are diagnostic warnings only; if complete, label the result as duration-weighted source-share aggregation, not as standard half-hour-only evidence.
- Coverage: `covered_minutes` is the exact duration of the union of clipped ranges; `summed_interval_minutes` is the sum of individual clipped durations. An overlap can make the latter larger than the former. `has_overlap` and `has_gap` remain independent completeness diagnostics; do not present incomplete results as valid shares.

Interpretation: compare the composition of national electricity supply over eligible UTC hours, not city-specific production or absolute energy. A gap means the full mix cannot be evaluated, not necessarily that generation ceased or collection failed. A deviation warning indicates a total outside the threshold, not a cause or a failed collection.

## 3. V07 — Data Coverage and Safe Quality

### V07-A — Data Coverage by Dataset and Metric

Type: table; no chart axes/series. Source: D5-R-V07_coverage.sql. Show dataset, metric, time_grain, applicable city/fuel_code, coverage_basis, expected_count, stored_count, usable_count, missing_count, unusable_or_missing_count, coverage_pct, coverage_status and mapping_status. Hide irrelevant dimensions or label Not applicable; never assign a national row to a city. Sort by dataset, metric, city, fuel_code. Logical grain/key: dataset, metric, time_grain, city, fuel_code for the requested window.

| Indicator | Display | Calculation / unit |
|---|---|---|
| Expected Count | Table / optional single number | Independently expected keys; count |
| Stored Count | Table / optional single number | Expected keys with matching stored facts; count |
| Usable Count | Table / optional single number | Expected keys meeting metric usability; count |
| Missing Count | Table / optional single number | Expected minus Stored; count |
| Unusable or Missing | Table | Expected minus Usable; count |
| Stored-but-unusable expected keys (derived for current Carbon/Weather non-NULL usability) | Optional table | Stored minus Usable; count of stored expected keys with no usable non-NULL value; not a count of individual NULL fact rows |
| Coverage Percentage | Table / optional single number | 100 × Usable / Expected, rounded to two decimals; % |
| Coverage Status | Table text | Existing R02 status |
| Data Availability | Table text | R03 proposed ordered presentation classification |

Optional numeric cards must bind exactly one identified dataset/metric/grain and applicable dimension; title must identify that scope. Never sum counts or average percentages across unrelated grains, metrics, cities or fuels. Do not double count forecast and actual stored facts or five weather metrics as distinct physical rows. A valid aggregate across compatible keys, if centrally approved, uses total usable divided by total expected, not mean percentages. No global mixed-grain KPI is specified.

| Dataset | Count unit / grain | Current basis |
|---|---|---|
| Carbon Forecast and Actual separately | National half-hour keys per metric; 2 per requested hour | REQUESTED_WINDOW_ONLY |
| Weather | Displayed hour keys per city and metric; 1 per requested hour; wind H, sunshine H+1 | REQUESTED_WINDOW_ONLY |
| Generation | Approved due interval/fuel keys; not hourly/fuel-row counts from V02 | DUE_PENDING; counts and ratio NULL until approved mapping |

Weather metrics: wind_speed_80m, wind_direction_80m, wind_speed_180m, wind_direction_180m, sunshine_duration_seconds. Coverage counts are keys, not wind speed/direction/sunshine measurements. Preserve H+1 input beyond the visible end. Carbon future Actual gaps must not be labeled overdue. Central due eligibility is pending; requested-window completeness must not be presented as operational due coverage. Weather counting assumes the approved unique source/location/valid_at constraint; central verification pending.

### V07-B — Data Freshness and Collection Outcome

Type: table; no axes/series. Source: R03 Integration Notes and approved safe dataset-level metadata once mapped. Display one row per dataset and approved reporting scope; only show city/fuel dimensions when approved. Show the fields below; do not join operational metadata to every analytical fact and then aggregate duplicated rows.

| Display title | Logical field | Unit / semantics | Mapping |
|---|---|---|---|
| Last Successful Observation (UTC) | last_successful_observation_utc | UTC timestamp of latest confirmed successful dataset observation | PENDING |
| Last Change Time (UTC) | last_change_utc | UTC timestamp of latest confirmed effective change | PENDING |
| Last Successful Run (UTC), if mapped | last_successful_run_utc | UTC timestamp of confirmed successful run, separate from observation | PENDING |
| Collection Outcome | outcome | Approved dataset-level outcome vocabulary | PENDING |

Do not derive these from latest valid time, MAX(last_collected_at), coverage or current time without an approved mapping. Future forecast validity does not prove recent collection. Successful unchanged observation may advance observation time but not change time. Generation NOT_DUE must not advance observation freshness. Carbon and Generation outcomes remain independent. No raw errors, payloads, private metadata or credentials are displayed. Do not invent physical source names. Pending fields display PENDING, not zero, successful or a fabricated timestamp.

### V07-C — Generation Mix Deviation Warnings

Type: table and optional numeric count. Source: V02 hour_utc, fuel_set_complete, sum_pct, sum_warning. Table columns: UTC hour, mix completeness, total share (%) and warning state (Boolean/text). Warning count unit: distinct eligible national hours with sum_warning TRUE. No axes/series for table or scalar. Deduplicate across fuel rows; do not count nine warnings for one hour. Use the full-mix result before fuel filtering. If no evaluable hours, show No Data rather than zero warnings; if evaluable hours exist and none exceeds threshold, show 0 warnings, with evaluable-hour count for context. NULL warning is not FALSE. This is a quality indicator, not collection outcome.

### Shared display-state rules

| Condition | Presentation |
|---|---|
| Required mapping pending | PENDING (retain mapping status; numeric values unavailable) |
| Required reference unavailable | Unavailable; do not treat unknown counts as zero |
| Confirmed Expected = 0 | N/A; coverage NULL, no invented success rate |
| Expected > 0 and Stored = 0 | No Data; known counts remain numeric; coverage 0% if mapped |
| Stored > 0 and Usable = 0 | No Usable Data; coverage 0% if mapped; R02 coverage_status remains PARTIAL |
| 0 < Usable < Expected | Partial; retain counts and actual percentage |
| Usable = Expected > 0 | Available / COMPLETE; actual coverage 100% |
| Genuine numeric zero | Display 0, not blank or No Data |
| Missing record / stored NULL | Distinguish via counts; plot gaps for unavailable measures |
| Empty valid result | No Data, unless confirmed zero-due N/A or known pending/unavailable mapping |
| Invalid date range | Request valid parameters; not a data-quality or collection outcome |

Interpretation: e.g. synthetic Q1 Expected=4, Stored=3, Usable=2 gives Missing=1, Unusable or Missing=2, Coverage=50%, PARTIAL. This is expected arithmetic, not an observed result. Coverage measures completeness of eligible keys for the stated basis, not forecast accuracy or collection success. Do not infer freshness from coverage. Data Availability labels are proposed presentation labels, distinct from approved operational outcomes.

## 4. Dashboard filter mapping

| Card / measure | Date Range | City | Fuel Type |
|---|---|---|---|
| V02 shares and per-fuel diagnostics | start_utc / end_utc | Not connected | fuel_type after completeness |
| V02 national mix quality / V07-C warning count | start_utc / end_utc | Not connected | National result unchanged; use unfiltered full-mix output for aggregate warnings |
| V07-A Carbon | start_utc / end_utc | Not applicable | Not applicable |
| V07-A Weather | start_utc / end_utc | city | Not applicable |
| V07-A Generation | start_utc / end_utc | Not applicable | fuel_type after mix validation; due mapping pending |
| V07-B Freshness/outcome | Only approved reporting scope; not automatically valid-time filter | Only approved dimension mapping | Only approved dimension mapping |

Date values must be offset-aware UTC, with inclusive start/exclusive end, whole-hour boundaries, end > start, maximum 48 hours. Jori must wire the dashboard date control to both typed parameters; actual widget compatibility and wiring remain pending. City values: London, Manchester, Edinburgh. Fuel values: the nine codes listed above. Optional filter absence means all eligible values. Existing R02 shared query retains national rows when city is selected and non-Generation rows when fuel is selected. A city must not change national values/denominators. Fuel must not alter full-mix checks or fixed wind/solar pairs in other cards. UTC display and query session behavior must be verified centrally.

## 5. Central integration and acceptance handoff

Jori to create and wire saved cards using the above outputs/specifications, confirm safe metadata mappings and due eligibility, check source identities and Weather uniqueness, preserve UTC and null rendering, and verify actual chart/filter behavior, refresh after committed data and persisted settings in the central environment. No central card IDs or runtime results are asserted here.

Acceptance checks for R05/central verification: V02 complete/partial mix, zero vs NULL, deviation threshold and fuel-filter invariance; V07 independent counts, Q1 arithmetic, N/A versus No Data, pending metadata, NOT_DUE freshness, distinct national warning hours, City/Fuel scope, UTC boundaries and actual rendering/readback. Reuse existing expected cases; no repeat of accepted Day 1–4 suites.

Status: Author configuration specified; Metabase creation, rendering, runtime and central acceptance PENDING / NOT RUN locally. Leader acceptance PENDING.

## 6. Current verification and handoff status

- R04 Dashboard Configuration: aligned with J05 Unstacked Multiline Chart and updated national/per-fuel diagnostic fields for D5-R package v04.
- V02 field names and output grain: checked against the current Reema working SQL copy; no SQL changes made.
- V07-A output fields: checked against the current Reema coverage SQL copy; Generation due counts remain `PENDING_MAPPING`.
- V07-B freshness/outcome mappings: remain `PENDING`; no physical source fields are invented.
- Dashboard creation, Metabase rendering, parameter wiring, refresh behavior and central readback: `PENDING / NOT RUN`.
- PostgreSQL 18.7 synthetic execution: V02 and V07 Coverage SQL tested in Phase 2; Freshness specification and Metabase UI remain `NOT RUN`.
- Leader acceptance: `PENDING`.

This file remains an author configuration specification only. It does not assert deployed cards, successful runtime, or operational acceptance.
