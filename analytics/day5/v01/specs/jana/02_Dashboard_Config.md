# GB Carbon Intensity, Generation and Weather

D5-J J05 v05 · Configuration specification · Metabase authoring and runtime checks pending with Jori. Use a pinned Metabase OSS version, set the report timezone to UTC and confirm actual rendering. The section names below are dashboard labels. Contract names such as `carbon_hour` describe query-local interfaces. Field and presentation mappings use the actual Rital v13 and Reema v03 REVIEWED files. Phase 2 verified local V02 and V07 Coverage SQL, Fuel/dimension invariance and shared Generation parity. Actual Metabase and operational Freshness remain NOT RUN.

## Layout and cards

V01–V07 are specification IDs. Jori records actual Metabase IDs for each saved question and card during Integration.

| Section / placement | Chart, axes and field mapping | Coverage and interpretation |
|---|---|---|
| **V01 · GB carbon intensity** · Full-width top row | Line, X `hour_utc`, Y gCO2/kWh. Series `forecast_gco2_kwh` as **Latest stored Forecast** (dashed where supported) and `actual_gco2_kwh` as **Currently stored NESO Actual estimate**. Use the same Y scale. | Describes national valid time. Straight segments between contiguous points, explicit gaps and no interpolation across nulls. Keep valid zeros. Show expected/stored slots, usable slots by metric and their percentages. Sum counts before dividing when summarizing a window. Display approved Carbon observation/change freshness via V07. |
| **V01 · Trailing 3-hour Carbon Actual** · Secondary line below V01 | X `hour_utc`, Y `actual_moving_average_3h` in gCO2/kWh, with `hourly_actual` as optional context. | Show `complete_hours_in_window` of three. First visible hour can use two preceding hours. Suppress the mean where any hour is incomplete. Shares the Carbon Actual freshness context. |
| **V01 · Fixed-cutoff forecast evaluation** · Table below V01 | Expected interval `period_start`/`period_end`, `evaluation_cutoff`, `selected_forecast_value`, `actual_value_currently_stored`, `absolute_error_gco2_kwh`, `analytical_status`. Summary table or number readback: `expected_distinct_key_count`, `matched_pair_count`, `pair_coverage_pct`, `display_mae_gco2_kwh`, `interpretation_status`. Use `display_mae_gco2_kwh` for display and retain `mae_gco2_kwh` in the authorized analytical readback. Each cohort summary is read once. | Snapshot collection time is a lead-time proxy. Current Actual is read with the selected snapshot in one statement. Display errors for eligible pairs and explain sample/coverage limits. Zero eligible pairs gives N/A. A single pair displays Insufficient Sample / No Reliable Conclusion and leaves display MAE blank. Multiple pairs are descriptive with n and coverage. A14 is synthetic evidence. Display a comparator only with an approved predeclared baseline and its paired count. |
| **V01 · Carbon and national wind share** · Optional aligned line panels below V01 | X `hour_utc`. Use separate aligned intensity (gCO2/kWh) and wind share (%) plots. One context uses `paired_actual_gco2_kwh` and wind `share_pct` for `actual_pair_eligible`; the other explicitly uses `paired_latest_forecast_gco2_kwh` and `share_pct` for `forecast_pair_eligible`. Apply plot masks in the final projection while retaining every expected hour and the window counts. | One national hour per row, fixed wind. Show expected hours, respective pair counts, coverage and status. Preserve mix sum warnings, separate source freshness and the fixed-Wind and national interval diagnostics below. It is a review flag. Use `actual_pair_interpretation` and `forecast_pair_interpretation` independently of coverage. One shared hour, even at 100%, is Insufficient Sample / No Reliable Conclusion. No overlap gives No Data. Partial overlap gives Insufficient Coverage with the eligible points available descriptively. No coefficient or causal inference. |
| **V02 · National electricity generation shares** · Full-width second row | Unstacked multiline, X `hour_utc`, Y `share_pct` in %, series `fuel_code`. Supporting tables keep the national and per-fuel diagnostics at distinct grains (see mapping). | Time-weighted source shares, including valid zero. Display gaps for incomplete mixes and preserve sum deviation >1 percentage point as a warning. No share normalization or addition across hours. Apply Fuel Type after complete mix and warning calculation. Show Generation freshness only when approved V07-B metadata becomes available. |
| **V03 · Modeled wind at 80 m and 180 m** · Left in weather row | Line, X `hour_utc`, Y `wind80_kmh` and `wind180_kmh` in km/h. Use city small multiples or clearly named city/height series. Direction table has `hour_utc`, `city`, `direction80_deg`, `direction180_deg` in degrees. | Wind reads the model grid at valid hour H. Direction is circular, with 0° and 360° representing north. Preserve zero and gaps by field. Show expected/stored/usable counts per city and metric and weather observation freshness. |
| **V04 · Modeled sunshine duration** · Right in weather row | Line, X `hour_utc`, Y `sunshine_seconds` in seconds per hour, series `city`. | Use sunshine from H+1 for [H,H+1), preserving the H+1 record at the upper display boundary. Distinguish missing source row, missing value and valid zero. Show expected/stored/usable counts and weather freshness. Retain the accepted historical model-identity limitation. |
| **V05 · National wind share and modeled city wind** · Left in comparison row | Two scatterplots, X `national_wind_share_pct` (%), Y `wind80_kmh` or `wind180_kmh` (km/h), city as series/color and `hour_utc` in readback. | Plot complete pairs only, retain incomplete city-hours in a status table, and report expected/eligible counts and coverage per city and height. National share is repeated context per city, nonadditive across cities. Keep genuine zero. Show both source freshness indicators and keep interpretation descriptive. |
| **V06 · National solar share and modeled city sunshine** · Right in comparison row | Scatter, X `national_solar_share_pct` (%), Y `sunshine_seconds` (s), city as series/color and `hour_utc` in readback. | Use the same H+1 rule as V04, preserving zero. Report expected/eligible pairs and coverage per city, including empty series, with both source freshness indicators. Keep national share nonadditive across cities and interpretation descriptive. |
| **V07 · Coverage, freshness and data quality** · Full-width bottom row | Number cards for `coverage_pct` (%) by selected dataset/metric plus a status table. Columns include dataset and valid-time grain, applicable city/fuel, `expected_count`, `stored_count`, `usable_count`, `missing_count`, `unusable_or_missing_count`, `outcome`, approved aggregate warnings/reject counts and the UTC freshness fields below. | Differentiate missing (expected−stored), stored unusable (stored−usable) and total usable gap (expected−usable). Use N/A for expected zero. Show No Data for an empty applicable period and Unavailable where an approved safe source is missing. Keep Carbon and Generation outcomes independent even though they share a provider. NOT_DUE does not advance Generation success/freshness. |

