# D5-T — Dashboard Configuration (T05)

**Owner:** Rital  
**Revision:** v15  
**Status:** Card specification retained; local SQL behavior verified on synthetic PostgreSQL fixtures. Central Metabase card creation, widget binding, rendering and verification remain NOT RUN.

> V03–V06 are logical output/card IDs. Numeric Metabase Card IDs are assigned by Jori during central integration; none are invented here.

## Shared filter mapping

| Filter | Type | SQL variable | Applies to | Behavior |
|---|---|---|---|---|
| Date Range | Required DateTime start/end | `start_utc`, `end_utc` | V03–V06 | Offset-aware UTC; half-open `[start_utc,end_utc)`; whole-hour boundaries; maximum 48-hour display window |
| City | Optional Text | `city` | V03–V06 | London, Manchester, Edinburgh; limits city rows only |
| Fuel Type | Not applicable | — | V05/V06 | Do not add: V05 is fixed Wind and V06 is fixed Solar |

No City filter may change the national Generation source/denominator. National shares are calculated before joining to the three city rows.

## V03 — Wind Speed & Direction

- **Card ID:** V03 (logical; numeric ID pending central creation)
- **Title:** Wind Speed & Direction by City
- **Visualization:** Wind Speed Line Chart plus a separate Wind Direction Table. Do not average or plot direction as an ordinary scalar mean.
- **X-axis:** `hour_utc` (UTC)
- **Y-axis / series:** `wind80_kmh`, `wind180_kmh`; split/compare by `city` and height.
- **Wind Direction Table:** show `direction80_deg` and `direction180_deg` in degrees at the same H timestamp, preserving raw values; no arithmetic mean or smoothing across the 0°/360° boundary.
- **Units:** km/h; degrees.
- **Filters:** Date Range + City.
- **Null/missing:** Missing H row and per-field NULL are shown as gaps/statuses; zero speed or 0° direction is not converted to NULL.
- **Lineage field:** `wind_weather_id` is retained for central source-to-metric tracing only; do not use it as a chart series or grouping.
- **Interpretation:** Instantaneous model-forecast wind values at the start of UTC hour H, not hourly-average or observed station measurements.
- **Constraints:** Three model grid locations are labelled by their requested city names; they are not city-wide spatial averages.

## V04 — Sunshine Duration

- **Card ID:** V04 (logical; numeric ID pending central creation)
- **Title:** Sunshine Duration by City
- **Visualization:** Time-series line chart.
- **X-axis:** `hour_utc` (UTC)
- **Y-axis:** `sunshine_seconds`
- **Series:** `city`
- **Units:** seconds per preceding hour.
- **Filters:** Date Range + City.
- **Alignment:** For output hour H, use `sunshine_valid_at_utc = H + 1 hour`. The H+1 row is retrieved even when it lies exactly at the visible `end_utc` boundary.
- **Null/missing:** `0` is a valid model value; NULL value and missing H+1 row remain gaps with separate statuses. Never apply `COALESCE(...,0)` or `NULLIF(value,0)`.
- **Lineage field:** `sunshine_weather_id` is retained for central source-to-metric tracing only; do not use it as a chart series or grouping.
- **Interpretation:** Modelled sunshine duration accumulated over `[H,H+1h)`, based on the following boundary row.
- **Constraints:** Historical default-model identity remains UNVERIFIED; retain the T1 conditional-approval caveat.

## V05 — Wind vs Wind Generation

