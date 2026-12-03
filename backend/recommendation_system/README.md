# Recommendation system

Turns a trip (stops, dates, preferences) into scored places and a day-by-day plan.
Exposed as `POST /trips/{tripId}/generate` and `GET /trips/{tripId}/recommendations`.

**Stops are always picked, never guessed.** `GET /locations/autocomplete?q=barc` returns verified
areas only (cities, regions, countries, parks; see `search.area_types`), with businesses that share
the name filtered out. The client sends the picked option's `placeId` and `name` as a stop; the
backend loads that exact place's bounds (Geoapify place details) and rejects any place ID that isn't an area.

## Data sources (open data, no Google Maps Platform)

| Source | Used for | Key / limits |
|---|---|---|
| OpenStreetMap via **Geoapify** (`places/geoapify.py`) | autocomplete, stop bounds, category search per bubble, fallback routing | `GEOAPIF_API_KEY`; free 3,000 credits/day |
| **Photon** (`places/photon.py`) | location autocomplete (raced against Geoapify's) | no key; public instance, fair use |
| **Wikipedia** (`places/wikimedia.py`) | landmark search: articles near a point (nearest and most relevant), typed from their short description, with their lead photo | no key; two calls per search |
| **Wikidata** (`places/wikimedia.py`) | fame only: sitelink counts for landmark candidates and for OSM places with a wikidata tag, pooled into shared 50-id batches | no key; a few batch calls per trip |
| **Wikidata + Wikipedia** (`places/details.py`) | after planning, for scheduled and suggested places only: official website, English article and its opening sentences (`about`); places without an article get a paragraph built from their OSM data. | no key; one Wikidata API call per 50 places (article, description) and a websites query per 100 alongside, one extracts call per 20; cached a week |
| **Open-Meteo** (`app/services/weather.py`) | daily and hourly forecasts | no key; free for non-commercial use, 10,000 calls/day |
| **Mapbox Directions** (`places/mapbox.py`) | driving routes, alternatives, avoid-motorways | `MAPBOX_API_KEY`, optional; free 100k requests/month |
| **Mapbox Geocoding** (`places/mapbox_geocoding.py`) | instant location suggestions while typing (~0.2 s; Geoapify's full list follows). Never stored: a picked suggestion is resolved to the same OSM place via Geoapify (`GET /locations/resolve`) | `MAPBOX_API_KEY`; free 100k requests/month |
| OSM `opening_hours` (`places/opening_hours.py`) | opening periods for scheduling | parsed locally |
| **TomTom Search** (`places/tomtom.py`) | opening hours for restaurants, cafes, bars, markets and shops OSM has none for (OSM tags hours for only ~1 in 5 places), filled into those searches before scheduling: the plan avoids their closed hours, cards show them (in OSM's format, credited via `hoursSource: "tomtom"`), and edits check them. One request per search spot, shared by its meal/cafe/bar searches, alongside Geoapify; waits at most 1 s past Geoapify's answer, else OSM hours stand. No hours for sights. | `TOMTOM_API_KEY`, optional; free 2,500 requests/day; ~8-15 per fresh generation; spaced 4/s (its rate limit); `TOMTOM_HOURS_IN_PLANNING=false` turns it off |

**Speed budget: ~5 s per generation.** Every search runs at once; a stop gets at most
`search.max_bubbles_per_stop` bubbles (they grow instead of multiplying) and
`search.max_landmark_searches_per_stop` landmark searches; road trips cap corridor meal circles, route
landmark searches and hotel searches (`road_trip.max_*`); anything not back by `search.deadline_s` is dropped.
Landmark searches that miss the deadline get `search.landmark_grace_s` more, since they find the sights a
trip is built around. A place's area is cut to `search.max_span_km` around its own point (Tokyo Metropolis
otherwise reaches islands 1,000 km south). Measured live (3-day trips, Oct 2026): Barcelona 2.5 s, NYC
2.7–3.2 s, London 3.3–3.8 s, Rome 3.7 s, Tokyo 3.7 s, all 30–42 requests; Dallas → Durango 4.7 s, 120 requests.
Repeat searches are served from a process-wide cache for a day (`places/opendata.py`, `places/cache.py`).
End to end, `POST /generate` also adds weather (one batched Open-Meteo request per kind), place details, photos
for the cards (`places/photos.py`) and direct links for Wikipedia images, side by side. It answers once those
are in or `ENRICH_BUDGET_S` has passed (`api/service.py`); with `?includePlan=true` the answer carries the plan
exactly as `GET /plan` returns it. The rest of the enrichment and the Firestore write carry on after the response,
and every read or edit of the plan waits for them (`wait_for_pending_save`). Opening a trip is one request, `GET /trips/{id}/workspace` (trip, plan and route; the
route is stored with the trip). Measured with `scripts/bench_trip.py` (Oct 15 2026, through the API, warm
process): create + generate 5.0–5.6 s (search 2.8–3.5 s); opening a trip again 0.3–0.9 s; re-planning from a
stored search ~0.6 s. Before these changes the same trips took 15–27 s to generate (the Firestore write alone
5–8 s, and an uncapped details lookup up to 10 s) and opening one took 1–3.6 s over three requests in a row.

**Storage.** A plan's ~1,000 scored places are stored in 8 chunk documents (`trips/{id}/pool/{0..7}`, compressed
JSON, a place in chunk `crc32(id) % 8`), not one document per place: Firestore bills per document, so reading a
plan's places is 8 reads instead of ~1,000 and a generation writes 8 documents instead of ~1,000 (measured on the
emulator, a plan read went from 409 reads and 0.14 s to 12 reads and 0.02 s). Updates to places are
read-modify-writes of their chunks in a transaction. Trips planned before this are read from their per-place
documents until the first full read copies them into the pool; `scripts/drop_legacy_recommendations.py` deletes
the old documents afterwards. A plan read also saves the descriptions and weather it fills in, so it doesn't look
them up again, and a hand edit rewrites only the days whose visits moved.