## Output mapping and quality companions

| Scope | Actual projected fields and presentation |
|---|---|
| V01 J01/J02/J03 | Use the exact Jana field names above. J01 trace uses `forecast_usable_intensity_ids` or `actual_usable_intensity_ids`; inspect the two IDs together for a plotted hour. J02 uses a predeclared cutoff and current stored Actual; its timestamp is collection time, not issue time. J03 window cardinality is three complete hours. |
| V01 J04 fixed Wind quality | Table with `hour_utc`, `covered_minutes` (union min), `summed_interval_minutes` (raw clipped min), `complete_hour` (fixed fuel), `has_gap`, `has_overlap`, `has_nonstandard_source_duration` (original duration only) and `has_nonstandard_source_interval` (duration or original UTC endpoint alignment). Missing intervals report zero duration and a gap. `source_available` and `missing_expected_fuel_reference_codes` distinguish absent lookup coverage from facts. |
| V01 J04 national quality | Table with `fuel_set_complete`, `expected_fuel_count`, `complete_fuel_count`, `unexpected_fuel_count`/`unexpected_fuel_codes`, `sum_pct`, `sum_warning`, `any_nonstandard_source_interval`, `fuels_with_no_intervals`, `distinct_interval_segment_sets`, `common_interval_segments`, `common_interval_boundary_status`. The last three diagnose clipped segment sets independently of eligibility. `common_interval_segments` is NULL for missing sets, otherwise indicates equality even for incomplete coverage. National nonstandard considers nine expected fuels before selecting Wind. Read `expected_hours`, pair counts and percentages once per window. |
| V02 Reema v03 REVIEWED · fuel/hour | `hour_utc,fuel_code`; `share_pct` as original weighted percent; `covered_minutes` is clipped union, `summed_interval_minutes` is raw clipped duration. Include `complete_hour`, `has_gap`, `has_overlap`, `coverage_starts_at_hour`, `coverage_ends_at_hour`, `interval_count`, `null_percentage_count`, and `nonstandard_interval_flag` (per fuel). Missing or ineligible shares stay NULL. |
| V02 Reema v03 REVIEWED · national hour | `fuel_set_complete`, `sum_pct`, `sum_warning`, `generation_sum_status`, `any_nonstandard_source_interval`, `common_interval_boundaries_match` (nullable), `common_interval_boundary_status`, `distinct_interval_sets`, `expected_fuel_count`, `referenced_fuel_count`, `complete_fuel_count`, `unexpected_fuel_count`/`unexpected_fuel_codes`, `matching_source_count`. One warning/diagnostic row per national hour, independent of Fuel and City. Keep extra/missing reference status and structural diagnostics separate from displayed share. |
| V03 Rital v13 | `hour_utc,city` at H; `wind80_kmh`, `wind180_kmh`, `direction80_deg`, `direction180_deg`. Wind table readback `wind_row_status`, `wind80_status`, `wind180_status`, `direction80_status`, `direction180_status`. A stored zero is valid. Source identity fields `wind_valid_at_utc` and `wind_weather_id` for authorized diagnostics. |
| V04 Rital v13 | `hour_utc,city` at H; `sunshine_for_hour_utc` is the H+1 target boundary, `sunshine_valid_at_utc` is the matched H+1 instant. Distinguish by `sunshine_status` and `sunshine_value_status`. `sunshine_weather_id` is for trace only. |
| V05 Rital v13 | `hour_utc,city`; `pair_eligible_80m`, `pair_eligible_180m`, `pair_status_80m`, `pair_status_180m`, `valid_pair_count_80m`, `valid_pair_count_180m`, `expected_pair_count_per_city`, `pair_coverage_80m_pct`, `pair_coverage_180m_pct`. `national_wind_share_pct` remains available without local weather for status/coverage. Hide incomplete points while preserving the city-hour count base. |
| V06 Rital v13 | `hour_utc,city`; `pair_eligible`, `pair_status`, `valid_pair_count_per_city`, `expected_pair_count_per_city`, `pair_coverage_pct`. `national_solar_share_pct` remains available without H+1 weather for status/coverage; valid zero in either series remains eligible. |
| V05/V06 national vs fixed diagnostic | `generation_sum_pct`, `generation_sum_status`, nullable Boolean `generation_sum_warning`, `any_nonstandard_source_interval`, `common_interval_boundaries`, `common_interval_boundary_status`, `distinct_interval_segment_sets`, fuel completeness/counts and extra count/codes map to equivalent J04 national meanings. `fixed_fuel_coverage_status` and `fixed_fuel_interval_count` relate only to their own fuel. Keep national values once per hour and counts once per city, without SUM of repeats. Retain `contributing_generation_ids` and matching weather ID for restricted lineages without row expansion. |
| V07-A Reema v03 REVIEWED coverage | **Coverage by Dataset and Metric** table, optional named single-number coverage card scoped to one measure. No axes for table; columns `dataset,metric,time_grain,city,fuel_code,coverage_basis,expected_count,stored_count,usable_count,missing_count,unusable_or_missing_count,coverage_pct,coverage_status,mapping_status`. Derive stored unusable S−U only when counts are mapped. Carbon/Weather counts are `REQUESTED_WINDOW_ONLY`, with separate metric dimensions. Generation `DUE_PENDING` / `PENDING_MAPPING` keeps counts and ratio NULL. The mapped E is retained when Carbon/Weather reference mapping is unavailable; S/U and derived values stay NULL. |
| V07-B Reema freshness, pending | **Data Freshness and Collection Outcome** table, no axes, dataset and approved reporting scope only. `last_successful_observation_utc`, `last_successful_run_utc`, `last_change_utc`, `outcome` are proposed aliases. The owner freshness file is comments only. Do not present row `last_collected_at`, valid time or run time as last successful observation. Keep independent Carbon/Generation outcomes; NOT_DUE does not advance success. |
| V07-C national deviation · SQL derivation verified locally, dashboard pending | **National Generation Deviation Hours** number with an hour-level table for qualified warnings. Count distinct hours with complete mix and V02 `sum_warning=true`, independent of Fuel and City. Use 0 only when eligible hours exist and none warn; otherwise No Data for an evaluated period without eligible hours, or Pending when schema mapping is unconfirmed. The rounded display sum is not a warning input. |

