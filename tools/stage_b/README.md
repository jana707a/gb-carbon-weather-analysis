# Independent checks for the 18 saved questions

The helper reads factual rows in the accepted, independently hash-verified
snapshot and recomputes selected metrics without running owner SQL. Compare
the observed Postgres/dashboard results supplied by the future authorized
rehearsal by exact key, units, display precision and NULL/value. Use one
row per stated grain. Preserve all 18 questions, placements, Date/City/Fuel
defaults, and accepted filter-routing evidence.

Use python -B tools/stage_b/check_snapshot.py with the accepted local snapshot
path and the retained PyArrow 22.0.0 environment. It verifies the accepted
manifest and all ten file hashes and row counts before computing. The snapshot
covers 355 factual rows and 14 lookups. It does not contain Carbon forecast
vintages, operation/attempt ledgers, private receipt origins or result payloads
for every installed card. Keep those claims tied to accepted evidence. Do not
impute their runtime state from absent Parquet columns.

| ID | Independent grain, expected result and limitations |
|---|---|
| 40 V01 Carbon | UTC hour; exact two half-hours independently for Forecast and Actual; simple mean in gCO2/kWh. Use snapshot forecast facts and NULL Actuals; compare row populations with an authorized card result. |
| 41 V01 Actual mean | UTC hour and H−2 lookback. Average three consecutive complete Actual hours only; count full hours and preserve NULL mean. Dec 3 observed 0/24 numeric means, with the accepted availability-table presentation. |
| 42 V01 fixed cutoff | Four exact half-hour keys, latest vintage strictly before 11:00 UTC and tie by snapshot ID. J02 E4 retained observed vintages. Snapshot independently establishes current Actual availability, not vintage identity. 0/4 pairs, no accuracy calculation. |
| 43 V01 Carbon and Wind | Calendar UTC hour; join national Wind share to independent hourly Forecast/Actual. No sum or implicit eligibility from missing input. Use functions carbon_hours and generation_hours. |
| 44 V02 mix | Calendar UTC hour × fuel. Clip intervals, require exact nonoverlapping full coverage for each of nine expected fuels, then divide weighted percentage-seconds by 3,600 and apply Fuel filter. Use snapshot and accepted AC08 assigning lineage for the 12.55% example. |
| 45 V03 wind speeds | City × UTC hour × 80m/180m, source H, km/h; six complete labels unfiltered. Keep separate display trace verification and AC05 source-point evidence. |
| 46 V03 wind directions | City × UTC hour × two degrees values. Treat 0° as valid, preserve NULL and do not ordinary-average circular values. Keep status source-presence distinct in full-result verification. |
| 47 V04 sunshine | City × UTC hour, use source H+1 for [H,H+1), seconds. Preserve missing-row/NULL/value distinctions and zero. Refer to AC05 comparison for explicit point checks. |
| 48 V05 wind 80 m | City × national UTC hour, exact H and complete national Wind, require non-NULL Weather 80m. Do not treat city repetitions as independent national samples. |
| 49 V05 wind 180 m | Same key, independent 180m eligibility. |
| 50 V06 sunshine/solar | City × national UTC hour, H+1, complete national Solar and non-NULL seconds, zero eligible. |
| 51 V07 requested coverage | Calendar Date denominator per dataset/city/metric; Carbon half-hours and Weather hours. Requested-window Generation denominator stays not applicable here. Preserve requested coverage separately from operational due and freshness. Verify all retained dataset/city rows. |
| 52 V07 deviations | Count distinct nationally evaluable hours; warn only above one percentage point before rounding. Zero count requires at least one eligible hour. Preserve NULL when unevaluable. |
| 53 V05 wind pair coverage | Per city × height, separate numerator and full requested-hour denominator. Keep zero cities and repeated national hours distinct. |
| 54 V06 sunshine pair coverage | Per city, solar/sunshine numerator and requested-hour denominator. Include zero-run city rows and valid zero sunshine. |
| 55 V07 slot outcomes | Independent operation evidence by UTC slot × dataset. Verify exact mapping, pending, NOT_DUE versus committed success/partial. Use accepted D2 and I03 readbacks; runtime claims require new scoped readback. |
| 56 V07 observation freshness | Per dataset, last successful observed timestamp, separate Carbon Actual observation/exact field change. Match accepted I03, V07 and AC07 database facts. NULL is allowed. Time is independent of Date/City/Fuel. |
| 57 V07 Generation due | Confirm policy/outcome bounds, union distinct due UTC fuel-hours from accepted slots, compare eligible levels and independent numerators. Confirmed zero due is N/A. Unmapped slot is pending. Compare retained readbacks; no invented no-op or partial example. |

Every claim handed off needs the exact manifest and revision, evidence locator,
source/output population and keys, UTC interval, units, eligibility, denominator,
NULL/zero handling, rounding, expected and actual result, independent result,
discrepancy/status and limitation. V07 must keep run finish, observation time and
positive-write run-finish proxy distinct. The original review did not observe
a whole successful no-op or partial dataset outcome. Preserve fixed-cohort
data and prior AC04 PARTIAL. Do not use prepared formulae as newly executed
dashboard evidence.
