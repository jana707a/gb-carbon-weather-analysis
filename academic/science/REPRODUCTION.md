# Reproduction instructions and evidence limits

These instructions document the previously accepted offline analysis. The Phase 2 preparation did not execute these scripts.

## O08 Stored

Use the authorised typed Parquet snapshot at the handoff relative path `operator-kit/day5-snapshot-v01`, the verified frozen source tree, and separate fresh output paths. The code checks the named snapshot and logical digests and uses the frozen storage reader only. The archived environment was CPython 3.12.16 on macOS 26.3 arm64, PyArrow 22.0.0 with Zstandard and an existing rsvg-convert 2.61.3 for PNG renderings. Different renderer/font versions can change PNG bytes. Use a verified package for the chosen platform and approved local environment. The original macOS wheel hash is `bea79263d55c24a32b0d79c00a1c58bb2ee5f0757ed95656b01c0fb310c5af3d`. The frozen storage lock describes a different OS build scope and remains unchanged.

Run from the extracted supplement root in a future authorised replay, with named paths replaced by verified local inputs and fresh output directories.

```text
python -B C_Verification/O08_Stored/analysis/analyze.py SNAPSHOT FROZEN_SOURCE NEW_TABLES
python -B C_Verification/O08_Stored/analysis/crosscheck.py SNAPSHOT NEW_TABLES NEW_CROSSCHECK_JSON
python -B C_Verification/O08_Stored/analysis/figures.py NEW_TABLES NEW_FIGURES
```

The original suite emitted national_hourly, city_hourly, generation_hour_fuel, metric_coverage, input_inventory, input_field_profile, pair_candidates, eligible_pairs, pair_coverage, city_pair_rollup and adjacent_changes CSVs. It also emitted analysis_run.json, independent crosscheck JSON and two SVG/PNG figure pairs for paired weather/carbon and hourly coverage. Environment and timing fields vary. Compare the stable outputs to the accepted verification summaries when those reference bytes are supplied.

O08 Stored uses stored provider vintages across the typed snapshot and aligned pairing. It does not recover the original historical J02 candidate history. Stored fact-table Forecast values are not used as C2 score inputs.

## O08 Actual Overlay, O09 and scoped C2

Use the exact authorised `DATA_V59_Final_Scientific_Closure_Codex_INPUTS_v01.zip`. The original launcher expects SHA-256 `bc697ecaf8267212049bb8dcb96e1e5e6be90301ff02514cd278013a078e71ff`; the archive is not included here. It carries the source input index, technical release, typed snapshot, original V59 Stored tables and historical generation, C2, I03 and R3 material. Use CPython 3.12 (original 3.12.16) and PyArrow 22.0.0 with Zstandard for snapshot reading. The core runner mixes standard-library arithmetic and read-only Parquet access. Use normal assertions rather than optimization when checking input pins.

```text
python -B C_Verification/O08_Overlay/analysis/prepare.py AUTHORIZED_V59_INPUT_ZIP NEW_PREPARED
python -B C_Verification/O08_Overlay/analysis/run.py NEW_PREPARED NEW_OUTPUT
python -B C_Verification/O08_Overlay/analysis/verify_bundle.py AUTHORIZED_ORIGINAL_V59_REVIEW_ZIP
```

The original optional evidence assembly accepts `assemble_evidence.py PREPARED REVIEW_DIRECTORY`, with reproduced data in REVIEW_DIRECTORY. `crosswalk.py PREPARED REVIEW_DIRECTORY` also requires the scoped original Markdown reviews and historic course/project records described in the V59 launcher guide. Use fresh output locations and keep protected inputs controlled. `verify_bundle.py` is the original V59 bundle verifier and expects that original package; use this supplement’s SHA256SUMS.txt to verify this delivery ZIP.

Expected runner outputs include these 21 CSVs and three JSON checks.

| Output family | Expected names |
| --- | --- |
| Actual overlay | o08_city_hourly.csv, o08_coverage.csv, o08_eligible_pairs.csv, o08_generation_fuel_hours.csv, o08_national_hourly.csv, o08_pair_candidates.csv, o08_transitions.csv |
| C2 | c2_selected_half_hours.csv, c2_excluded_boundary.csv |
| I03 | i03_attempts_reconciled.csv, i03_executed_weather_provenance.csv, i03_outcomes.csv, i03_request_counts.csv, i03_rolling_windows.csv, i03_slots.csv, i03_sql_reference_check.csv |
| R3 | r3_a_daily_coverage.csv, r3_a_hour_grid.csv, r3_a_interval_grid.csv, r3_b_fuel_comparison.csv, r3_c_spatial_provenance.csv |
| Verification JSON | 01_actual_overlay_check.json, 02_r3_checks.json, 03_i03_checks.json |
| Optional review assembly | Input_and_Evidence_Index.csv, selected evidence projections and Decision_and_Rubric_Crosswalk.csv |

The original O09 result used four pre-specified half-hour validity keys and found original Actual missing for all four. It remains **0/4 and unmet**, with no original MAE or bias. Scoped retrospective C2 pairs earlier strict pre-cutoff J02 forecasts with later NESO metered-generation estimates at the same four keys. It has **4/4** eligible pairs and descriptive MAE and signed Forecast-minus-Actual bias of **16.75** and **+16.75 gCO₂/kWh**, respectively. These are recorded results from the accepted evidence, not a new replay. The full 576 historical candidates, independent E3 export and fully attributable original candidate metadata are unavailable. The later series and typed fact table cannot reconstruct them. The focused overlay and later C2 do not support generalized forecast accuracy.

