# Source mechanics and attribution

Facts below use the retained official-provider references and the reviewed
release implementation. Reconfirm applicable hosted terms for any future
separately authorized live session. The checked run is the December 3
historical I03 scope of 29 charged attempts, not a provider usage-counter audit.

| Source | Access and timing | Transformations, terms and limits |
|---|---|---|
| NESO national Carbon | HTTPS GET /intensity/{from}/fw48h, no API key in the reviewed implementation. The UTC validity key is half-hour start/end. Retrieval time is when the collector observed the response; it is not a model issue time. Actual is a provider-published estimate and may be NULL or later revised. The project polls by approved slot; no publication cadence or SLA was established for this route. | Half-hour alignment, controlled range selection, validation, versioned snapshots and hourly complete-window aggregation. Credit National Energy System Operator's Carbon Intensity API and mark transformations. The currently free service protects itself with an unpublished numerical quota in the retained terms. [Official contract](https://carbon-intensity.github.io/api-definitions/) · [Terms](https://github.com/carbon-intensity/terms/) |
| NESO national Generation | HTTPS GET /generation/{from}/{to}, no key in the reviewed path. The project requests eligible closed UTC intervals; the API classifies the national Generation route as beta. A requested closed interval does not guarantee covered source rows. Separate NESO portal CSV cadence/licence cannot be transferred to this route. | Exact bounded selection and normalized fuel names, overlap-weighted hourly shares gated by nine fuels, and deviation flags. National values repeated across cities are nonadditive. Same source credit and terms as Carbon. |
| Open-Meteo | HTTPS GET /v1/forecast, one city, 48 hours and five variables per request in the reviewed path. UTC valid time, retrieval time and model issuance are different. The application records retrieval and valid hours; the historical automatic model selection does not establish a specific model version or issue timestamp. Provider model runs and grid-point selection are independent of hourly project polling. | Records requested coordinates and returned grid separately for new managed receipts. Wind aligns at H in km/h or degrees. Sunshine duration at H+1 maps to [H,H+1) in seconds. City joins, coverage, pairing and aggregation are project transformations. Retained educational free-tier limits were under 600/min, 5,000/hour and 10,000/day, with a 300,000/month plan entry; limits apply per IP and application. Provider-accounted weights and actual shared usage were not measured. [Forecast API](https://open-meteo.com/en/docs) · [Hosted terms](https://open-meteo.com/en/terms) · [Pricing](https://open-meteo.com/en/pricing) · [Data licence and credits](https://open-meteo.com/en/licence) |

**Weather credit for figures and slides:** Weather forecast data by
[Open-Meteo](https://open-meteo.com/) ([CC BY 4.0](https://open-meteo.com/en/licence)).
Project UTC alignment, selection, aggregation and pairing applied as applicable.
Place the credit with each relevant visual or clearly grouped section. Keep
links active in rendered outputs where supported, and retain the underlying
source notices listed by the provider.

**Electricity credit:** National data from the [NESO Carbon Intensity API](https://carbonintensity.org.uk/)
under [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/).
Project UTC selection, weighting or aggregation applied as applicable.

The dashboard generator appends linked Weather credit to the nine affected
saved-question descriptions. This does not add a question, parameter or placement.
Rehearsal must verify the credit is visible and clickable at the intended point of
use. If descriptions only render in Info or links are plain text, preserve this
as a rendering limit and seek separate approval for the smallest supported
adjacent dashboard annotation. Include the figure-adjacent credits regardless.

Data licence, hosted service limits and backend software licences are separate.
Open-Meteo's published server source licensing does not license NESO's hosted
backend. NESO backend licensing was not established. Docker Engine and Docker
Desktop also have separate licence and distribution boundaries. See the
[reproduction pins and host prerequisites](REPRODUCTION.md).
