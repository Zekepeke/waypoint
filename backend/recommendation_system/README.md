# Recommendation system

Turns a trip (stops, dates, preferences) into scored places and a day-by-day plan.
Exposed as `POST /trips/{tripId}/generate` and `GET /trips/{tripId}/recommendations`.

**Stops are always picked, never guessed.** `GET /locations/autocomplete?q=barc` returns verified
areas only (cities, regions, countries, parks; see `search.area_types`), with businesses that share
the name filtered out. The client sends the picked option's `placeId` and `name` as a stop; the
backend loads that exact place's bounds from Google and rejects any place ID that isn't an area.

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
Places outside the covered rectangle (the place's own bounds plus any buffer) are dropped, even
when an edge bubble or a text search reached them, so a neighboring town never gets planned into the
trip. Each bubble gets one Nearby Search for activities and one for meal spots, and a couple of text searches ("top tourist attractions in …")
make sure headline sights are found even if they fall between bubbles. Two more ("best local food in …",
"traditional restaurants in …") find the food the place is known for; their results are *local picks*.

**Meals are scored separately** (`meal_scoring` in `defaults.yaml`), so famous tourist chains don't win on
review count alone: rating (stretched over the 3.8–5 band), the area's *local cuisine* (the cuisine types
most local picks share, e.g. `spanish_restaurant` in Barcelona), being a local pick, popularity, and not
being a chain with several branches in the pool.

**Days.** The bubbles are grouped into exactly one *section* per day, balanced by how much there is to
do: the section with the most to do keeps getting cut into two neighboring halves until there's one
per day, so a rich center becomes several small sections and quiet outskirts one large one. A bubble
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
  `scenic_max_extra_time` slower.
- *Search:* circles along the whole route, spaced so together they cover a continuous band
  `detourKm` (default `road_trip.detour_km`) either side of the road, each with an activity and a meal
  search; every `route_query_every_km`, a "famous roadside attractions" and a "best local restaurants"
  text search, so roadside icons get the same top-sight / local-pick credit city places do; and a hotel
  search every `lodging_every_km`. Only the stopping spots the traveler lists between start and end get
  a bubble grid; the start gets one landmark search, the end its landmark and food searches. Road trips
  always include the `roadside` style (landmarks, viewpoints, nature, parks). Places are tagged `route`
  (with their km along the drive), `start`, `end` or `stop:<i>`.
- *Days:* driving needs `ceil(drive hours / maxDriveHoursPerDay)` days. Each stopping spot gets a day
  if there's room (most attractive first; one without room is a quick stop on the way, its best place
  visited as you pass). Spare days slow the drive down to `min_drive_hours_per_day`, then go to the
  stopping spots and the destination.
- *Overnights:* each starts at an equal share of the remaining drive, then moves to the best-served town
  (most and best-reviewed hotels and restaurants) within `overnight_flex_min` of driving; the day
  reports the town (`overnight`).
- *Driving days:* the road is cut into one window per `stop_every_min[stopFrequency]` minutes of driving
  and each window takes its best place scoring `min_stop_score` or more, so stops are spaced along the
  drive, a city you pass through fills one stop, not the day, and a stretch with nothing good is driven
  straight through. Stops are kept to `max_stop_min` (longer for top sights). Lunch and dinner balance
  quality and timing: each spot is worth its score minus `meal_timing_penalty_per_hour` per hour from
  the middle of the window, and they're visited in road order with the other stops. Day 1 starts with
  something to do in the starting city (the first of its best few that's open); the last day ends with a
  couple of things at the destination.

## Layout

| Folder | What's in it |
|---|---|
| `config/` | `defaults.yaml` holds **every tunable** (threshold, weights, paces, styles → Google types, search sizes, drive limits). `models.py` validates it. |
| `domain/` | Internal dataclasses: `Place`, `Candidate`, `ScoredCandidate`, stops, routes, the search pool. |
| `geo/` | Distances, the bubble grid, polylines (decode / sample / project), clustering. |
| `places/` | `PlacesClient` interface and the Google Places/Routes implementation. |
| `search/` | `destination.py` (bubble grid over the city) and `road_trip.py` (a corridor along the whole route + bubbles at stopping spots). |
| `scoring/` | `components.py` (each 0-1 signal), `scorer.py` (combine + status + rank), `reasons.py`, `selection.py` (top N with variety). |
| `scheduling/` | `stay.py` (days at a place), `regions.py` (one section per day, built around its pillar), `road_trip.py` (road-trip day split and driving days), `day_clock.py` (timeline + meals). |
| `schemas/` | API bodies and Firestore shapes (camelCase). |
| `storage/` | `repository.py`: the only code that touches Firestore. |
| `api/` | FastAPI routers (`router.py` for trips, `locations.py` for the picker) and the service. |
| `tests/` | `unit/`, `integration/`, `fakes/` (offline Places client, pytest only), `manual/cli.py` (live runs only). |

## Common changes

- **Tune behavior:** edit `config/defaults.yaml` and bump `version`.
- **Add a trip style:** add it under `styles:` in `defaults.yaml`. No code change needed.
- **Add a scoring signal:** add a function to `scoring/components.py`, give it a weight in `defaults.yaml`, and include it in `scoring/scorer.py`.

## Running (from `backend/`)

```
pytest recommendation_system                        # never calls real APIs
python -m recommendation_system.tests.manual.cli    # interactive, real Google APIs
python -m recommendation_system.tests.manual.cli --barcelona   # ready-made Barcelona trip, real APIs
python -m recommendation_system.tests.manual.cli --dallas-durango   # ready-made 3-day road trip, real APIs
```
