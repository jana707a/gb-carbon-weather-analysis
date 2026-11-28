# Day 4 Alignment and Validation

- Day 3 reference `741de25f07dcf0c1b393682a6a19eee934b13805`
- Approved I2 commit `d481a105f192e417c5096885f81d5adeadfcbdd6`

The accepted workstreams support the Day 4 implementation within their tested scope. Repository integration, deployment and operational cutover require separate confirmation. Final Day 4 closure and the Day 5 dashboard remain pending.

## T1 analytical rules

- Use exact UTC hour boundaries and half-open intervals `[H, H+1h)`. Use period or valid timestamps for alignment and retain collection timestamps for provenance.
- Require both exact Carbon half-hours. Evaluate Forecast and Actual coverage independently. A missing Actual stays `NULL`. The hourly Actual is `NULL` when value coverage is incomplete.
- Calculate Generation shares by weighting each percentage by the minutes it covers in the hour. Require 60 minutes of continuous, nonoverlapping coverage per fuel for an hourly share. Keep missing or invalid results `NULL`. Preserve source percentages and report their sum and deviation from 100 percentage points.
- Use wind at `H` as the start-of-hour reference and sunshine at `H+1h` for the preceding hour. Keep a valid sunshine zero and distinguish a missing row from a missing value. The historical Weather model identity remains unverified.
- Aggregate the national and city series independently before joining. Keep Generation at national hour/fuel grain and Weather at hour/city grain. A national Carbon result can be repeated as context for each city. Such repeated national values are nonadditive across cities.

## Read-only Alignment reference

[alignment-check.sql](../sql/t2/alignment-check.sql) is the exact patched T2 source. Its SHA-256 is `9E1D2A6B874C35F9F75F3C000974D7D40423E6A2D42CB00AF4391DC8C04F6279`. Historical preparation comments are retained as part of that byte identity. The source opens a repeatable-read, read-only transaction and leaves approval and window settings unset.

For an authorized analysis, use one verified PostgreSQL connection with a read-only role and confirm the database and UTC session time zone. Use an execution copy that sets `app.t2_execution_approved` to `true` and sets `app.t2_window_start` and `app.t2_window_end` to explicit, whole-hour UTC bounds via `SET LOCAL` inside the same transaction, before the alignment queries. Preserve the read-only transaction and final `ROLLBACK`. With approval or window bounds unset, the windowed queries are intentionally inactive. The verified runtime is PostgreSQL 18.7 with the approved project schema. Compatibility with other versions has not been verified.

The separately archived runtime wrapper has SHA-256 `D33C1F2E2BACB9D398F840AB139FD61BBBF56E310BCB92F3AD6130EA8B3B7018`. It adds the three transaction-local settings for the approved historical window. The recorded Native runner input matches that wrapper with the runner's psql verbosity directive prepended. The test wrapper and its fixed window stay in the evidence archive.

The Alignment source is a multi-statement psql analysis reference. Day 5 Metabase queries should derive their analytical logic from T1 and use dashboard parameters for the selected period. The historical test window, session approval controls and transaction wrapper belong to the T2 verification path.

## T2 evidence and provenance

Synthetic Integration passed 16/16 cases. Native PostgreSQL 18.7 passed real-data alignment for both approved samples in `[2026-11-23T16:00Z, 2026-11-23T17:00Z)`. The evidence records 28 diagnostic queries, 32 successful diagnostic records including identity checks, and 8/8 comparison checks per sample. Final Integrity and the later, separate Post-Freeze Audit were accepted. Native success is limited to the dedicated test cluster and the approved samples. Original Docker recovery and data integrity remain blocked or unverified, and Docker Compose remains the project architecture.

Sample A is a historical PostgreSQL export. Generation covers 30 of 60 minutes per fuel, so every hourly fuel share remains `NULL`. Sample B uses historical Generation from the NESO Carbon Intensity API with Carbon and Weather from the stored export. It keeps its two Generation intervals from the same API response. Its 60-minute coverage yields hourly time-weighted fuel percentages that sum to **100.05%** without normalization. Both samples have complete Carbon Forecast coverage and 30-minute Carbon Actual value coverage, so the hourly Actual remains `NULL`. The city-hour output has three distinct keys per sample without fanout.

Attribute Carbon and Generation to the NESO Carbon Intensity API and weather forecasts to Open-Meteo. Retain the distinction between database exports, archived API responses and synthetic fixtures. Follow the provider attribution requirements, including CC BY 4.0 credit and identification of modifications for Open-Meteo data. [NESO API terms](https://github.com/carbon-intensity/terms/) · [Open-Meteo terms](https://open-meteo.com/en/terms)

## J2, I2 and recovery

- A04 completed startup and three automatic cycles. The two measured recurrence intervals were 3600.000943046 and 3600.010328850 seconds. The original automated Overall, Observation Continuity and Scheduler Recurrence classifications remain **BLOCKED** under the internal eligibility rule. The integration closure accepts the observed execution with documented limitations.
- I2 validates an explicit hourly UTC Cutover before database connectivity. It requests rolling Generation windows `[max(H−3h, Cutover), H)` and uses UPSERT to persist valid periods without automatic pre-cutover retrieval. A04 recorded 20 Generation update operations across overlapping windows. The count can include repeat updates to a single row.
- The Open-Meteo request-budget design passed against published limits. The Carbon Intensity budget is conservative under terms that publish no numerical quota. The historical provider-limit assessment stays **PARTIAL**. The A04 budget was reconstructed from approved code and cycle evidence. The separate smoke test captured HTTP results for its own run.
- Historical `default bridge` ID differences remain documented with cause unverified. A04 recorded no bridge delta in its scoped inventory.
- Jana's independent R2 passed on the approved Day 3 version. Its result is scoped to Day 3. Reema's R2 final evidence and disposition remain pending. The accepted outage evidence for Day 3 and the deployment or activation status of Day 4 are tracked separately.

## Integrated connectivity smoke test

D4-FINAL-INTEGRATION-SMOKE-01 verified the approved I2 Collector image on a dedicated internal Compose network. The authenticated TCP probe succeeded before the outage. One Collector attempt with a valid test Cutover exited 1 after a PostgreSQL service name-resolution error inside the connectivity check. The same database container regained authenticated connectivity in 4.547 seconds and later stopped cleanly.

Integration accepted the targeted result with documented limitations. The original automated outcome and strict resource identity gate remain **BLOCKED** because the Engine default bridge ID changed. Its cause remains unverified. The dedicated internal network and volume were preserved, and the other protected resource records matched within the captured inventory scope. This result supports integrated connectivity, outage and authenticated recovery only. Jana's persistence result still applies to Day 3, and Reema's R2 disposition is pending.
