# Wave 2 — Trip data layer + data audit (commit 2)

Goal: one call turns a trip's stored data into compact, correct facts the tools and prompt can use — without
touching `recommendation_system/` code. Ends with the audit checkpoint.

## Files (`trip_assistant/context/`)

| Path | Contents |
|---|---|
| `snapshot.py` | `TripSnapshot` (trip, days, latest, stops, budget, plan_version, is_fallback_plan, has_plan); `async load_trip_snapshot(db, trip_id) -> TripSnapshot`; lazy `async recommendations(snapshot)` cached by `(trip_id, generatedAt)` |
| `views.py` | compact view models: `DayView(day, date, weekday, kind, stop, overnight, items, weather)`, `ItemView(place_id, name, category, start, end, is_meal, travel_min, must_visit)`, `PlaceView(...)`; `day_view(snapshot, day_number)`; `overview(snapshot)` |
| `hours.py` | `periods_for(opening_hours, opening_periods)`; `is_open_at(periods, day_date, start_hhmm, end_hhmm) -> bool | None` (None = unknown); `describe_hours(osm) -> str` |
| `nearby.py` | `async places_near(snapshot, center, *, radius_km, categories, at, open_only, limit, places_client=None) -> NearbyResult` — stored recs first (haversine), one capped Geoapify fallback |
| `anchors.py` | resolve an anchor: itinerary place_id → coords; day number → that day's stop centre / first activity; never a hotel |
| ~~`timezone.py`~~ | dropped: plan times are local; "now" is the browser's clientNow |
| `tomtom.py` | `TomTomHours.nearby(center, radius_km, categories)` (added after the audit checkpoint) |
| `weather.py` | `weather_for_day(snapshot, n, service, today)` |

## Rules

- Day numbers are 1-based: Day N = `sorted(days, key=date)[N-1]` (`day_index` is 0-based).
- Call `service.wait_for_pending_save(trip_id)` before reading days (generate answers before Firestore is written).
- `plan_version = sha1(trip.updated_at, latest.generatedAt, days JSON)[:12]` — plan edits don't bump timestamps.
- Opening-hours check must handle spans past midnight (Fri 18:00–02:00 covers Sat 01:00): reuse
  `recommendation_system/domain/place.py` `Place.is_open_for` logic, weekday via `scheduling/timing.sunday_weekday`.
- `None` hours = unknown → never reported as open or closed, and kept out of `open_only=True` results unless
  the caller asks to include unknowns.
- Fallback plan: stop location == (39.8283, -98.5795) or warnings mention the fallback → `is_fallback_plan`.

## Tests (`tests/test_context.py`, `tests/test_hours.py`, `tests/test_nearby.py`)

Fixture trips built from in-memory `Day`/`Recommendation` objects (no Firestore): a 3-day city trip with a museum
closed Mondays, a late-night bar spanning midnight, a place with unknown hours, a meal placeholder with no
place_id, and a road trip with a transit day.

## Audit checkpoint

Fill [data-audit.md](data-audit.md). If any Story 8 question needs data we can't get free → **stop and bring Ryan
a key plan** before Wave 3.