- **Card ID:** V05 (logical; numeric ID pending central creation)
- **Title:** Wind Speed vs National Wind Generation Share
- **Visualization:** Two independent Scatterplot cards, both backed by the same V05 SQL query; retain a separate table/detail view for incomplete rows and pair-status/coverage fields.
- **Scatterplot card 1 — V05 80m:** X-axis `national_wind_share_pct`; Y-axis `wind80_kmh`.
- **Scatterplot card 2 — V05 180m:** X-axis `national_wind_share_pct`; Y-axis `wind180_kmh`.
- **Axis convention:** aligned with Jana's existing J05 team design; no SQL output or grain change.
- **Series / grouping:** `city`
- **Units:** km/h and national generation share (%).
- **Filters:** Date Range + City only. No Fuel Type filter.
- **Pair eligibility:** Complete nine-fuel national hourly mix plus non-NULL city wind metric at H. The query exposes separate eligibility/counts for 80m and 180m.
- **Coverage / Generation diagnostics:** Show `valid_pair_count_80m`, `valid_pair_count_180m`, `expected_pair_count_per_city`, pair coverage percentages, `fixed_fuel_coverage_status`, `common_interval_boundaries`, `common_interval_boundary_status`, `distinct_interval_segment_sets`, and unexpected-fuel diagnostics. Counts repeated on every city-hour row must be read once per city (for example MAX at city grain), never SUMmed across hours or cities. Common interval boundaries are diagnostic only; differing per-fuel boundaries do not independently reject an otherwise T2-complete hour.
- **Lineage fields:** `wind_weather_id` and `contributing_generation_ids` are retained for central source-to-metric tracing only; hide them from chart axes/series and do not expand the generation ID array into chart rows.
- **Null/missing:** Missing weather or ineligible generation remains visible as a row/status but is excluded from scatter points and valid-pair counts. Zero share or zero wind speed remains a valid value.
- **Interpretation:** Compares local model-forecast wind speed with a single national Wind generation percentage for the same UTC hour. The same national share appears once per city for comparison; it is not a city-specific share and must not be summed across cities.
- **Constraints:** No causal claim. Do not show a correlation coefficient unless there are enough eligible pairs and sufficient variation. No coefficient is produced by the SQL.

## V06 — Solar vs Sunshine

- **Card ID:** V06 (logical; numeric ID pending central creation)
- **Title:** Sunshine Duration vs National Solar Generation Share
- **Visualization:** Scatter plot of eligible pairs; retain a table/detail view for incomplete rows and pair-status/coverage fields.
- **X-axis:** `national_solar_share_pct`
- **Y-axis:** `sunshine_seconds` from H+1
- **Axis convention:** aligned with Jana's existing J05 team design; no SQL output or grain change.
- **Series / grouping:** `city`
- **Units:** seconds and national generation share (%).
- **Filters:** Date Range + City only. No Fuel Type filter.
- **Pair eligibility:** Complete nine-fuel national hourly mix plus non-NULL sunshine at H+1. A sunshine value of zero is eligible.
- **Coverage / Generation diagnostics:** Show `valid_pair_count_per_city`, `expected_pair_count_per_city`, `pair_coverage_pct`, `fixed_fuel_coverage_status`, `common_interval_boundaries`, `common_interval_boundary_status`, `distinct_interval_segment_sets`, and unexpected-fuel diagnostics. Counts repeated on every city-hour row must be read once per city, never SUMmed across hours or cities. Common interval boundaries are diagnostic only; differing per-fuel boundaries do not independently reject an otherwise T2-complete hour.
- **Lineage fields:** `sunshine_weather_id` and `contributing_generation_ids` are retained for central source-to-metric tracing only; hide them from chart axes/series and do not expand the generation ID array into chart rows.
- **Null/missing:** Missing H+1 or NULL sunshine remains unavailable and is excluded from valid-pair count; zero sunshine remains a valid plotted value.
- **Interpretation:** Compares modelled sunshine over `[H,H+1h)` with national Solar share for the same UTC hour. It is an exploratory association, not evidence of causation.
- **Constraints:** Night-time/low-variation periods may produce no meaningful association. No unsupported correlation coefficient or causal claim.

## Dashboard-wide display notes

- Label all time axes and timestamps UTC; reject invalid or non-hour-aligned ranges and ranges longer than 48 hours.
- Physical source relations are referenced as `public.*`; the supplied physical schema reference is static documentation, not an instruction to execute CREATE statements.
- Label Weather as **Open-Meteo model forecasts**, not field observations.
- Show gaps and pair coverage rather than filling missing values.
- Show generation mix completeness and sum warning where available; never normalize percentages in the card. For V05/V06 show an explicit Nonstandard Interval warning when `any_nonstandard_source_interval` is true. It covers source duration differing from 30 minutes OR source start/end not aligned to UTC half-hour boundaries. The flag is diagnostic only and does not exclude otherwise T2-eligible pairs. Show common interval-boundary diagnostics without using them as an independent rejection condition (Jori, 2026-12-02).
- Keep fixed Wind/Solar pair cards independent of the generic Fuel Type filter.
- Actual layout, saved questions, numeric card IDs, parameter wiring, refresh/cache behavior and app-state persistence are central Integration responsibilities.