**Free-tier ceilings.** Geoapify's 3,000 credits/day is the binding one: a city trip costs roughly
60–100 credits (a category search costs 1 credit per 20 results), a long road trip ~200, so about 25–40
fresh generations a day; re-plans from a stored search and cached searches are free. TomTom's 2,500
requests/day allow a few hundred fresh generations (shared with the trip assistant). Open-Meteo's free
plan is non-commercial only, and Photon's public server asks for fair use; a production deployment would
need a paid Geoapify plan, an Open-Meteo API key, and its own Photon instance (or Geoapify autocomplete only).
A generation makes at most `search.max_place_searches` Geoapify category searches: a trip with many stops
searches each more lightly (`stop_bubble_budget`), and a long road trip's meal and lodging searches are thinned
evenly along the route (`within_search_budget`); Wikipedia landmark searches are free and all kept. Geoapify
requests are spaced under the free plan's 5 a second (`places/pacing.py`), so the search deadline grows with how
many there are (`paced_deadline`, up to `search.max_deadline_s`). A service that fails to connect several times in
a row (Geoapify, TomTom) is skipped for 30 s rather than waited on, search after search. Place searches are cached
a week in memory.
Endpoints that spend quota are signed-in only and rate-limited per user (`app/rate_limit.py`,
`PLACES_REQUESTS_PER_MINUTE`, `GENERATIONS_PER_HOUR`). The limiter and the search cache are in memory, per
process: move them to a shared store before running more than one backend instance.

`places/opendata.py` composes them into the `PlacesClient` the pipeline uses. OSM categories and Wikidata
classes map onto Waypoint's place types in `defaults.yaml` (`sources:`). Places with a Wikidata item share
the id `wd_Q…` across sources, so the OSM and Wikipedia sightings of one place merge.

There are no star ratings or review counts in open data. Scoring uses **notability** (how many Wikipedia
language editions cover a place) and **completeness** (hours, website, Wikidata link, photo) instead;
`quality` (ratings) is kept at weight 0 so a ratings source can be switched on in config.

## Pipeline

```
search  ->  scoring  ->  scheduling
(find places)  (0-5 score, top N)  (days, times, meals)
```

`engine.py` runs the three steps; `api/service.py` adds Firestore (reusing a stored search when only dates/pace change).

