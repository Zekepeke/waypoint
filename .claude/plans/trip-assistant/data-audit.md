# Data audit (filled in during Wave 2)

For every Story 8 acceptance question (and a few likely follow-ups): where the answer comes from, whether it's
reachable today, and what the assistant says when it isn't.

| Question | Facts needed | Source (field) | Reachable? | When missing |
|---|---|---|---|---|
| "What's my first stop on day 3 and when?" | day 3 date, first non-meal item, start/end | `days/{date}.activities[0..]` `name`, `startTime`, `endTime` | _tbd_ | "Day 3 has no stops planned" |
| "What's open near ___ on day 2 (at 6pm)?" | anchor coords, nearby places, hours, distance | stored recs `location`, `openingHours`/`openingPeriods`; Geoapify fallback | _tbd_ | "hours aren't listed for …" |
| "What's the weather on day 2?" | daily forecast or historical avg | `days/{date}.weather` (+ live Open-Meteo) | _tbd_ | "no forecast yet (more than 16 days out)" |
| "How far is X from Y?" | coords of both | `activities[].location` | _tbd_ | |
| "Am I over budget?" | budget summary | `generation/latest.budget` | _tbd_ | "no budget set" |
| "What's the address / website of X?" | details | `address`, `website`, `phone` on activity/rec | _tbd_ | "not listed" |
| "Near my hotel …" | hotel | **none** (Story 2) | no (by decision) | "No hotel saved; I can search near day N's stops" |

## New API keys needed?

_tbd at end of Wave 2_ (expected: none).