## T07 Generation diagnostics update (v15; documentation status only)

V05 and V06 additionally expose `unexpected_fuel_codes` alongside `unexpected_fuel_count`, so unmapped/NULL fuel IDs and extra catalog fuel codes can be inspected without changing source rows. `common_interval_boundaries` remains diagnostic only; it is NULL when an expected fuel has no interval signature and otherwise reports whether the clipped interval-segment sets match. These diagnostics do not add a new dashboard card or alter the fixed Wind/Solar analytical outputs.

V05/V06 expose `generation_sum_warning` as a nullable Boolean and `generation_sum_status` driven by the same exact weighted-numerator threshold. Reema v03 REVIEWED V02 (internal SQL revision v04) now uses the same strict pre-division comparison and T2 Section 12 DISTINCT/empty-signature diagnostics. Phase 2 executed V02 and compared shared Generation fields with J04/V05/V06 in the documented synthetic scope. `unexpected_fuel_codes` exposes distinct unexpected catalog codes or defensive `UNKNOWN_FUEL_ID` labels.


## V07 companion coverage mapping (R02)

Use Reema's V07 Coverage output for expected/stored/usable coverage by city and metric; do not rebuild these denominators inside V03/V04.

| V07 metric | D5-T output | Source alignment | Coverage dimensions |
|---|---|---|---|
| `wind_speed_80m` | V03 `wind80_kmh` | H | City + metric |
| `wind_direction_80m` | V03 `direction80_deg` | H | City + metric |
| `wind_speed_180m` | V03 `wind180_kmh` | H | City + metric |
| `wind_direction_180m` | V03 `direction180_deg` | H | City + metric |
| `sunshine_duration_seconds` | V04 `sunshine_seconds` | H+1 for displayed H | City + metric |

Display `expected_count`, `stored_count`, `usable_count`, `missing_count`, `unusable_or_missing_count`, `coverage_pct`, and `coverage_status` from V07. A stored NULL is not usable; a missing row is not stored; numeric zero is usable. V07 Weather coverage has 15 rows (five metrics × three cities) and each metric/city expected count is the requested UTC-hour count.

**Freshness boundary:** V07 is the R02 coverage query and explicitly excludes R03 freshness/outcome indicators. Do not derive `last_successful_observation_utc`, `last_successful_run_utc`, `last_change_utc`, or `outcome` from `last_collected_at` or from V07 counts. Reema's R03 logical freshness mappings remain PENDING approved safe metadata. The `last_collected_at` values returned by V03/V04 are row timestamps only, not proof of latest successful observation.

## Dashboard-wide aggregation and parameter notes

- National Generation Share is a repeated national context value per city; never SUM it across city rows.
- `valid_pair_count_*` and `expected_pair_count_per_city` are window values repeated on every row within a city; aggregate once per city, not by summing the repeated rows.
- A single Metabase Date Range widget cannot be assumed to bind both `start_utc` and `end_utc` scalar SQL variables. Use Jana's existing J05 candidate adapter or an explicitly approved fallback, then verify central parameter binding. The adapter source and live binding are not included in this D5-T package; central verification remains pending.


## Cross-owner and execution status (v15)

The current Reema v03 REVIEWED V02 and Jana J04 sources were included in the shared synthetic PostgreSQL evidence. Phase 1 tested the four Rital final queries; Phase 2 executed V02, V07 Coverage, J04, V05 and V06 and recorded 51 shared comparisons plus 39 additional assertions. See `03_Validation/validation.csv` and the v15 Integration Notes for the 41 retained Phase 1 counterpart comparisons versus 10 all-current comparisons.

The chart axes, City/Date Range specifications, H/H+1 alignment and fixed Wind/Solar semantics remain unchanged. Local SQL validation does not verify actual Metabase card metadata, Date Range/City/Fuel widget binding, rendering, refresh, cache behavior or numeric Card IDs. These remain central Integration work and NOT RUN.


## v15 review note

This revision updates the package revision and cross-owner execution-status wording only. V03–V06 card specifications, axes, series, filters, units, NULL/zero handling and analytical interpretation are unchanged. Local SQL evidence remains synthetic; actual Metabase card creation, numeric Card IDs, Date Range/City binding, rendering, refresh/cache and central acceptance remain Jori's responsibility and NOT RUN/PENDING.