**Coverage rules.** At every mapped metric grain, require `0 ≤ U ≤ S ≤ E`. Report missing E−S, stored unusable S−U, unusable or missing E−U, coverage 100×U/E. N/A only for confirmed E=0, No Data for known expected keys with no facts, zero coverage for a mapped positive denominator without usable values, Pending/Unavailable for unresolved mappings. Do not combine incompatible units or count physical rows across repeated metrics. V07's Carbon counts measure exact requested half-hour keys with non-NULL values. J01/J04 independently gate plotted complete hours and can reject an hour with an extra intersecting interval even if both expected keys exist. Operational due coverage/freshness require approved dataset metadata, separate from the requested valid-time grid.

**Attribution and interpretation.** Credits: NESO Carbon Intensity API (GB intensity and generation) and Open-Meteo (modeled forecasts). Wind is at H; the selected model's sunshine preceding-hour semantics and actual provenance still require central confirmation. Historical model identity stays unverified. No arithmetic averaging of wind directions, telemetry claims, causal claims or coefficients without adequate paired real samples and variation. Nulls show as gaps without interpolation; retain valid zeros and companion status. Cite the transformations in live outputs. [Open-Meteo forecast variables](https://open-meteo.com/en/docs) · [DWD preceding-hour sunshine documentation](https://open-meteo.com/en/docs/dwd-api)

