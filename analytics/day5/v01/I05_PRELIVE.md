# I05 saved dashboard before collection

[GB Carbon Weather Day 5](http://127.0.0.1:5305/dashboard/2) uses existing Day 5 Analytics registration 2. Fifteen project questions were saved on this single dashboard. The sample dashboard was outside the change. [The configuration script](configure-metabase.ps1) reproduces the project cards and bindings from preserved owner SQL. It checks existing question ownership and SQL before reuse, and refuses to replace a layout containing unrelated cards.

| Scope | Saved question IDs |
| --- | --- |
| V01 intensity, trailing Actual, fixed-cutoff evaluation, fixed Wind context | 40–43 |
| V02 generation shares | 44 |
| V03 modeled wind and circular direction | 45–46 |
| V04 sunshine at H+1 | 47 |
| V05 eligible Wind pairs by height, pair coverage | 48–49, 53 |
| V06 eligible Solar pairs, pair coverage | 50, 54 |
| V07 requested-window coverage, national warning count | 51–52 |

Date Range maps to all fifteen cards, City only to weather, city pairs and V07 Coverage, and Fuel only to V02 and V07 Coverage. Selection options use the approved domains. For the J02 prospective cohort the saved query intersects the selected window with [2026-12-03 11:00Z, 13:00Z) and fixes its strict cutoff at 11:00Z, after the first three planned dispatches and before the fourth. That decision was made before live collection. It does not establish eligible Actuals or adequate pairs.

## Pre-live readback

- The pinned Metabase Date Range alias returned 24 UTC hours from 00:00 through 23:00. Through the saved dashboard endpoint, V01 returned 24 rows for a single date and zero for an overlong three-date range.
- Saved V02 returned 24 rows with wind selected. Saved V03 returned 24 rows with Edinburgh selected. Saved V07 Coverage returned 26 without optional selectors and eight with London and wind.
- Both saved pair-coverage tables returned three rows unfiltered and one with the tested City selector. Eligible-pair plots suppress incomplete points; the tables preserve cities with no eligible pair.
- Pre-save native checks returned four expected J02 half-hour keys and one V07 national warning summary. Those results establish shape and routing only.

## V07 serving installation and browser readback

The separately approved SQL committed before the armed window, with SHA-256 `0a62e9e411b1883a81237906687199aa3ee0ed8f602cd1227019ad62c2ab0ae9`. As the existing BI login, the targeted check confirmed SELECT without grant option or write rights, the expected view owner, options and eight columns, and continued denial of operational, quarantine and private lineage access. The installed view returned 18 unique slot/dataset keys, six pending Generation mappings and no populated outcomes, run/change timestamps or due bounds.

The existing dashboard now has 18 cards. Run [the configuration script](configure-metabase.ps1) with `-OperationalV07Only` to add the three new cards to an existing I05 dashboard after approved migration. This preserves the fifteen baseline cards and the existing filter definitions.

| Question | ID | Pre-live verification |
| --- | ---: | --- |
| V07 Collection outcomes by slot | 55 | 18 pending rows. Date only; run success and the run-finish change proxy are separate. |
| V07 Current dataset observation freshness | 56 | Three datasets with blank observation times. Current values are independent of filters. |
| V07 Generation operational due coverage | 57 | Nine fuels pending before selector application. Confirmed due keys are deduplicated, and incomplete slot scope is labeled. Date and Fuel only. |

In the browser, the 3 December dashboard rendered with Edinburgh and wind selected. Wind and solar pair coverage showed zero eligible pairs for Edinburgh. V07 showed pending outcomes, blank observations and the selected wind row with zero confirmed slots, six pending slots and no expected value. The existing requested-window coverage question remains separate from the operational question.

Connected live figures, committed refresh and cache behavior, Actual and pair adequacy, contributing-value lineage, and saved-card restart persistence remain open. Confirmed Generation zero due, its N/A display, and later nonempty operational coverage still require actual committed I03 records. The successful no-op versus change distinction also awaits corresponding committed evidence.
