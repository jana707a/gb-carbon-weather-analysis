# D5-T Integration Notes

**Task:** D5-T — Weather & Energy–Weather Analytics  
**Revision:** v15  
**Status:** Local synthetic SQL execution and cross-query parity completed within the archived-schema scope; Jana reviewed v14 and requested documentation-only v15 corrections. Rital confirmed original v15 on 2026-12-02 (Asia/Riyadh). Jana’s v15 re-review, deployed-schema identity, Metabase verification and Jori’s central acceptance remain pending.

## 1. Required central parameter mapping

Map these SQL variables in the single central Metabase instance:

| Variable | Type | Required | Mapping |
|---|---|---:|---|
| `start_utc` | DateTime | Yes | Date Range start; pass an explicit UTC offset |
| `end_utc` | DateTime | Yes | Date Range end; pass an explicit UTC offset |
| `city` | Text | No | Optional City dropdown: London, Manchester, Edinburgh |

The SQL enforces `end_utc > start_utc`, whole-hour UTC boundaries, and a maximum 48-hour display window. The interval is `[start_utc,end_utc)`. If Metabase exposes one range control, Jori must use Jana's existing J05 candidate adapter or an explicitly approved fallback to map its start/end values to the two typed variables without converting them to an implicit local timezone. A single Date Range widget must not be assumed to bind two scalar native parameters; central binding remains unverified.

## 2. Card assembly

- Add V03, V04, V05-80m, V05-180m, and V06 as saved visualization cards backed by the four SQL files in `01_SQL/`. V05-80m and V05-180m are separate scatterplots powered by the same V05 query.
- Logical IDs V03–V06 are labels only. Jori assigns actual Metabase numeric Card IDs.
- Apply Date Range and City to all four.
- Do not apply Fuel Type to V05/V06: the fuel is fixed to Wind or Solar.
- Keep V05/V06 national share aggregation independent of City. City only selects which city-level weather rows are displayed.
- Do not SUM national share or repeated `valid_pair_count_*` / `expected_pair_count_per_city` window values across city-hour rows; aggregate once per city.
- Preserve query output status and coverage fields in a table/detail view where the primary chart does not display them.
- No additional eighth analytical output is introduced.

## 3. Alignment and join rules

- V03/V05 wind fields come from the Open-Meteo row with `valid_at = H`.
- V04/V06 sunshine comes from the separate Open-Meteo row with `valid_at = H+1 hour`.
- Do not shift the complete weather row; only the sunshine field is aligned from H+1.
- Keep the H+1 row even when it equals the exclusive visible `end_utc` boundary.
- Keep the output spine of expected hours × the three expected cities and LEFT JOIN source rows, so missing weather/generation does not silently remove city-hour rows.
- Each query outputs one row per `hour_utc,city`. Validate `COUNT(*) = COUNT(DISTINCT (hour_utc,city))` in central acceptance.
- Aggregate national Generation by hour/fuel before joining to city rows. The repeated national share is intentional and non-additive across cities.

## 4. Physical schema reference reviewed (static)

Source: `D5-T_Physical_Schema_Reference_v01.md`, supplied 2026-12-02. It records the proposed reference revision `539c4f201efcae7c3277a4a921a3c2d73442fba8` and says it reviewed `schema.sql` plus Migrations 001–006. The document explicitly does not independently verify remote commit identity or the deployed database. Its CREATE statements are reference excerpts only and must not be executed.

- All five base relations used by D5-T are in `public`; SQL files now qualify each as `public.data_sources`, `public.locations`, `public.fuel_types`, `public.generation_mix`, and `public.weather_hourly`.
- `data_sources.source_name`, `locations.city`, and `fuel_types.fuel_code` are unique lookup keys. Resolve IDs by names/codes; never hardcode numeric IDs.
- `weather_hourly` columns used by D5-T: `weather_id BIGINT`, `source_id SMALLINT`, `location_id SMALLINT`, `valid_at TIMESTAMPTZ`, wind fields `NUMERIC`, `sunshine_duration_seconds NUMERIC`, and `last_collected_at TIMESTAMPTZ`. Unique key: `(source_id, location_id, valid_at)`.
- `generation_mix` columns used by V05/V06: `generation_id BIGINT`, `source_id SMALLINT`, `fuel_id SMALLINT`, `period_start/period_end TIMESTAMPTZ`, `percentage NUMERIC(5,2)`. Unique key: `(source_id, fuel_id, period_start, period_end)`; `period_end > period_start`; percentage is constrained to 0–100.
- Migrations 001–006 do not change the columns or constraints of these five base tables according to the supplied reference; 006 adds Generation/Weather lineage triggers and changes writer access while preserving analytics SELECT.
- The supplied reference does not prove the deployed database matches the archived schema. Central Integration must verify the actual deployed revision before execution.

## 5. Generation eligibility and diagnostics aligned to T2

For each UTC hour and each of the nine expected fuels:

- Clip each source interval to `[H,H+1h)` using `GREATEST(period_start,H)` and `LEAST(period_end,H+1h)`.
- Calculate both summed covered duration and union covered duration as PostgreSQL `INTERVAL` values. A fuel is coverage-complete only when both equal exactly `INTERVAL '1 hour'`; do not use decimal-minute tolerances.
- Reject a fuel-hour with any actual overlap, incomplete interval coverage, or a NULL contributing percentage. Missing rows and NULL percentages remain unavailable; they are never converted to zero.
- Calculate the weighted percentage as `SUM(percentage × overlap_seconds) / 3600` only after exact one-hour coverage and no overlap.
- Require all nine expected fuels and zero unexpected catalog or unmapped fuel IDs before exposing the fixed Wind/Solar share. V05/V06 inspect `generation_mix` directly with a LEFT JOIN to `fuel_types` for this diagnostic; `unexpected_fuel_codes` exposes the labels. Completeness is evaluated before any optional fuel selection in V02; V05/V06 have fixed Wind/Solar outputs and no Fuel Type filter.
- Calculate the original total from `total_weighted_percentage_seconds / 3600.0`. Compute one nullable Boolean warning from `ABS(total_weighted_percentage_seconds - 360000) > 3600`; `generation_sum_status` consumes that same Boolean. Incomplete mix returns NULL warning. Exactly 99%/101% is not a warning; a strict deviation greater than 1 percentage point is a warning only. Do not normalize, rescale, delete, or reject an otherwise complete mix because of this warning.
- Set `any_nonstandard_source_interval` when any expected source interval either differs from 30 minutes OR has a start/end not aligned to the UTC half-hour grid (`date_bin(INTERVAL '30 minutes', endpoint, UTC origin)`). This is a warning only and does not independently disqualify a T2-eligible hour.
- Compare clipped interval-segment sets across the nine fuels and expose `common_interval_boundaries`, `common_interval_boundary_status`, and `distinct_interval_segment_sets` as diagnostics. Each signature uses DISTINCT clipped ranges; the empty signature is included in the distinct-set count. A missing interval set separately forces `common_interval_boundaries=NULL`. Overlap is diagnosed independently and remains an eligibility failure; boundary mismatch does not independently reject a mix when each fuel independently has exact one-hour continuous coverage.