## Filter routing

| Control | Affected sections and semantics |
|---|---|
| **Date Range** | All applicable time outputs V01–V07. Bind inclusive `start_utc` and exclusive `end_utc`, finite whole-hour UTC instants, 1–48 hours. V01 evaluation uses these as cohort bounds; cutoff stays fixed and must be at or before cohort start. A rolling Actual calculation needs H−2h through H before display filtering. Last V04/V06 visible H uses a source row up to and including `end_utc`. V07-A uses requested valid time; V07-B scope is separately approved. Operational due coverage remains pending. |
| **City** | V03–V06 and the city-grain portions of V07. Approved single-select names London, Manchester, Edinburgh. Missing selection exposes all approved cities from the expected grid. Weather joins keep source/location in scope. V01, V02 and national V07 counts are unaffected. |
| **Fuel Type** | V02 and fuel-grain portions of V07, after independent mix eligibility and sum/coverage calculation. Approved single-select codes biomass, coal, imports, gas, nuclear, other, hydro, solar, wind. Missing selection exposes all expected fuel display rows, with eligibility evaluated before filtering. V01 and fixed wind/solar V05/V06 are unaffected. |

## Parameter binding in the pinned Metabase version

| Owner/card | Logical bounds and actual placeholders | Other inputs |
|---|---|---|
| Jana V01 J01–J04 | `$1` start, `$2` exclusive end | J02 `$3` fixed cutoff only |
| Rital V03–V06 | `{{start_utc}}`, `{{end_utc}}` cast to timestamptz in `params_raw` | `{{city}}` optional Basic Text, single select; `ec.city` for V03/V04, `city` for V05/V06 |
| Reema V02 v03 REVIEWED | `{{start_utc}}`, `{{end_utc}}` | `{{fuel_type}}` on final `fuel_code` only; national quality/warning source remains unsubscribed to Fuel |
| Reema V07-A v03 REVIEWED | `{{start_utc}}`, `{{end_utc}}` | Optional `{{city}}` and `{{fuel_type}}` with NULL-dimension rows retained |
| Reema V07-B/C | B has no executable query. C derives from full-mix unfiltered V02 | Date scopes as approved, no assumed mapping for B |