**Search.** A destination (or a road-trip stopping spot) is covered edge to edge by a hex grid of
fixed-size *bubbles* with no gaps between them. Bigger places get both bigger bubbles and more of them
(`search.bubble_*`: radius grows with the square root of the place's width by default); there is no
cap on how many, and widening the area (`cover_stop(..., buffer_km=...)`) adds more bubbles of the same size.
A destination trip's buffer is the traveler's off-path distance (`preferences.detourKm`, default 0, at most
`off_path.destination.max_km`): how far past the destination's own bounds they'll go for day trips.
Places outside the covered rectangle (the place's own bounds plus any buffer) are dropped, even
when an edge bubble or a landmark search reached them, so a neighboring town never gets planned into the
trip. Each bubble gets one OSM category search for activities and meal spots together (capped at both caps
together; where one kind crowds the other out of a full circle, that kind is asked for again on its own), and landmark
searches make sure headline sights are found even when a bubble's result cap cut them off; they also carry
fame and photos for those sights. Wikipedia's geosearch returns at most 500 articles: sorted by distance
those cover only ~1 km of a dense city, so each landmark search asks twice, by distance (the core around
the point) and by relevance (the best-known articles within 10 km). The first search is at the place's own
point, never the middle of its bounds (that can be out in a harbor), and the rest sit on a 10 km grid.
Streets, neighborhoods, islands and office towers count only when famous (`sources.wikipedia_famous_only`),
and an artwork or chapel right next to a more famous landmark is folded into it ("Includes the Pietà").

**Meals are scored separately** (`meal_scoring` in `defaults.yaml`), so chains don't win: serving the
country's *local cuisine* (`sources.local_cuisines`, e.g. tapas/Spanish/Catalan in Spain, from OSM's
cuisine tag), being famous enough for Wikipedia (Els Quatre Gats, the Big Texan), being well documented
(hours, website, cuisine), and not being a chain (an OSM brand tag, or several same-named places). A
*local pick* is a spot serving the local cuisine or with a Wikipedia article.

**Days.** The bubbles are grouped into exactly one *section* per day, balanced by how much there is to
do: the section with the most to do keeps getting cut into two neighboring halves until there's one
per day, so a rich center becomes several small sections and quiet outskirts one large one. Only places
that could make the trip count toward that (scoring above the trip's (2 × days × pace)th best place), and
bubbles with none of them don't shape the sections at all: they join the nearest one as backup, so an
outskirt full of filler never gets a day while the center still has highlights to see. A bubble
holding more than a day's worth of the trip's highlights is first broken into its individual places, so
an old town and the district next to it can be separate days. Each
section's best place is that day's *pillar*, the main event the day is built around. A day starts with
the pillar and the best places in the bubbles around it (about `schedule.bubbles_per_day_zone`; pace =
activities per day: relaxed 3, moderate 5, packed 7), and the rest of its section is its backup pool,
nearest the pillar first. A top place its section couldn't fit replaces the weakest non-pillar pick of
the nearest day that reaches it, and no day reaches more than one bubble past its section. Every day
runs 07:00–23:00 with breakfast, lunch and dinner planned automatically.

**Road trips** (`search/road_trip.py`, `scheduling/road_trip.py`). The drive is the trip.
- *Route:* the fastest, or with `routeStyle: scenic`, each leg's alternatives and an avoid-highways
  route are sampled for sights and the one with the most to see wins if it's at most
  `scenic_max_extra_time` slower. Scenic only chooses among the roads the router offers: at most
  `scenic_max_probes` landmark searches per leg, shared by its alternatives, none when there is only one, and the
  chosen road then gets the usual route landmark searches.
- *Search:* meal searches in circles covering a continuous band `detourKm` (default and bounds `off_path.road_trip`)
  either side of the road; every `route_query_every_km`, a landmark search (notable places from Wikipedia),
  which is where driving-day stops come from (only notable places reach `min_stop_score`), so roadside
  icons and famous diners get the same top-sight / local-pick credit city places do; and a hotel
  search every `lodging_every_km`. Only the stopping spots the traveler lists between start and end get
  a bubble grid; the start gets one landmark search, the end its landmark and food searches. Road trips
  always include the `roadside` style (landmarks, viewpoints, nature, parks). Places are tagged `route`
  (with their km along the drive), `start`, `end` or `stop:<i>`.
- *Round trips* (`search/round_trip.py`): the way home is a trip of its own. The traveler's places are ordered into the
  shortest loop from the distances between every pair, and the loop is used when its way back bows away from the
  way out (`round_trip.loop_min_separation`). Otherwise (one place, or places along one road) one wide Wikidata
  query (`PlacesClient.search_destinations`, a single SPARQL request, cached a day) finds cities, national parks and
  other places worth a trip of their own (`round_trip.min_notability` Wikipedia editions, `min_population` for towns;
  counties and small sights are dropped) between the turning point and home. The best one off the straight line, not
  much longer than going straight, becomes a stop to route home through. With none, the way home is the same road and
  the places along it are shared out between the way out and the way back (`share_road_between_legs`), so the return
  has stops of its own. The route order is stored with the search so a re-plan keeps it. A city only counts as
  worth a trip if it is big (`large_city_population`) or has something to see: a historic center, a park or
  sight within `sight_near_km`, or fame of its own (`places/destinations.py`).
- *Stored destination list:* the anchors, the cities on the way and the suggested places to add come from a list of
  places worth a trip of their own, worldwide, scanned once rather than searched live (a live query takes 4 to 55 s).
  `python scripts/refresh_destinations.py` runs a few worldwide Wikidata queries on QLever (free, no key) and reads the
  English Wikivoyage guides' lengths (`places/destination_scan.py`), rates every place (`places/destination_rules.py`,
  config `destinations`) and writes `data/destinations.json.gz` and, with `--firestore`, the Firestore documents
  (`datasets/destinations` and its parts). The API reads them at most once a day per process (`DestinationStore`),
  falls back to the file; refresh it every month or two. The rules: cities by size (major: a million people and up,
  globally recognized; medium: 350k; small: 100k); smaller places only when known for tourism (a resort town, a World
  Heritage Site in town, a substantial Wikivoyage guide, a gateway to a national park, World Heritage Site or ski
  area); national parks, World Heritage Sites and famous attractions outside the cities kept. A big city counts its
  metro area as itself (`extent_km`: Los Angeles reaches Long Beach and Pasadena), and what is inside it is part of it
  unless it rates `standalone_score` on its own (Versailles). Each place keeps its tier, a 0-100 score (size, fame,
  Wikivoyage coverage, tourism), its reason in a few words and its extent; suggestions are ranked by the score and
  return it. Where the list has nothing near (out at sea), a round trip comes home by the same route, with different
  stops on the way back, unless `road_trip.round_trip.search_outside_stored_regions: true` turns a live search on.
- *Cities on the way (`search/en_route.py`):* a road trip of at least `en_route.min_route_km` with days to spare
  gets the best cities just off its route (`max_off_route_km`) as stops of their own: worth a trip by the same rules
  as a return anchor, from the same stored list (so only where it covers the trip), `min_gap_from_stops_km` from the
  traveler's places and `min_gap_km` from each other. One per `days_per_city` spare days after `keep_spare_days`,
  at most `max_cities`, and the traveler is told. They are stops the planner added, so they only get days the
  traveler's own stops leave, and at most 2/3 of the main destination's.
- *Days:* driving needs `ceil(drive hours / maxDriveHoursPerDay)` days. Each stopping spot gets a day
  if there's room (most attractive first; one without room is a quick stop on the way, its best place
  visited as you pass). Spare days slow the drive down to `min_drive_hours_per_day`, then go to the
  stopping spots and the destination.
