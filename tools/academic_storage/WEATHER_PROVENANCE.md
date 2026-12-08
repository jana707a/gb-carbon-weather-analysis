# R3-E01 Weather spatial provenance diagnosis

The project recorded different coordinate meanings in the same historical location fields.
The returned Open-Meteo grid centre is expected provider behavior. The defect is the
project's inability to recover a consistent meaning from the historical location key alone.

| City | Exploratory request (latitude, longitude) | Returned grid | Stored seed | Request to grid |
|---|---|---|---|---:|
| London | 51.5074, −0.1278 | 51.51147, −0.13078308 | 51.51147, −0.13078 | 497.43 m |
| Manchester | 53.4808, −2.2426 | 53.478767, −2.2280273 | 53.48080, −2.24260 | 990.46 m |
| Edinburgh | 55.9533, −3.1883 | 55.959354, −3.1747131 | 55.95330, −3.18830 | 1,080.98 m |

The retained [pinned exploratory probe](https://github.com/jana707a/gb-carbon-weather-analysis/blob/72d68b38237aae7bbfc6e7cb294547d6483a5727/verify_apis.py)
supplied the request coordinates. The recovered original responses supplied returned grid
coordinates. The accepted evidence pack's `quality/Weather_Coordinates_Analysis.csv` and
`quality/Data_Quality_and_Provenance_Report.md` preserve the results and original evidence
locators. They use the haversine formula with a 6,371 km spherical radius. The London seed is
about 0.21 m from the returned centre. Manchester and Edinburgh seeds match their exploratory
requests instead. A historical row joined through `location_id` alone cannot consistently
identify the intended request point or the grid centre. This matters when repeating source
requests or describing the modelled spatial footprint. No effect on forecast values was measured.

Modern ingestion records the requested coordinate pair and returned grid separately
in the Weather site-provenance builder in `ingest_data.py`. M006 checks
site identity and persists `site_provenance` with receipt evidence, acquisition metadata and
dataset lineage. A join on the public location field remains insufficient to reconstruct the
grid. The export preserves that public field as a location identifier and links to the accepted
protected evidence. It neither copies private receipt payloads nor backfills old grid or run
identities.

The two other real cases remain the historical Generation coverage gap (27/108 half-hours
stored, 81 missing, 0/54 complete hours) and the eight-of-nine fuel discrepancy between stored
values and a later archived response for the same interval. The second cause remains unknown.
AC11's malformed fixture belongs to automated schema enforcement and quarantine evidence.

Independent team review remains outstanding. Rital can reproduce the coordinate comparison
against the retained originals, and Jana or Reema can independently review source attribution,
limits and the corresponding report text. Record their actual decisions and responses when made.