Only approved single-select options are offered. Reject invalid choices explicitly in the central UI/parameter layer and distinguish them from a valid requested period with no facts. Phase 1 local City exercises used equivalent prepared parameters. The V02 predicate is expected to return no rows for an unknown fuel; V07 retains NULL-dimension rows so the unrelated metrics remain visible. Phase 2 prepared SQL confirmed both behaviors. The observed V07 counts were 26 unfiltered, 16 with London, 18 with Wind, 8 with both, and 2 national Carbon rows when both selections were invalid. Actual Fuel/City widget acceptance remains central; fixed-fuel queries have no generic Fuel bind.

The four submitted PostgreSQL statements bind `$1/$2` to typed `start_utc`/`end_utc`; J02 binds fixed `evaluation_cutoff` as `$3`. J04 PostgreSQL binding was tested in Phase 1 (v03). J01–J03 retain their v02 evidence. Phase 2 executed the binding-only adaptations to Reema's V02 and V07 Coverage. Expected and observed outputs and the binding diff are in Phase2. Metabase native variables use `{{name}}` and require the adaptation below. A Field Filter contributes a predicate tied to physical field metadata. A Basic Date variable supplies a single date. [Field filters](https://www.metabase.com/docs/latest/questions/native-editor/field-filters) · [Dashboard filters](https://www.metabase.com/docs/latest/dashboards/filters) · [Basic SQL parameters](https://www.metabase.com/docs/latest/questions/native-editor/basic-sql-parameters)

### Single Date Range control — PENDING CENTRAL VERIFICATION

The official CTE mapping example uses an aliased column inherited from the mapped physical field. It does not establish support for mapping that metadata to a `generate_series` output. For V01, `carbon_intensity.period_start` is a candidate metadata field only if confirmed visible in the central schema and present in the native question. Verify that Table and field alias `calendar.hour_utc` binds the generated spine in the pinned version. For V02–V07, confirm a compatible existing timestamp field from each question where applicable. This design creates no physical calendar relation. Accept the candidate only if the emitted predicate targets the calendar alias, selection is required, and a calendar-date range yields contiguous complete UTC dates within the approved horizon. Verify operator inclusivity, midnight, daylight saving dates and an empty-fact day. If a version omits the predicate when the control is absent, the configured full-year calendar selection is rejected by this guard.

Copy this block over the leading `bound_params AS (...),` in a native question, keeping the leading `WITH`, the following `params` guard and all analytical CTEs. The calendar bounds below are illustrative configuration; Jori chooses and records the finite UTC date horizon for deployment. They are independent from stored rows. For J02 add a reviewed fixed `timestamptz` value aliased `evaluation_cutoff` to the `bound_params` SELECT. Use the same strategy on other cards' own first parameter layer without editing their analytical semantics.