- *Overnights:* each starts at an equal share of the remaining drive, then moves to the best-served town
  (most and best-documented hotels, and restaurants) within `overnight_flex_min` of driving; the day
  reports the town (`overnight`).
- *Driving days:* the road is cut into one window per `stop_every_min[stopFrequency]` minutes of driving
  and each window takes its best place scoring `min_stop_score` or more, so stops are spaced along the
  drive, a city you pass through fills one stop, not the day, and a stretch with nothing good is driven
  straight through. Stops are kept to `max_stop_min` (longer for top sights). Lunch and dinner balance
  quality and timing: each spot is worth its score minus `meal_timing_penalty_per_hour` per hour from
  the middle of the window, and they're visited in road order with the other stops. Day 1 starts with
  something to do in the starting city (the first of its best few that's open); the last day ends with a
  couple of things at the destination.

**Must-visits** (`search/must_visit.py`). Specific places (sights, restaurants, parks; not towns, which are
stops) the traveler wants no matter what, sent as `mustVisit: [{placeId, name}]`.
- *Picking:* `POST /locations/must-visit/search` asks Photon (free, no key; Geoapify geocoding if it's down)
  for places named like the query inside the trip's box, and only offers ones on the trip, with room that
  scales with the trip: a destination's bounds plus a buffer proportional to its size
  (`must_visit.destination_buffer`: 2.5 km for a small town, 12.5 km for Los Angeles), or for a road trip a
  stop or a band around the fastest route proportional to the drive's length (`must_visit.road_trip_off_route`:
  15 km for a 200 km hop, ~55 km for Dallas -> Durango, at most 150 km; never tighter than `detourKm`). A destination's area already includes its off-path distance.
  Matches elsewhere come back in `outside` with the reason. Picks are stored by their OSM id
  (`osm_N42`). `/must-visit/validate` re-checks picks after the stops change from their coordinates alone
  (no lookups). Both endpoints share the per-user place-lookup rate limit.
- *Search:* each is loaded by id (Geoapify place details: 1 credit, cached for a day, run alongside the stops'
  own lookups) and checked the same way before any searching (a 422 naming the place if it's off the trip),
  then added to the pool flagged `mustVisit`, merging with search's own copy when it has one (same Wikidata
  id). The search area itself never grows. A scenic route that would leave one out falls back to the fastest.
  The list is part of the search fingerprint.
- *Plan:* a must-visit is always eligible, whatever its score or style. Destination days pin it to its
  section's day (over the pace if need be, dropping that day's weakest other places when it can't be
  timed); a must-visit restaurant is pinned to one of a day's meals. Road trips make it a forced stop on the
  day that drives past it, see it in the starting city on day 1, or on arrival. Anything still impossible
  (closed the whole time) is reported in `warnings`. `Activity.mustVisit` marks them in the plan.