This interpretation follows the approved T2 reference: Section 6 for per-fuel coverage/weighted aggregation, Section 7 for missing/unexpected fuel and original percentage-sum diagnostics, and Section 12 for non-gating common interval-boundary diagnostics. It also applies Jori's 2026-12-02 Day 5 directive. Do not edit the original T2 SQL, pipeline, schema, or migrations.

The generation source is resolved by `public.data_sources.source_name = 'carbon_intensity'`, matching the supplied T2 alignment reference and physical schema reference. Jori must still verify that the deployed database matches this documented mapping before execution.

## 6. Fixture interpretation

Approved D4-T2 fixture window: `[2026-11-23T16:00:00Z, 2026-11-23T17:00:00Z)`.

- **Sample A:** generation has only 30/60 covered minutes per fuel; all nine hourly fuel shares are expected NULL/ineligible. Weather H and H+1 rows exist for all three cities; H+1 sunshine is 0 seconds. Do not create a valid generation pair from Sample A.
- **Sample B:** the generation rows are a separate historical API response retrieved on 2026-11-26 and replace (not append to) Sample A generation. The two half-hour intervals provide 60/60 minutes for all nine fuels. Expected national hourly Wind share = 21.15%, Solar share = 0.05%, and sum = 100.05% (within the contract's 1 percentage-point warning threshold). Pairing these rows with Sample A weather yields three static city-hour rows.
- Sample B generation and Sample A weather do not establish one original common API snapshot. The static expected CSV is arithmetic/alignment evidence only, not database output, live card evidence or a correlation sample.
- With one UTC hour, the three city rows are not enough to claim a time-series relationship. Solar pairs all have zero sunshine, and the same national share repeats across cities; do not calculate a correlation coefficient.

## 7. Known caveats and dependencies

- Historical Open-Meteo default-model identity remains UNVERIFIED; sunshine H+1 retains the accepted T1 conditional-approval limitation.
- The local Phase 1/2 PostgreSQL runs used the pinned archived schema and synthetic fixtures. They do not verify deployed-schema/M006 identity, real project data, live data adequacy or production privileges.
- T06-09's local coverage check used a synthetic 30-minute fixture, not a historical replay of Sample A. Its nonstandard interval flag and sum-deviation warning are separate.
- T07-GEN-10's defensive unmapped/NULL analytic branch remains NOT RUN because the archived FK and NOT NULL constraints reject those rows. Do not weaken the approved schema.
- `contributing_generation_ids` is sourced through the catalog-mapped generation relation. Defensive unmapped/NULL IDs detected by a separate diagnostic are not included in that lineage array; no live source-to-metric trace was executed.
- Central Metabase card creation, numeric IDs, actual Date Range/City/Fuel widget bindings, saved state, refresh/cache behavior, reader privileges, screenshots and rendering remain Jori's integration/acceptance scope.
- V07 Coverage was executed. V07 Freshness is comment-only; approved safe R03 metadata and due mapping remain pending. The three R03 warning derivations are not a Freshness query execution.
- Jana's isolated PostgreSQL 18.7 synthetic runs were performed on fresh private clusters; Phase 2 shutdown evidence confirms the PID, socket and lock were absent. No Collector, live API, project database or central Metabase instance was used or modified.

## 8. Current cross-review and owner actions (v15)

This section is the current status. Sections 9–13 and 16–19 retain dated historical review snapshots and their earlier NOT RUN statements. Section 14 records the still-applicable V07 R02 coverage and R03 metadata boundary, and Section 15 contains the current T2 Section 12 interval-signature interpretation. Historical statements must not be read as the current execution state.

| Review / workstream | Current status | Evidence / boundary |
|---|---|---|
| Local Synthetic Validation | COMPLETED within the archived-schema synthetic scope | Phase 1: 357/357 checks; Phase 2: 169/169 SQL probes and 39/39 additional assertions. This is not live-data or deployed-schema acceptance. |
| Static Peer Review | Jana's J07 review of v14 COMPLETED at 20:49; Reema v03 REVIEWED source review recorded | Jana's requested documentation corrections are applied in v15. Jana's re-review of v15 remains PENDING. |
| Cross-query Runtime Parity | COMPLETED within the recorded synthetic scope | 51/51 four-query comparisons PASS; 41 comparisons reuse identity-matched Phase 1 J04/V05/V06 observations with current V02, while 10 use all four current outputs. T07-GEN-10 remains PARTIAL because its defensive analytical branch is NOT RUN. |
| Central Integration and Acceptance | PENDING — Jori | Deployed schema/M006 identity, actual Metabase cards and filter binding, rendering/refresh, approved R03 metadata, real-data adequacy, live lineage and central acceptance remain outside this owner package. |

Rital’s owner confirmation of original v15 is CONFIRMED on 2026-12-02 (Asia/Riyadh) per the forwarded record in the outer ZIP. Reema retains ownership of V02/V07 and her separate Validation/package; Jana retains ownership of J04/J05 and the execution evidence she produced; Jori retains central integration and acceptance.

## 9. T07 cross-review status — historical v06 snapshot (2026-12-02)

**Historical boundary:** Sections 9–13 and 16–19 preserve dated historical review snapshots; their NOT RUN/pending statements describe the date of those snapshots, not the current execution state. Section 14 records the still-applicable V07 R02 coverage/R03 metadata boundary. Section 15 contains the current T2 Section 12 interval-signature interpretation. Pre-v03 Reema V02 differences are historical. Current Phase 1/2 results, source provenance and v15 owner actions are recorded in Section 20.

This section records the earlier v06/v07 comparison state only. It is superseded by the current diagnostic and owner-comparison records in Sections 13–18.

- Jori authorized direct coordination and focused tests across V02, V05 and V06.
- T2 Section 6 requires each expected fuel to have exactly 60 minutes of summed and union coverage with no overlap and non-NULL percentages; the reference uses exact equality, not a decimal-minute tolerance.
- T2 Section 12 explicitly describes common interval-boundary comparison as complementary diagnostics, not a replacement for coverage/overlap checks. Therefore boundary mismatch is surfaced but is not an independent rejection condition when each fuel independently satisfies T2 coverage.
- V05/V06 have been updated to match the aligned V02 semantics. A further static comparison identified unmapped/NULL fuel-ID diagnostics missing from the original V05/V06; corrected in v06.
- Nine shared focused expected cases plus one additional unmapped-fuel-ID regression case (10 T07 cases total) are appended to `03_Validation/validation.csv`. SQL Actual remains NOT RUN; the Python model checks only validate expected behavior independently.


### 9.1 T07 three-query static alignment (2026-12-02)

**Inputs received**
- Reema's `D5-R-V02_generation.sql` — SHA-256: `18fae543834f544fc8571f1354f2b4a9c03f706941de4ce49d49b0f031fa1ef6`.
- Reema's `validation.csv` — 36 cases total; G1-01 through G1-12; all SQL statuses remain NOT RUN.
- Retal's V05/V06 from the prior v05 package, reviewed and corrected in this v06 package.

**Static expected parity matrix — not runtime evidence**

| Shared case | Expected V02 | Expected V05 | Expected V06 | SQL Actual |
|---|---|---|---|---|
| T07-GEN-01 Standard complete hour | Complete; Wind 30%, Solar 5%, sum 100% | Same national hour result | Same national hour result | NOT RUN |
| T07-GEN-02 Nonstandard but exact continuous hour | Eligible; warning true | Same | Same | NOT RUN |
| T07-GEN-03 One-microsecond gap | Incomplete; shares NULL | Same | Same | NOT RUN |
| T07-GEN-04 Overlap and uncovered tail (Reema G1-07) | Wind summed duration=60m but union=50m; overlap and tail gap true; incomplete; shares NULL | Same | Same | NOT RUN |
| T07-GEN-05 Different fuel interval boundaries, each fuel complete | Eligible; boundary diagnostic false | Eligible; boundary diagnostic false | Eligible; boundary diagnostic false | NOT RUN |
| T07-GEN-06 One expected fuel missing | Incomplete; all fixed shares NULL; boundary diagnostic NULL | Same | Same | NOT RUN |
| T07-GEN-07 Extra catalog fuel code | Incomplete; unexpected code reported | Same | Same | NOT RUN |
| T07-GEN-08 Sum deviation >1 percentage point | Complete with warning; no normalization | Same | Same | NOT RUN |
| T07-GEN-09 Fuel filter after full-mix validation | Wind filter does not bypass completeness | Fixed Wind output uses full-mix gate; no fuel filter | Fixed Solar output uses full-mix gate; no fuel filter | NOT RUN |
| T07-GEN-10 Unmapped/NULL fuel ID (additional regression) | Incomplete; `UNKNOWN_FUEL_ID` diagnostic | Corrected to same expected behavior | Corrected to same expected behavior | NOT RUN |

**Static findings and corrections**
- Exact coverage: all three require a per-fuel continuous one-hour interval, no actual gap/overlap, and exact interval duration; no decimal-minute tolerance.
- Weighted result: all use percentage × actual clipped seconds / 3600, only after completeness.
- Common boundaries: diagnostic only. V05/V06 return NULL when any expected fuel has no interval signature, matching V02's `signature_fuel_count < 9` availability. At v06 duplicate clipped ranges were still represented; v11 supersedes this by applying DISTINCT clipped ranges and counting empty signatures per T2 Section 12.
- Nonstandard: warning only for source intervals whose duration differs from 30 minutes or whose endpoints are not aligned to UTC half-hour boundaries.
- Unexpected fuel: V05/V06 now inspect `public.generation_mix` directly and LEFT JOIN `public.fuel_types`, so extra catalog codes and unmapped/NULL fuel IDs are not lost through the inner join in `generation_source`. Both count and expose unexpected labels; no source row is changed or deleted.
- Fuel completeness is evaluated over all nine expected fuels and unexpected codes before V02's optional Fuel Type filter; V05/V06 use fixed Wind/Solar outputs.
- Sum deviation >1 percentage point remains a warning only; original percentages are not normalized. At v06 V05/V06 exposed nullable `generation_sum_warning`; v11 then moved to the exact weighted numerator and one Boolean for warning/status. The pre-v03 supplied V02 still evaluated the percentage after division at that historical point; Reema v03 REVIEWED supersedes that source, as recorded in Section 20.4.

**Limitations**
- The matrix records static expected parity, not SQL Actual. No PostgreSQL execution, query result comparison, Metabase execution, or PASS claim has been made.
- The unmapped/NULL fuel ID regression fixture depends on schema constraints; if the schema disallows it, retain it as a defensive diagnostic code path and record the constraint evidence rather than inserting invalid data.
- Deployed schema identity and actual `fuel_types` uniqueness remain for central Integration to verify.


## 10. Historical Jana J07 independent review — initial correction cycle

Jana requested a concise peer review of the D5-T package covering:
- UTC time alignment and hourly grain.
- Weather-to-generation join keys and the H versus H+1 alignment.
- One-row-per-UTC-hour-per-city output grain.
- Prevention of join fanout and duplicate city-hour rows.
- Generation/weather coverage and valid-pair counts.

Static source evidence for review:
- `hours` × `expected_cities` defines the requested UTC hour/city grid.
- National generation is prepared per UTC hour in `fixed_generation` before joining to city rows.
- V05 joins weather at `valid_at = H`; V06 joins sunshine at `valid_at = H+1`.
- The supplied physical schema declares `locations.city` UNIQUE and `weather_hourly(source_id, location_id, valid_at)` UNIQUE; source-name lookup is also unique. These constraints support one weather row per selected city/time/source, subject to deployed-schema identity still being unverified.
- Pair eligibility and valid-pair/coverage counts are calculated at the city partition after the one-row-per-hour/city pairing logic.

Status: Jana's J07 review v02 has been received; the v13 correction candidate is prepared for Jana's re-review. This is still static code/schema verification only. PostgreSQL SQL execution, actual row-count uniqueness checks, and Metabase verification remain NOT RUN. No J07 acceptance is claimed.


## 11. Historical Reema T07 questions — pre-v03 static source review (2026-12-02)

> **Historical snapshot only:** this section records the original source-uniqueness and field-mapping discussion against Reema's earlier V02 package. Statements below that say Reema's V02 still needed exact warning/signature alignment describe that pre-v03 source only. They are superseded for current review by Reema's `D5-R_Reema_Generation_Quality_v03_REVIEWED.zip`, whose relevant definitions were statically reviewed and whose V02/V07 Coverage were included in Jana's Phase 2 runtime tests. Reema's SQL and Validation remain separately owned.

### 11.1 Source uniqueness

**Reference:** `D5-T_Physical_Schema_Reference_v01.md`, section **Exact base definitions**, `CREATE TABLE data_sources`:

```sql
CREATE TABLE data_sources (
    source_id SMALLINT GENERATED BY DEFAULT AS IDENTITY PRIMARY KEY,
    source_name TEXT NOT NULL UNIQUE,
    api_url TEXT NOT NULL
);
```

The same reference's **Migration review (static)** states that Migrations 001–006 do not alter the columns or constraints of the five base analytical tables. Thus the approved schema has a UNIQUE constraint on `data_sources.source_name`.

**V02 behavior:** `source_reference` counts rows named `carbon_intensity`, sets `source_id` only when `matching_source_count = 1`, and gates Generation reads on that count.

**V05/V06 behavior:** the Generation source CTE joins `data_sources` by `source_id` and filters `source_name = 'carbon_intensity'` directly. Under the approved UNIQUE constraint, at most one source row can match. If no matching row exists, the join supplies no Generation rows and the expected hour is incomplete. Therefore the two source-selection approaches are logically compatible under the approved schema.

**Boundary of evidence:** this is a static confirmation from the supplied physical-schema reference, which records that it was reviewed against `schema.sql` and Migrations 001–006. The remote commit identity and deployed database constraint were not independently queried here. Central Integration must verify deployed schema identity before runtime execution. V02's explicit count guard remains a useful defensive check; no SQL change is required solely for this mapping.

### 11.2 Field mapping

| V02 field | V05/V06 field | Semantic comparison |
|---|---|---|
| `sum_pct` | `generation_sum_pct` | Equivalent: national sum of all nine duration-weighted hourly fuel shares. Both are NULL unless the full nine-fuel set is complete and no unexpected fuel is present. |
| `sum_warning` | `generation_sum_warning` | Historical pre-v03 V02 mapping: the then-supplied V02 evaluated `ABS(sum_pct - 100) > 1` after division, while V05/V06 v11 used the exact weighted numerator. Reema v03 REVIEWED supersedes that earlier V02 behavior; its current definition is recorded in Section 20.4. No normalization. |
| `common_interval_boundaries_match` | `common_interval_boundaries` | Equivalent nullable, non-gating diagnostic over clipped interval-segment signatures. TRUE if all nine signatures match; FALSE if all nine exist but differ; NULL if any expected fuel has no interval signature. |
| `nonstandard_interval_flag` | `any_nonstandard_source_interval` | Equivalent at UTC-hour grain. V02 tests exact membership in the two UTC half-hour slots belonging to H; V05/V06 test 30-minute duration plus UTC half-hour-aligned endpoints. Since H is UTC-hour-aligned, these identify the same overlapping source intervals. Warning only, not an eligibility gate. |

This paragraph describes the pre-v03 source comparison only. Its statement that V02 still needed the exact pre-division comparison and T2 Section 12 signature alignment is historical and superseded by Reema v03 REVIEWED. Current Reema v03 warning/signature definitions are summarized in Section 20.4 and were included in Phase 2. The boundary diagnostic remains non-gating under the approved T2 interpretation.

### 11.3 Validation ownership and status

- At the time of this historical v08 static review, Rital's `03_Validation/validation.csv` had 24 planned cases and SQL statuses `NOT RUN`; the later local execution disposition is recorded in Sections 19–20.
- Reema's supplied `validation.csv`: 36 cases, maintained separately by Reema; not merged into Rital's file.
- `T07-GEN-10` remains in Rital's file as an additional defensive unmapped/NULL fuel-ID regression case.
- At that historical point, no PostgreSQL execution or actual cross-query comparison had occurred. This statement is superseded by the Phase 1/Phase 2 results in Sections 19–20.
- Deployed `data_sources.source_name` constraint identity remains for central Integration to verify against the actual target database.


## 12. Historical Reema confirmation — v08 T07 joint static review (2026-12-02)

> **Historical snapshot only:** Reema's confirmation here concerned the v08 static review and did not constitute SQL runtime acceptance at that time. The later Phase 1/Phase 2 execution status is recorded in Sections 19–20; the current Reema source is v03 REVIEWED, not the earlier v02/v08 comparison snapshot.

Reema reviewed `D5-T_Rital_Weather_Analytics_v08.zip` against her V02 and explicitly confirmed:

- `data_sources.source_name TEXT NOT NULL UNIQUE` in the approved Physical Schema Reference establishes source-name uniqueness; `matching_source_count = 1` in V02 and direct source-name matching in V05/V06 are logically compatible.
- The four field mappings in Section 11 are semantically equivalent, including their calculation conditions, NULL behavior, and warnings.
- `common_interval_boundaries` remains diagnostic only; differing boundaries do not reject an hour when each fuel satisfies the approved T2 coverage requirements.
- Reema's Validation remains independent from Rital's Validation.
- At the time of this v08 static review, PostgreSQL Runtime and Actual SQL Comparison had not yet been run; the later Phase 1/Phase 2 results are recorded in Sections 19–20.

**Decision:** The joint T07 static comparison questions are CONFIRMED by Reema. The static cross-review portion is closed. This is not SQL runtime acceptance and does not close the entire D5-T package.

**Historical pending state at the v08 review:** Jana's re-review, shared local PostgreSQL execution and actual cross-query comparison had not yet occurred. Those local stages were subsequently completed as recorded in Sections 19–20; central integration and acceptance remain pending with Jori.


## 13. Jana J07 review v02 — historical findings and correction record (2026-12-02)

### J07-F06 — paired_rows projection defect (corrected and rechecked in v11)

In v09, V05 and V06 defined the following five fields in `fixed_generation` and referenced them in the final SELECT, but did not project them from `paired_rows`:
- `unexpected_fuel_codes`
- `generation_sum_warning`
- `common_interval_boundaries`
- `common_interval_boundary_status`
- `distinct_interval_segment_sets`

Version v10 first added the corresponding `g.<field>` projections to `paired_rows`; v11 rechecked all five in both V05 and V06, confirmed `scored` selects `*` from `paired_rows`, and confirmed all five are exposed by the final SELECT. No join keys, join types, filters, output grain, pair eligibility expressions, or window counts were changed for this fix.

Static verification checked the presence of all five fields in `fixed_generation`, `paired_rows`, and the final SELECT for both queries. This is source-level verification only; it is not SQL parsing or PostgreSQL execution. Expected runtime error class in the defective version was `42703` (undefined_column); no runtime error was observed because runtime was not run.

### J07-F02 — exact sum-warning threshold (corrected in v11)

Previously, the warning compared the sum of per-fuel numeric percentages after each fuel's weighted numerator had already been divided by 3600. Version v11 creates `sum_weighted_percentage_seconds` in the base quality aggregate, derives one nullable `generation_sum_warning` Boolean from the exact summed numerator, and makes `generation_sum_status` consume that same Boolean:

`ABS(sum_weighted_percentage_seconds - 360000) > 3600`

The displayed `sum_pct` remains `sum_weighted_percentage_seconds / 3600.0`. This preserves the strict rule: exactly 99.000% or 101.000% does not warn; 98.999% or 101.001% does warn. T07-GEN-11 and T07-GEN-12 document these expected cases. They remain NOT RUN.

### J07-F01 — dashboard configuration (aligned to J05)

- V05 has two independent scatterplot cards backed by the same query: 80m (X=`national_wind_share_pct`, Y=`wind80_kmh`) and 180m (X=`national_wind_share_pct`, Y=`wind180_kmh`).
- V06 scatterplot: X=`national_solar_share_pct`; Y=`sunshine_seconds`.
- V03: Wind Speed Line Chart plus separate Wind Direction Table.
- V04: Sunshine Duration Line Chart; `hour_utc` is output H and `sunshine_for_hour_utc` / `sunshine_valid_at_utc` identify the H+1 source boundary.

This is a configuration-only alignment; SQL outputs and analytical grain are unchanged.

### J07-F03 — shared Generation diagnostics and owner alignment

V05/V06 retain `fuel_set_complete=false` when any unexpected catalog/unmapped fuel exists; this matched the pre-v03 Reema V02 source supplied during this historical review and follows the full-mix gate in Jori's directive. Reema v03 REVIEWED is the current owner source and was included in Phase 2. Jana's J07 review at that time reported that Jana V01 left `fuel_set_complete=true` when an unexpected catalog fuel existed while making share/sum NULL. Jana owns that query; it was not edited here.

V05/V06 `any_nonstandard_source_interval` flags either non-30-minute duration or endpoints not aligned to UTC half-hour boundaries, matching T2 and the pre-v03 Reema V02 interpretation reviewed at that time. Reema v03 REVIEWED is the current source and was included in Phase 2. Jana's J07 review at that time reported that Jana V01 checked only fixed Wind duration; this was a Jana-owned historical finding.

V05/V06 common-boundary availability is based on the presence of all nine interval signatures, not on fuel-set completeness; it returns NULL when any expected fuel has no interval signature. This was compared at the time with the pre-v03 Reema V02 diagnostic availability rule; Reema v03 REVIEWED is the current owner source and its relevant definitions were included in Phase 2. Jana's J07 review reported a different availability gate in Jana V01; that historical Jana-owned finding was not changed in this Rital package.

### J07-F04 — lineage provenance limitation (documented)

`contributing_generation_ids` is built from `generation_source`, which inner-joins `generation_mix` to `fuel_types`. Therefore, a row with a NULL or unmapped `fuel_id` detected by the separate `unexpected_fuels` LEFT JOIN diagnostic is not included in `contributing_generation_ids`. Extra catalog fuel codes with a valid `fuel_types` mapping are included. The approved physical schema declares `fuel_id NOT NULL` and a foreign key, so NULL/unmapped IDs should not occur in a conforming deployment; this diagnostic is defensive for schema drift or nonconforming fixtures. No lineage ID is fabricated and no query expansion was made.

### J07-F05 — documentation cleanup

- Updated the T06/T07 expected-case document header to v11 and execution inventory to 24 cases.
- Kept Integration Notes section numbering unique and chronological.
- Reconciled Contribution Log entries so each dated action is inside its table and assistant support is not attributed as a team-member contribution.
- Clarified that V04 `hour_utc` is the output hour H, while `sunshine_for_hour_utc` and `sunshine_valid_at_utc` identify the H+1 source boundary.

### Remaining J07 status

Historical status at the v13 correction-candidate stage: F06, F02, F01, F04 and F05 had been corrected/documented in Rital's package. V05/V06 followed T2 Section 12 for DISTINCT signatures and empty-set counting. Cross-owner alignment was still pending then: the pre-v03 Reema V02 source had post-division warning comparison and non-DISTINCT/NULL signatures; Jana V01 differences were recorded from Jana's J07 review and awaited Jana-owned updates. The actual Jana V01/J04 SQL package was not present in the source files available for that v11 build, so no independent byte-level review was claimed at that point. Jana's v13 re-review and local PostgreSQL results were pending then. These statements describe the v13-era review only and are superseded by Reema v03 REVIEWED and the Phase 1/Phase 2 evidence in Sections 19–20. No Jana-owned SQL was modified in this Rital package.


### V04 H/H+1 field naming clarification

For V04, `hour_utc` identifies the displayed output hour H. `sunshine_valid_at_utc` identifies the source timestamp H+1 whose sunshine value belongs to output hour H. The latter is a provenance/alignment field, not a second output hour or a replacement for `hour_utc`.


## 14. V07 coverage and R03 freshness mapping

Reema's R02 V07 output defines Weather coverage at `(city, metric)` grain for five metrics:
- `wind_speed_80m`, `wind_direction_80m`, `wind_speed_180m`, `wind_direction_180m` at H.
- `sunshine_duration_seconds` at H+1 for displayed hour H.

D5-T V03/V04 outputs map to those metrics by city and UTC hour. Central cards may display V07 `expected_count`, `stored_count`, `usable_count`, `missing_count`, `unusable_or_missing_count`, `coverage_pct`, and `coverage_status`; preserve V07's distinctions between missing row, stored NULL, and valid zero.

V07 explicitly implements R02 coverage only and excludes R03 freshness/outcome fields. Reema's R03 logical fields `last_successful_observation_utc`, `last_successful_run_utc`, `last_change_utc`, and `outcome` remain PENDING approved safe metadata mapping. Do not derive them from `last_collected_at`, valid time, row counts, or coverage ratios. The row timestamp in V03/V04 is not an approved latest-successful-observation indicator.

## 15. T2 Section 12 interval signature reconciliation

T2 Section 12 forms per-fuel signatures using DISTINCT clipped interval boundaries and counts distinct signature arrays across the nine expected fuels, including the empty array. Version v11 implements this in V05/V06:
- `ARRAY_AGG(DISTINCT tstzrange(...))` deduplicates repeated clipped ranges within a fuel signature.
- `COUNT(DISTINCT clipped_interval_segments)` includes empty arrays.
- `fuels_with_no_intervals` remains a separate diagnostic.
- `common_interval_boundaries` remains NULL if any expected fuel has no intervals; otherwise it is TRUE/FALSE according to the number of distinct sets.
- Overlap remains separately diagnosed and remains a per-fuel eligibility failure. Signature deduplication does not hide the overlap predicate.

**Historical Reema V02 difference (pre-v03 REVIEWED):** `interval_signature` uses `ARRAY_AGG` without DISTINCT and remains NULL for a missing signature; `COUNT(DISTINCT interval_signature)` excludes NULL. Thus its `distinct_interval_sets` count differs from T2/v11 in duplicate-range and missing-signature diagnostic cases. V02's `common_interval_boundaries_match` remains NULL when fewer than nine signatures exist. This paragraph describes the earlier V02 source only; it is not the current Reema implementation. Reema v03 REVIEWED is the current owner source and its relevant warning/signature behavior was included in Phase 2.

## 16. Exact shared Generation comparison status — historical pre-v03 snapshot

Reema's earlier pre-v03 V02 source used for this historical static comparison: `D5-R-V02_generation (2).sql`, SHA-256 `18fae543834f544fc8571f1354f2b4a9c03f706941de4ce49d49b0f031fa1ef6`. The accompanying `validation (2).csv` contains 36 cases (G1-01 through G1-12 plus the other R02/R03 cases); the V02 hash is referenced in that validation file. The two owner Validation files remain separate.


| Rule | Rital V05/V06 current package (v13 at the time) | Historical pre-v03 Reema V02 supplied version | Jana V01 per J07 review (source not independently inspected) |
|---|---|---|---|
| Extra/unmapped fuel in `fuel_set_complete` | FALSE; fixed share/sum NULL | FALSE; fixed share/sum NULL | J07 reports TRUE while share/sum NULL; Jana-side correction required |
| Sum warning threshold | Exact weighted numerator before division; shared nullable Boolean for warning/status | Post-division `ABS(sum_pct - 100) > 1`; Reema-side precision alignment required | J07 reports exact numerator comparison |
| Nonstandard interval | Duration != 30m OR endpoint not UTC half-hour aligned | Exact two UTC half-hour slots (equivalent for UTC-hour H) | J07 reports duration-only diagnostic; Jana-side alignment required |
| Common-boundary availability | NULL when any expected fuel signature missing; diagnostic only | NULL when signature count < 9; diagnostic only | J07 reports gated by complete mix; Jana-side alignment required |
| Distinct clipped segments | DISTINCT per signature; empty arrays included | No DISTINCT; missing signatures NULL/excluded | T2 Section 12 is the controlling reference; Jana-side comparison pending source |

This table is a static source/review comparison, not SQL execution evidence. No owner-owned query outside this D5-T package was modified.


## 17. v12 audit correction and release boundary — historical snapshot

The v11 Validation expected-case document incorrectly stated 12 T07 cases and 0/22, while `03_Validation/validation.csv` contains 14 T07 cases and 24 total cases. v12 corrects the inventory to 10 T06 + 14 T07 = 24; no case status was changed and all 24 remain `NOT RUN`.

**Do not treat v12 as final accepted delivery.** Remaining requirements outside the Rital-owned static corrections:
1. Reema-owned V02 must be aligned to the exact weighted-numerator warning and T2 Section 12 DISTINCT/empty-signature counting, or the owners/leader must formally approve a different shared definition.
2. Jana-owned V01/J04 must be checked against the same canonical definitions. The actual Jana V01/J04 SQL was not included in the inspected source set; the comparison in this package is based on Jana's J07 v02 review record only.
3. Shared PostgreSQL synthetic execution for all four queries (V03–V06), followed by actual result comparison for V02/V05/V06 and any approved Jana query, remains NOT RUN.
4. Metabase card/filter/Date Range adapter binding, refresh and central coverage/freshness mapping remain unverified. V07 currently documents R02 coverage; approved R03 freshness metadata is still pending.

The current environment has no `psql`, Docker CLI, PostgreSQL driver, or SQL parser available. No runtime execution is claimed. Jana's re-review and Jori's central acceptance remain pending.


## 18. v13 documentation reconciliation and release boundary — historical snapshot

This revision is a documentation-only cleanup of v12. It corrects the README's overbroad `STATIC ALIGNMENT REVIEWED` wording to **PARTIALLY STATICALLY REVIEWED — CROSS-OWNER PARITY NOT CLOSED**; clarifies that Reema's confirmation covered source uniqueness and the original field-mapping concepts, not the later-identified exact warning/signature implementation differences; updates the Dashboard Config and Expected Cases revision labels to v13; and changes the T07 cases to explicitly describe target shared outcomes after owner alignment rather than claiming current V02/V05/V06 parity.

No SQL file, fixture, `validation.csv` row, expected case logic, or test status was changed in v13.

**Remaining before final acceptance:**
1. Reema-owned V02: align the exact weighted-numerator warning and T2 Section 12 DISTINCT/empty-signature diagnostics, or obtain an explicit approved alternative.
2. Jana-owned V01/J04: obtain and inspect the actual SQL, then align the full-mix gate, nonstandard-interval diagnostic, and common-boundary availability with the approved shared definitions.
3. Shared PostgreSQL synthetic execution and actual result comparison for V03–V06 plus the relevant Generation owner queries remain `NOT RUN`.
4. Central Metabase card creation, Date Range adapter/filter binding, refresh, and approved R03 freshness mapping remain unverified.
5. Jana's v13 re-review and Jori's central acceptance remain pending.

No operational PASS or final D5-T acceptance is claimed.


## 19. v14 Phase 1/2 local execution evidence and owner review — historical snapshot (2026-12-02)

### 19.1 Pinned inputs and integrity

The companion archive is `D5-T_Rital_Phase2_Evidence_and_J07_Review_v01.zip`, SHA-256 `658e864af7014fe96def73b35676a36f530a955d8630d3be811fd441a56d4c2b`. Its outer manifest verifies 19/19 entries and the canonical v13 archive is byte-identical to the v13 package used for the tests.

Pinned owner archives:
- Rital v13: `c7e15e3fcdf1c35668c12a13c234cb463a7e1eb134a8f59426981ca2ca991886`.
- Jana v05: `b2f101dd1480c2d36acb851f5d753da9eb4338d6442681b3b2525ad6a5d71b82`.
- Reema v03 REVIEWED: `d94cc80e3fd91acdfc70e31fe298ee48f2c2b4907d7f1fd1bf21d8398405c93a`; its V02 SQL header is internal revision v04.

The original Rital V03–V06 SQL hashes match the Phase 1 source hashes. Phase 2 confirms the J04/V05/V06 original query hashes match Phase 1. Reema V02 and V07 Coverage hashes match the pinned v03 REVIEWED archive. Parameter adapters changed only query parameter placeholders; owner SQL files were not modified.

### 19.2 Actual execution summary

**Phase 1 — PostgreSQL 18.7 synthetic scope**
- 357/357 checks PASS, 0 FAIL.
- Rital V03, V04, V05 and V06: 59 matched final-query probes each (236 total).
- V05/V06: 18 additional internal diagnostic projections, separately identified from final SELECT outputs.
- J04/V05/V06: 41 national-parity records.
- Other checks include City invariance and physical constraint probes.

**Phase 2 — PostgreSQL 18.7 synthetic scope**
- 169/169 SQL probes PASS: V02 101, V07 Coverage 38, J04 10, V05 10, V06 10. Four intentional invalid-parameter probes returned their expected SQLSTATE 42804/22007.
- 51/51 four-query comparisons PASS. 41 use identity-matched Phase 1 J04/V05/V06 observations with current V02; 10 use four current outputs.
- 39/39 additional assertions PASS: 28 V02 Fuel-invariance assertions, 8 V07 dimension-invariance assertions and 3 R03 warning-count derivations.
- The Phase 2 cluster used a private Unix socket, no TCP listener, and a fresh cluster. `shutdown.json` records successful shutdown verification and absence of PID, socket and lock.

The 41 reused counterpart rows are not counted as new SQL executions. They remain valid for this scoped comparison because the J04/V05/V06 original source hashes match the Phase 1 tested hashes. V03/V04 were not rerun in Phase 2 because their Phase 1 evidence remains applicable and their SQL is unchanged.

### 19.3 Rital's 24-case disposition

- T06-01 through T06-10: PASS within Phase 1 local synthetic scope; not rerun in Phase 2.
- T07-GEN-01 through T07-GEN-09 and T07-GEN-11 through T07-GEN-14: PASS within Phase 2 shared synthetic scope.
- T07-GEN-10: PARTIAL only. The archived schema rejected invalid `fuel_id` with SQLSTATE 23503 and NULL `fuel_id` with SQLSTATE 23502. The defensive analytical branch remains NOT RUN; no full case PASS is claimed.

Case-level mapping and exact probe/comparison references are recorded in `03_Validation/validation.csv`, `evidence/Rital_24_Case_Map.csv`, `evidence/Rital_v13_readonly.csv`, `evidence/Four_Query_Comparisons.csv`, `Historical_Phase1/executed.json`, `Phase2/Runtime_Probe_Index.csv` and `Phase2/executed.json` inside the companion archive.

### 19.4 Required interpretation clarifications

- T06-09, T07-GEN-02 and T07-GEN-05: `any_nonstandard_source_interval=TRUE` is independent from `generation_sum_warning`. When the complete mix totals 100%, the nonstandard flag is TRUE and the sum-deviation warning is FALSE.
- T06-09: the local coverage fixture was synthetic 30-minute coverage, not a replay of historical Sample A.
- T07-GEN-09: V02 Fuel predicate invariance passed for complete and missing-fuel mixes (Phase 2 runtime records 19 and 42; four-query comparison rows 1 and 14). Complete Wind share remained 30%; incomplete mix remained NULL. V05/V06 fixed Wind/Solar outputs have no generic Fuel filter. Actual Metabase widget binding remains NOT RUN.
- T07-GEN-11/12: the strict threshold is `ABS(total_weighted_percentage_seconds - 360000) > 3600`; exactly 99.000% and 101.000% return FALSE, while 98.999% and 101.001% return TRUE. The just-beyond values use two-scale 6/54-minute source intervals and `NUMERIC(5,2)`.
- T07-GEN-10: record constraint rejection only; do not claim the defensive query branch passed.
- T07-GEN-13/14: final SELECT results are distinct from test-only internal diagnostic projections. Internal outputs are evidence of internal overlap/zero-interval behavior, not additional delivered columns.

### 19.5 J07 F01–F06 disposition

- **F01 — Dashboard axes and controls:** J05 axis specifications and local City SQL cases were checked. Actual Metabase widget metadata, Date Range adapter binding and rendering remain central.
- **F02 — Exact sum warning:** V05/V06 exact weighted-numerator warning and status were exercised in local SQL cases; Phase 2 also checked the Reema V02 threshold.
- **F03 — Shared Generation diagnostics:** tested fields matched across J04, V02, V05 and V06 within the recorded comparisons. The 51 comparisons retain the 41/10 execution distinction.
- **F04 — Lineage:** registered extra catalog fuel diagnostics were tested. Invalid/unmapped and NULL IDs were rejected by archived FK/NOT NULL constraints; defensive branch and live lineage remain untested.
- **F05 — Documentation:** v14 reconciles current Validation, expected-case wording, owner versions, evidence references, contribution and central limitations.
- **F06 — Five projected columns:** all five fields were present in the actual V05/V06 final outputs and their values/types were checked in Phase 1.

### 19.6 Reema v03 review and remaining central work

A focused static review of Reema v03 REVIEWED V02 confirmed the exact weighted-numerator comparison, shared warning/status semantics, `BOOL_OR` national nonstandard flag, separate union/summed durations, `DISTINCT` clipped signatures, empty signature counting and diagnostic boundary status. This is a static source review; the separate Phase 2 V02/V07 execution is Jana's runtime contribution.

Still NOT RUN/PENDING:
- Metabase card creation, actual saved widget metadata, Date Range/City/Fuel binding, rendering, refresh/cache and screenshots.
- Deployed schema/M006 identity and effective central reader privileges.
- Approved R03 safe freshness/due metadata and actual freshness outcome.
- Real-data coverage, data adequacy, and live source-to-metric lineage.
- Jori's central integration and final acceptance.
- At the end of v14, Rital's explicit owner confirmation and Jana's final review of v14 were pending. Jana subsequently reviewed v14 at 20:49 and requested the documentation corrections recorded in Section 20; Rital's explicit v15 owner confirmation remains pending.

No SQL file, static Sample B CSV or prior accepted evidence was changed in v14.


## 20. v15 current review, evidence provenance and acceptance boundary (2026-12-02)

### 20.1 Jana's v14 review and v15 correction scope

Jana's review of `D5-T_Rital_Weather_Analytics_v14.zip` recorded ZIP Integrity PASS, SHA256SUMS 11/11 MATCH, four SQL files byte-identical to v13, 24/24 Validation Case IDs preserved, Sample B unchanged, and no new proven SQL defect requiring a query edit. Her reference audit reported 381/381 Phase 1 references, 43/43 Phase 2 comparison references and 43/43 V02 runtime references verified. The v15 update is documentation-only: current T07 status, historical Reema wording, Integration Notes revision, provenance, contribution attribution/table continuity and one duplicate GEN-10 evidence pointer are corrected. No analytical SQL or original execution evidence is changed.

### 20.2 Phase provenance and source hashes

| Stage | Canonical source evidence | SHA-256 |
|---|---|---|
| Phase 1 input | Jana v02 archive, recorded in Phase 1 `Input_SHA256SUMS.txt` | `3f13b00f0263111024605558795c26b869105d229731f1017b6a7fbc8e4aeb7b` |
| Phase 1 output / Phase 2 owner SQL input | Jana v03 archive, recorded in Phase 2 `Input_SHA256SUMS.txt` | `23611ffaf42dd7ea3bd428fbeb8df9e8ed6f83fd6ad0af8b542536eaa7e520ba` |
| J04 SQL source | `D5-J-V01_carbon_generation.sql` | `92252d71a23db23f206ea01197b703a6ea853108a3384e3112bfb6a389d434df` |
| Phase 2 harness | `03_Validation/Phase2/run_phase2.py` retained in Jana v05 | `f0589f13e53542b41d8fc4c20cb6cf776bbfa9308aa8ab2fb2da0235a5a0f24b` |
| Runtime context | `03_Validation/Phase2/Runtime_Context.json` | `9ba5e5758d031d77487dc035376d858619080fe6dd52b4ed1174273c3a30eeac` |
| Jana v05 canonical evidence archive | `D5-J_Jana_Carbon_Metabase_v05.zip` | `b2f101dd1480c2d36acb851f5d753da9eb4338d6442681b3b2525ad6a5d71b82` |
| Shared Phase 1/2 companion | `D5-T_Rital_Phase2_Evidence_and_J07_Review_v01.zip` | `658e864af7014fe96def73b35676a36f530a955d8630d3be811fd441a56d4c2b` |
| Reema tested owner archive | `D5-R_Reema_Generation_Quality_v03_REVIEWED.zip` | `d94cc80e3fd91acdfc70e31fe298ee48f2c2b4907d7f1fd1bf21d8398405c93a` |
| Rital tested owner archive | `D5-T_Rital_Weather_Analytics_v13.zip` | `c7e15e3fcdf1c35668c12a13c234cb463a7e1eb134a8f59426981ca2ca991886` |

Phase 1's `File_Changes.tsv` records Jana v02 as the source baseline and the v03 output changes. The J04 original/prepared SQL hash is `92252d71...` in Phase 1 and remains the same in Phase 2. Phase 2's `Input_SHA256SUMS.txt` pins the Jana v03 owner archive. The Phase 2 harness file hash matches `Runtime_Context.json.reviewed_harness_sha256`. The assembly audit separately verified Jana v02/v03 in the private Phase 2 reference archive and the supplied pre-runtime v04 artifact. None is shipped as an additional owner archive. The J04 SQL file hashes are independently cross-checked in both phases, and the Phase 2 harness hash is independently recomputed against `Runtime_Context.json.reviewed_harness_sha256`. Jana v05 is the canonical evidence archive. Its internal manifest verifies 36/36. Team Assembly v02 contains the recovered historical companion with its verified original SHA-256 and 19/19 manifest entries. Its case map, comparison and J07 extracts match the retained shared and Jana files. The outer `Evidence_Resolution.md` locates the original companion and canonical execution records.

### 20.3 Comparison counts and evidence references

- Phase 1: 357/357 synthetic checks PASS.
- Phase 2: 169/169 SQL probes, 51/51 four-query comparisons and 39/39 additional assertions PASS.
- The 51 comparison records cover 54 national hours. 41 reuse identity-matched Phase 1 J04/V05/V06 observations and compare them with current V02; they are not 41 new SQL executions. Ten comparisons execute all four current outputs.
- Rital's case map contains 24/24 unique case IDs. Its 381 Phase 1 reference indices are within the 357 Phase 1 checks; 43 Phase 2 comparison references resolve within the 51 comparisons; and 43 V02 runtime references resolve to V02 records in the Phase 2 runtime index.
- The duplicated textual pointer to Phase 1 records [353, 354] in T07-GEN-10 was removed from Rital's Validation. The original records remain preserved in Jana's evidence archive. SQLSTATE 23503 (Foreign Key) and 23502 (NOT NULL) remain constraint-only evidence; the defensive analytical branch remains NOT RUN.

### 20.4 Current Reema status versus historical V02 notes

The old V02 differences in Sections 15–16 are historical pre-v03 comparisons. The tested owner source was `D5-R_Reema_Generation_Quality_v03_REVIEWED.zip` (V02 SQL internal revision v04). The approved owner archive is Reema v05 (see the outer confirmation). Its V02 and V07 Coverage match those tested bytes. The v05 Freshness file is a comment-only specification. Its exact weighted-numerator warning, national nonstandard flag, separate union/summed durations, DISTINCT clipped signatures, empty-signature count and common-boundary diagnostics were reviewed statically; V02 and V07 Coverage were also executed by Jana in Phase 2. Reema's SQL, Validation and package remain Reema-owned and unchanged in this D5-T package.

### 20.5 Team contribution and current acceptance state

- **Jana:** executed Phase 1/Phase 2 PostgreSQL 18.7 synthetic tests with Codex-assisted harnessing; tested Rital V03–V06, Reema V02/V07 Coverage and Jana J04; ran cross-query comparisons, Fuel/dimension invariance and additional assertions; supplied runtime evidence and shutdown records; completed J07 review of Rital v14 and requested the v15 documentation corrections.
- **Rital:** assigned owner of V03–V06 and T05/T06/T07 deliverables; owns the query design/maintenance, Validation cases, dashboard specification, prior J07 corrections, focused static review of Reema v03, and review/update of her own evidence and package. Original v15 owner confirmation is recorded as CONFIRMED on 2026-12-02 (Asia/Riyadh).
- **Reema:** retains ownership of V02, V07 Coverage/Freshness and her independent Validation/package; her v03 REVIEWED sources were used in Phase 2 without transferring ownership.
- **Jori:** retains central deployed-schema/M006 verification, actual Metabase cards and widget binding/rendering, refresh/serving, safe R03 metadata, real-data adequacy, live lineage and final central acceptance. These are not claimed as completed.
- **Assistant support:** assisted with file inspection, documentation corrections, evidence-reference checks and package integrity only; it is not a team member and is not credited with Jana's runtime execution or Rital's owner approval.

**Current state:** Local synthetic SQL validation is complete within the documented scope; T07-GEN-10 remains PARTIAL; Jana's v14 review is complete; Rital confirmed original v15 and authorized the documentation-only delivery copy. Jana’s v15 re-review remains pending. Central integration and acceptance remain pending with Jori.

## Final assembly evidence route

Use `06_Assembly_Notes.md` for original versions and the approval record. The outer `Evidence_Resolution.md` resolves the preserved validation pointers and distinguishes supplied source bytes from historical references. The dated shared addendum and the recovered original GEN-09 erratum resolve the obsolete T07-GEN-09 limitation. The outer scope matrix separately documents remaining NOT RUN and PARTIAL cases.
