# Day 5 analytics integration v01

This directory is the I04 handoff for I05 on `integration/day5`. Register questions from the ten owner statements under `sql/` using the existing Day 5 Analytics connection. `specs/` contains the dashboard configurations, integration notes and Reema's comment-only Freshness specification. The Freshness file is outside the executable tree.

- Jana v06 owns four V01 queries. Positional parameters are UTC start and exclusive end, plus the fixed as-of cutoff for the forecast cohort.
- Rital v15 Assembly v02 owns V03–V06. The optional City applies only to the city series. V05/V06 retain fixed Wind/Solar and receive no Fuel filter.
- Reema v05 Assembly v01 owns V02 and V07. V02 applies the optional Fuel after completeness and warnings. V07 Coverage applies City and Fuel only to applicable rows and preserves national rows. V07 Freshness requires the approved projection described in [the V07 proposal](V07_SERVING_PROPOSAL.md).

`OWNER_SOURCES.tsv` gives the SHA-256, archive and original member for each byte-preserved file. The team handoff supplies the evidence archives and reconciliation ledger. Some links in the preserved owner notes resolve in those archives. [I04 evidence](I04_VERIFICATION.md) records which checks were performed centrally.

## I05 parameter mapping

Jana's J05 calendar adapter is a candidate for a single Date Range control. Keep its independent UTC hour spine and 1–48 hour validation. Replace only the first parameter CTE, retaining its name for the owner statement's downstream references. Use `bound_params` for Jana, `params_raw` for Rital and `params` for Reema. Keep J02's independently fixed cutoff in its outer parameter CTE. Preserve source lookback and lookahead inside the query.

The generated-calendar Date Range alias and saved widget routing passed pre-live checks in pinned Metabase. The [I05 record](I05_PRELIVE.md) identifies the saved questions, binding adaptations and remaining acceptance work.
