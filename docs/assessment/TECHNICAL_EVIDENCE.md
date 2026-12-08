# Technical evidence and limitations

The source reference is [day5-v01 at the verified commit](https://github.com/jana707a/gb-carbon-weather-analysis/tree/f7636d2d47900ca2a60b263dce003a604dea8d72). The release readback verified 139 paths, 138 payload hashes and the exact tree. Use the final academic handoff for detailed assessor evidence and the retained original artifacts.

| Area | Verified result | Scope |
|---|---|---|
| Central I03 | Six slots, 29 charged attempts reconciled, 106 Carbon, 90 Generation and 159 Weather facts. Five complete Generation hours. | Historical central run. National hours are reused across cities and are not independent city observations. |
| Lineage and validation | Displayed national Wind 12.55% traced to 11.80% and 13.30% and their assigning fields and receipts. B-R2 exercised managed Pandera rejection and committed quarantine. | Representative actual trace. The malformed payload was an isolated synthetic fixture with zero provider calls. |
| Stage D | One fallback slot, four logical requests and four attempts. 96 Carbon and 144 Weather eligible records. Independent comparison of 18 saved questions, 151 populated field origins and 8,328 cells. | Generation NOT_DUE. Six zero-row branches remained visible. No exact-final-release fresh Generation witness. |
| Native dashboard | Three figures plus Date Range and City interaction demonstrated. Fuel routing evidence retained separately. | AC04 PARTIAL with F01. Select both UTC bounds using the calendar and verify the displayed bounds. |
| X13 | Four adjacent Weather credit cards, exact saved destinations and transformation disclosure. Clean seeded setup and persisted readback preserved the 18 analytical questions and three filters. | Dashboard and reproducibility SCOPED PASS. Final report and relevant export adoption pending. The first clean verifier receipt remains FAILED and the later persisted receipt PASS. Both retained shutdown records show the services stopped and protected resources equal. |
| Forecast and real anomalies | Original O09 UNMET at 0/4. Separate C2 retrospective four-pair result, MAE 16.75 and signed bias +16.75 gCO₂/kWh. | Published Actual is a provider estimate. C2 supports a descriptive comparison. Weather Case C remains assessor-dependent. |
| Storage and performance | [J-R7 measurements](../../docs/jr7/README.md) and the later same-input comparison support the measured engineering trade-offs. The retained Parquet set has ten files and 369 rows. | Small warmed comparison with different persistence contracts. Report copy or partition inspection can use the verified assessor handoff. |

## Selected dashboard evidence

- [National Carbon on 8 December](figures/01-stage-d-carbon-date-range.png) demonstrates a populated date-specific national forecast. The absent Actual series remains visible as an availability limit. National data from the [NESO Carbon Intensity API](https://carbonintensity.org.uk/) under [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/). Project UTC selection and aggregation applied.
- [Edinburgh Wind and Sunshine on 8 December](figures/02-stage-d-edinburgh-weather.png) demonstrates native City filtering, two wind heights and a single sunshine series. The date filter and units are visible. Weather data by [Open-Meteo](https://open-meteo.com/) under [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/). Project UTC alignment, selection and aggregation applied.
- [Adjacent attribution in paired and coverage sections](figures/03-x13-adjacent-credits.png) demonstrates the layout and visible labels in the later setup. Empty paired cards reflect the displayed window. Weather data by [Open-Meteo](https://open-meteo.com/) under [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/). Project UTC alignment, selection, aggregation and pairing applied. See the [X13 erratum](X13_SOURCES_ERRATUM.md).

## Assessment boundaries

The repository supplies a reproducible source revision, diagrams and technical evidence for the report and code appendix. Final writing, the assessed presentation and live demonstration, and member confirmation obligations are separate. Technical closure does not establish a full Excellent outcome. Exact Parquet data, the optional operator handoff and private evidence can be made available to the instructor under the owner’s sharing scope.