**Budget** (`budget/`, stories 14 and S3-6). `preferences.budgetUsd` is what each traveler means to spend on getting
there, their share of a room, food and activities. Open data has no prices, so costs are estimates (all numbers in
`defaults.yaml` → `budget:`) until the trip has real fares and hotel prices:
- *Places:* OSM's `fee=no` is free and a `charge` tag ("15 EUR") is used as listed; otherwise a typical price for
  the kind of place: what its Wikipedia description says it is first (`free_kinds`: fountains, arches, squares and
  monuments are free however famous; `paid_kinds`: a "museum" charges), then `type_prices` / `activity_prices`,
  scaled by the country's `price_index`. Famous places (`famous_notability` editions) get an unscaled
  `famous_price` (icons charge icon prices everywhere). Churches are free unless OSM tags a fee. Meals: the meal's typical price (`meal_prices`, by start time) scaled by what the spot is
  (`meal_type_multipliers`), fame and chains. Every `Activity` and `Recommendation` carries `estimatedCostUsd`
  and a `costNote` saying how it was estimated.
- *Getting there:* destination trips fly from `departure` (the trip's departure city, one cached place lookup run
  alongside the search): a round-trip fare from the great-circle distance, or train/bus/car under
  `flight_min_km`; plus `local_transit_per_day`. Road trips pay `fuel_usd_per_km` for the whole drive.
- *Places to stay* (`lodging.py`): a mid-range room's night there (`lodging_per_night_usd` × the price index) over
  the plan's nights, or the trip's picked hotels when they're priced (`realRoomStayUsd`, nights without a price
  still estimated). A hotel's price is for one room, so each traveler pays every room over the travelers
  (`travelers` and `rooms` on the request, from the trip's members and how they share rooms,
  `app/services/rooms.py`). Counted in the total, so fitting sees it (but can't change it).
- *Real fares:* the trip's flight fare (`realFlightCostUsd`) and its side-trip legs' fares
  (`realSideTripFaresUsd`, the estimate's share for legs without one) replace the distance estimates. Fares in another
  currency are converted (`pricing.to_usd`), never taken for dollars.
- *One total everywhere:* `api/service.current_budget(latest, days, live)` prices the stored plan with what the trip
  has picked since it was planned (`LiveCosts`, from `app/services/trip_costs.live_costs`: fares, hotels, travelers,
  rooms), moving the cheapest-plan figure with them. `GET /plan`, plan edits, the trip card's `costUsd` (stored again
  whenever a flight, hotel or the rooms change) and the trip assistant all use it. `app/services/trip_costs.estimate`
  adds it up for the group and each member for the Budget page (`GET /trips/{id}/cost-estimate`, `/budget`).
- *Fitting:* the budget is a limit only: under it the plan is exactly the no-budget plan. Over it, the plan is
  made again with expensive places scoring lower (`fit_strengths`, tiny steps first so the first plan that fits
  is the least changed; tens of ms per pass, no API calls). Must-visits and the trip's headline sights (its best
  activity per day) are never penalized, so a budget a little short never costs the Colosseum. If even the cheapest plan doesn't fit, the regular plan is kept and the
  response says what the cheapest version costs (Design Document: suggest a budget increase or cheaper choices,
  don't cut the trip for the traveler). A budget isn't part of the search fingerprint: changing it only re-plans.
- *Response:* `budget` on the generate and plan responses (`schemas/budget.py`): total, transport, food,
  tickets, transit, per day, status (`within` / `over` / `no_budget`) and a message. `GET /plan` adds the plan up
  again from its visits, so the traveler's own edits show. Trips can't be created with less than
  `min_per_day_usd` a day.

**Changing a trip's preferences** (stories 11, 13, 14). `PUT /trips/{tripId}/preferences` changes a saved trip's
pace, styles, `detourKm`, accommodations or airline (owners and editors; the planner's Regenerate button opens the
creation form in edit mode for it), then the client generates again:
- *Pace* isn't part of the search fingerprint, so a new one only re-plans from the stored pool. Must-visits stay
  even past the new pace's activities a day, with a note in `warnings` for each day that holds more of them.
- *Styles* aren't in the fingerprint either: they only pick the activity searches' place types, which each
  generation stores as `searchedActivityTypes`. When the new styles need no type the pool didn't ask for (narrower
  styles, or back to ones searched before), it re-plans from the pool, whose places that match no chosen style
  just stop being eligible. A style needing a new type searches again.
