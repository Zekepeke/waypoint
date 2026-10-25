# Data audit (Wave 2, 2026-10-23)

Measured on two real trips generated with the planner CLI (real Geoapify/Wikipedia/Mapbox, nothing written to
Firestore): Paris 3 days (museums, food, nightlife) and Denver -> Moab 3-day road trip (nature, food). Files in the
session scratchpad (`audit/paris.json`, `audit/roadtrip.json`); script `coverage.py`.

| Field | Paris itinerary (23 places) | Paris stored places (403) | Road trip itinerary (13) | Road trip stored (839) |
|---|---|---|---|---|
| location | 23 (100%) | 403 (100%) | 13 (100%) | 839 (100%) |
| **opening hours** | **4 (17%)** | **82 (20%)** | **6 (46%)** | **219 (26%)** |
| address | 7 (30%) | 266 (66%) | 8 (62%) | 785 (94%) |
| website | 4 | | 8 | |
| cost estimate | 23 (100%) | | 13 (100%) | |
| summary | 17 | | 5 | |

Weather wasn't in the CLI output (it's filled at generation / on plan read through the API); live Open-Meteo is free.

| Question | Facts needed | Source | Reachable? | When missing |
|---|---|---|---|---|
| "What's my first stop on day 3 and when?" | day 3, first item, times | `days/{date}` (`dayIndex+1` = UI day number) | **yes, 100%** | "Day 3 has nothing planned" |
| "What's open near X on day 2 at 18:00?" | anchor coords, nearby places, hours, distance | stored places + haversine | places + distance yes; **hours only ~20-26%** | "hours aren't listed" for the rest |
| Weather on day N | forecast / historical avg | `Day.weather` + Open-Meteo | yes (free) | ">16 days out: monthly average" |
| How far is X from Y | coords | activity locations | yes (straight-line) | |
| Budget / costs | budget summary | `generation/latest.budget` | yes (estimates) | "no budget set" |
| Address / website / phone of X | details | activity / stored place | partial (30-94%) | "not listed" |
| "Near my hotel" | hotel | none (Story 2) | no (by decision) | "No hotel saved; I can search near day N's stops" |

## Resolution (2026-10-23): TomTom added

Ryan added `TOMTOM_API_KEY`. Verified live: `nearbySearch` + `categorySet=7315,9376,9379,7332,7373` +
`openingHours=nextSevenDays` returns hours for 36/40 places in one request (`nearbySearch` without a categorySet,
and `poiSearch` for museums, return none: TomTom has no hours for sights). Hours come as dated ranges for the next
7 days -> read as a typical week (`context/tomtom.week_periods`).

Places known to be open (uncapped), near where the traveler is at that time, OSM only -> OSM + TomTom:

| Trip | Day/time | OSM | + TomTom |
|---|---|---|---|
| Paris | d1 12:30 / 19:00 | 13 / 33 | 40 / 56 |
| Paris | d2 12:30 / 19:00 | 29 / **0** | 64 / **27** |
| Paris | d3 12:30 / 19:00 | 21 / 42 | 53 / 73 |
| Road trip | d1 12:30 (Eagle, CO) / 19:00 | **0** / 5 | **18** / 31 |
| Road trip | d2 12:30 (Colorado Natl Monument) / 19:00 | 0 / 15 | 0 / 35 (nothing nearby: in the park) |
| Road trip | d3 12:30 / 19:00 (Moab) | 17 / 14 | 44 / 38 |

Cost: 1 TomTom request per nearby question that involves hours (cached 24 h per spot+radius+categories), capped
at TOMTOM_REQUESTS_PER_DAY=2000 per process (free plan 2,500/day). No Geoapify fallback search: the trip's own
scored places already cover the plan's area, and live Geoapify would spend the shared quota for the same OSM data.

## New API keys needed? (original checkpoint text)

**Checkpoint hit: opening hours.** Story 8's headline criterion ("lists real nearby places that are open then,
with each place's distance and hours") is weak on OSM alone: ~4 in 5 places have no hours. Paused for Ryan's
decision. Options researched:

- **TomTom Search API (recommended)**: freemium 2,500 non-tile requests/day, no credit card; POI search and
  details can return opening hours for the next 7 days (`openingHours=nextSevenDays`). Use only on demand
  (nearby questions, place details lacking hours), cached 24 h, ≤2 calls per question. Key: `TOMTOM_API_KEY`.
- HERE Places: Limited plan gone for new users (Mar 2025); Base plan needs a payment method (~30K tx/month free).
- Foursquare Places: hours are a Pro/Premium field; few free calls, then ~$15 per 1,000.
- Mapbox Search Box: POI hours metadata only for selected customers (sales).
- Google Places: best coverage, but against the project's no-Google-Maps-Platform decision.
- No key: show only places with listed hours for "what's open" questions and say how many more have unlisted
  hours. Meets the criterion literally, with thin results.