<!-- metabase-calendar-snippet -->
```sql
calendar_config AS (
    SELECT TIMESTAMPTZ '2026-01-01T00:00:00Z' AS supported_start,
           TIMESTAMPTZ '2027-01-01T00:00:00Z' AS supported_end
),
calendar_hours AS (
    SELECT h.hour_utc
    FROM calendar_config c
    CROSS JOIN LATERAL generate_series(
        c.supported_start - INTERVAL '1 hour', c.supported_end, INTERVAL '1 hour'
    ) AS h(hour_utc)
),
selected_calendar AS (
    SELECT min(calendar.hour_utc) AS first_hour,
           max(calendar.hour_utc) AS last_hour,
           count(*) AS selected_hours
    FROM calendar_hours AS calendar
    WHERE {{date_range}}
),
bound_params AS (
    SELECT s.first_hour AS start_utc, s.last_hour + INTERVAL '1 hour' AS end_utc
    FROM selected_calendar s
    CROSS JOIN calendar_config c
    WHERE s.first_hour >= c.supported_start
      AND s.last_hour < c.supported_end
      AND s.selected_hours BETWEEN 1 AND 48
      AND s.selected_hours = 1 + extract(epoch FROM (s.last_hour - s.first_hour)) / 3600
),
```

For a contiguous whole-hour predicate, any selected range crossing the supported horizon includes a guard hour, so it is rejected before a clipped inner subset could qualify. Fully outside selections are empty or hit only a guard. Historical v02 validation substituted explicit predicates into the unchanged block and checked SQL bounds only. UTC day intent, field metadata, native templating and the actual widget remain central checks (F01).

### Scalar fallback — approval required for dashboard use

Replace the same CTE with two required Basic Date variables linked to Single Date widgets, one inclusive and one exclusive. Keep the existing hour, order and 48-hour checks. This supplies UTC midnight independently of the database session zone.

```sql
bound_params AS (
    SELECT CAST(CAST({{start_date_utc}} AS date) AS timestamp) AT TIME ZONE 'UTC' AS start_utc,
           CAST(CAST({{end_date_utc}} AS date) AS timestamp) AT TIME ZONE 'UTC' AS end_utc
),
```

If hour-level UI is approved, use two Basic Text variables bound by Metabase and validate ISO 8601 UTC hour strings before conversion. The PostgreSQL 18 shape below rejects an invalid text value before the cast and requires explicit Z offsets. Keep the subsequent typed `params` checks. For J02 add `evaluation_cutoff` to the `bound_params` SELECT as above.

```sql
raw_bounds AS (
    SELECT CAST({{start_utc_text}} AS text) AS start_text,
           CAST({{end_utc_text}} AS text) AS end_text
),
bound_params AS (
    SELECT CASE WHEN start_text ~ '^[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:00(:00)?Z$'
                  AND pg_input_is_valid(start_text, 'timestamp with time zone')
                THEN start_text::timestamptz END AS start_utc,
           CASE WHEN end_text ~ '^[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:00(:00)?Z$'
                  AND pg_input_is_valid(end_text, 'timestamp with time zone')
                THEN end_text::timestamptz END AS end_utc
    FROM raw_bounds
),
```

Confirm the pinned PostgreSQL/Metabase support and safe value binding centrally, with no SQL concatenation. The final dashboard retains its three approved logical controls. A scalar UI showing separate start/end widgets requires Jori's explicit layout decision. Valid empty facts retain their spine and show gaps. Missing, overlong or invalid bounds show a range instruction. Keep H−2h input for J03 and H+1 up to the exclusive display end for V04/V06. For City/Fuel use approved dropdowns and a Basic Text value against the right projected alias, e.g. `[[AND eligible.city = {{city}}]]` in an existing WHERE clause, or a verified Field Filter at the same stage. No City links to national cards and no Fuel Type links to fixed-fuel pairs.

### Fixed cutoff for the accuracy cohort

Before inspecting errors, Jori selects and records an explicit UTC cutoff using a documented cohort design and a qualifying real collection window. Use the planned decision/collection boundary, validate its relation to eligible target intervals, and record why that boundary is relevant. Freeze the cutoff, cohort selection rule and evaluation run identity in the saved question and every readback. The same cutoff is used across the chart's evaluation keys. Exclude snapshots collected at or after it. Do not reselect the cutoff based on observed results. When data is scarce, show pair/sample and coverage status. Current stored Actual may have arrived later. Cohort validity and forecast accuracy using real data need central evidence.