- *Off-path distance* changes where the search looks, so it searches again. Narrowing it keeps the must-visits
  picked under the wider one: the endpoint stores that range as `preferences.mustVisitDetourKm`, and the search
  checks must-visits against the wider of the two (`search/common.py: must_visit_range_km`) while suggestions follow
  the new distance. Widening past it clears it.

## Layout

| Folder | What's in it |
|---|---|
| `config/` | `defaults.yaml` holds **every tunable** (threshold, weights, paces, styles → place types, OSM/Wikidata type mapping, search sizes, drive limits). `models.py` validates it. |
| `domain/` | Internal dataclasses: `Place`, `Candidate`, `ScoredCandidate`, stops, routes, the search pool. |
| `geo/` | Distances, the bubble grid, polylines (decode / sample / project), clustering. |
| `places/` | `PlacesClient` interface and the open-data implementation: Geoapify (OSM), Wikipedia/Wikidata, Mapbox, TomTom (opening hours), and the OSM opening-hours parser and writer. |
| `search/` | `destination.py` (bubble grid over the city) and `road_trip.py` (a corridor along the whole route + bubbles at stopping spots). |
| `scoring/` | `components.py` (each 0-1 signal), `scorer.py` (combine + status + rank), `reasons.py`, `selection.py` (top N with variety; `limit_categories`: only famous places of worship, about one per 3 days, world-famous ones always). |
| `budget/` | `pricing.py` (each place's cost), `transport.py` (flight or fuel), `lodging.py` (a room's share, real fares and hotel prices), `fit.py` (steering toward cheaper places), `summary.py` (the total against the budget). |
| `scheduling/` | `stay.py` (days at a place), `regions.py` (one section per day, built around its pillar), `road_trip.py` (road-trip day split and driving days), `day_clock.py` (timeline + meals). |
| `schemas/` | API bodies and Firestore shapes (camelCase). |
| `storage/` | `repository.py`: the only code that touches Firestore. |
| `api/` | FastAPI routers (`router.py` for trips, `locations.py` for the picker) and the service. |
| `tests/` | `unit/`, `integration/`, `fakes/` (offline places client, pytest only), `manual/cli.py` (live runs only). |

## Common changes

- **Tune behavior:** edit `config/defaults.yaml` and bump `version`.
- **Add a trip style:** add it under `styles:` in `defaults.yaml`. No code change needed.
- **Plan fewer (or more) of a category:** `scoring.limited_categories` in `defaults.yaml` (Wikipedia editions it needs, one per how many days, and the fame that skips the cap). Places of worship are limited this way.
- **Add a scoring signal:** add a function to `scoring/components.py`, give it a weight in `defaults.yaml`, and include it in `scoring/scorer.py`.

## Running (from `backend/`)

```
pytest recommendation_system                        # never calls real APIs
python -m recommendation_system.tests.manual.cli    # interactive, real APIs (Geoapify, Wikimedia, Mapbox)
python -m recommendation_system.tests.manual.cli --barcelona   # ready-made Barcelona trip, real APIs
python -m recommendation_system.tests.manual.cli --dallas-durango   # ready-made 3-day road trip, real APIs
```
