# Deploying Waypoint

Production is three pieces:

- **Frontend:** Next.js on Vercel, https://gowaypoint.vercel.app (Vercel project root: `frontend/`).
- **Backend:** FastAPI on Modal, `backend/modal_app.py`, configured by the Modal secret `waypoint-prod`.
- **Auth and data:** Firebase Auth and Cloud Firestore, unchanged.

Do these in order the first time: the backend secret, the backend, then the frontend's settings.

## 1. Backend on Modal

### Prerequisites

```sh
pip install modal      # any Python environment; the CLI is separate from backend/requirements.txt
modal setup            # once per machine: logs this machine in to your Modal workspace
```

### The `waypoint-prod` secret

Every backend setting comes from this one secret: the container has no `.env` file.
Write the values into a file the repo ignores (anything ending in `.env` is ignored), for example `backend/waypoint-prod.env`, then create the secret from it:

```sh
# The service account JSON goes in on one line, in single quotes (taken literally, so the key's \n escapes survive):
printf "FIREBASE_SERVICE_ACCOUNT_JSON='%s'\n" \
  "$(python3 -c 'import json; print(json.dumps(json.load(open("backend/serviceAccountKey.json"))))')" \
  >> backend/waypoint-prod.env

modal secret create waypoint-prod --from-dotenv backend/waypoint-prod.env
# To change a value later, edit the file and recreate the secret, then redeploy:
modal secret create waypoint-prod --from-dotenv backend/waypoint-prod.env --force
```

**Required**

| Key | Value |
|---|---|
| `FIREBASE_SERVICE_ACCOUNT_JSON` | The whole service account JSON (`backend/serviceAccountKey.json`) as one string. |
| `APP_ENV` | `production`. Turns off the development-only settings below even if they are set by mistake. |
| `FRONTEND_ORIGINS` | `https://gowaypoint.vercel.app` (comma-separate more origins; no trailing slash). The only sites the browser may call the API from. |
| `GEOAPIF_API_KEY` | Geoapify. Without it trips can't be generated. Free plan: 3,000 credits a day, about 60-200 per new trip. |
| `GROQ_API_KEY` | The trip assistant, booking import and receipt scanning. Without it they answer 503. |

`FIREBASE_PROJECT_ID` is optional here: it defaults to the `project_id` in the service account JSON.

**Optional** (each feature degrades gracefully without its key; see `.env.example` for what each one does)

- `MAPBOX_API_KEY`: driving routes (falls back to Geoapify). Use the secret `sk.`/server token, not the browser's `pk.` token.
- `TOMTOM_API_KEY`: opening hours for restaurants, cafes, bars and shops.
- `TICKETMASTER_API_KEY`: events near a trip day. Without it the planner shows sample events, labeled "Sample events".
- `GEOAPIFY_DAILY_BUDGET`: Geoapify credits a day before new cities are refused (default 2500 of the free 3,000; see [Before a crowd](#5-before-a-crowd)).
- `MAPILLARY_ACCESS_TOKEN`, `UNSPLASH_ACCESS_KEY`, `PEXELS_API_KEY`: place and trip photos.
- `DUFFEL_API_TOKEN`, `IGNAV_API_KEY`: flights. `ENABLE_BOOKING_API`, `RAPIDAPI_BOOKING_KEY`, `RAPIDAPI_BOOKING_HOST`: hotels.
- `ENABLE_WEATHER`, `ENABLE_WIKIPEDIA_PHOTOS`, `GROQ_MODEL`, `GROQ_FALLBACK_MODEL`, `GROQ_EXTRACT_MODEL`, and the per-user limits (`GENERATIONS_PER_HOUR`, `DAY_REGENERATIONS_PER_MINUTE`, `CHAT_MESSAGES_PER_MINUTE`, ...), which have working defaults.

**Must NOT be set**

| Key | Why |
|---|---|
| `GOOGLE_APPLICATION_CREDENTIALS` | A path to a file that doesn't exist in the container. Use `FIREBASE_SERVICE_ACCOUNT_JSON`. |
| `EVENTS_FIXTURE`, `DEV_WEATHER_OVERRIDES` | Development only (sample events, fake weather). Ignored and logged when `APP_ENV=production`. |
| `FIRESTORE_EMULATOR_HOST`, `FIREBASE_AUTH_EMULATOR_HOST` | Firebase Admin would talk to an emulator instead of the real project. |
| `RECOMMENDER_CONFIG_PATH` | Points the planner at a config file outside the image. |
| `NEXT_PUBLIC_*` | Frontend settings; they belong in Vercel. |
| `FRONTEND_ORIGIN` | Superseded by `FRONTEND_ORIGINS` (it is only read when that one is empty). |

### Run and deploy

Run from the repo root:

```sh
modal serve backend/modal_app.py                             # temporary URL ending in -dev.modal.run, reloads on edits
modal deploy backend/modal_app.py                            # production, scales to zero when idle
WAYPOINT_MIN_CONTAINERS=1 modal deploy backend/modal_app.py  # keep one container warm, e.g. for the presentation
modal deploy backend/modal_app.py                            # afterwards: back to zero (it costs nothing idle)
```

The production URL is printed by `modal deploy` and looks like `https://<workspace>--waypoint-web.modal.run`.
Check it:

```sh
curl https://<workspace>--waypoint-web.modal.run/health
# {"status":"ok","firestore":"ok"}
```

`/health` reads one Firestore document and calls no paid API. `"firestore": "error"` means the service account or project is wrong.

The backend runs as **one container** that serves many requests at once (`max_containers=1`).
Plans finished after their response, the per-user rate limits and some caches live in that process's memory, so do not raise `max_containers` without moving them to a shared store first.
A cold start (the first request after 20 idle minutes, or after a deploy) takes a few seconds; `WAYPOINT_MIN_CONTAINERS=1` avoids it.

Logs: `modal app logs waypoint`, or the Modal dashboard.

## 2. Frontend on Vercel

In the Vercel project's **Settings > Environment Variables**, for Production (and Preview if you use it):

| Key | Value |
|---|---|
| `NEXT_PUBLIC_API_BASE_URL` | The Modal URL from `modal deploy`, no trailing slash. |
| `NEXT_PUBLIC_FIREBASE_*` (6) | The Firebase web app config, as in the repo-root `.env`. |
| `NEXT_PUBLIC_MAPBOX_TOKEN` | The public `pk.` map token. |
| `NEXT_PUBLIC_MAPBOX_STYLE_URL`, `NEXT_PUBLIC_MAPILLARY_TOKEN` | Optional. |

Never set `NEXT_PUBLIC_FIREBASE_AUTH_EMULATOR_HOST` or `NEXT_PUBLIC_FIREBASE_FIRESTORE_EMULATOR_HOST` on Vercel.
`frontend/.env.example` lists all of them.

`NEXT_PUBLIC_*` values are baked into the build, so **redeploy after changing any of them**:
Vercel dashboard > Deployments > the latest production deployment > Redeploy, or from `frontend/`:

```sh
vercel --prod
```

A production build without `NEXT_PUBLIC_API_BASE_URL` logs `Waypoint: NEXT_PUBLIC_API_BASE_URL is not set` in the browser console instead of calling localhost.

## 3. Firebase

Firebase console > Authentication > Settings > **Authorized domains**: add `gowaypoint.vercel.app`.
Google sign-in refuses to open its popup on a domain that isn't listed.

Firestore rules and indexes come from the repo (`firestore.rules`, `firestore.indexes.json`):

```sh
firebase deploy --only firestore:rules,firestore:indexes
```

## 4. Mapbox

Mapbox account > Tokens > the public `pk.` token used for `NEXT_PUBLIC_MAPBOX_TOKEN` > **URL restrictions**: add `https://gowaypoint.vercel.app` (keep `http://localhost:3000` for development).
A token restricted to other URLs shows a blank map in production.

## 5. Before a crowd

A room of people planning at once shares one Geoapify key (3,000 credits a day) and one Groq key.

**Geoapify.**
Every Geoapify answer is counted per UTC day in Firestore (`geoapifyUsage/{YYYY-MM-DD}`).
A new city costs about 60-100 credits; a city planned in the last week costs close to none, because its searches are kept in Firestore (`placeSearches`) and listed in `cachedCities`.
Past `GEOAPIFY_DAILY_BUDGET` (default 2500), planning a city that isn't cached answers "We're at capacity for new cities today. Try one of these: ..." with the cached ones, and autocomplete uses Photon alone.
So plan the cities you expect people to pick the day before (each one once, while signed in), and they stay cheap for a week.
To see the day's count: Firestore console > `geoapifyUsage` > today's document.

Optional: Firestore console > TTL policies > add `expireAt` on the `placeSearches` collection, so searches older than a week are deleted instead of only ignored.

**Per-user limits.** Add these to `backend/waypoint-prod.env`, recreate the secret and redeploy (section 1):

```sh
# Default 30. Fresh and re-planned trips together.
GENERATIONS_PER_HOUR=6
# Default 10. Rebuilding one day (previews and applies together).
DAY_REGENERATIONS_PER_MINUTE=6
# Default 6. Each message is a few Groq calls.
CHAT_MESSAGES_PER_MINUTE=4
# Default 6. Booking import, receipts and files shared in the chat.
CHAT_UPLOADS_PER_MINUTE=3
```

When Groq is rate limited the assistant, booking import and receipt scanning say "Lots of people are planning right now, try again in a minute." after at most one retry.

**The example trip.**
The landing page's "See an example trip" opens `/trip-planning?id=example-trip`: a public, read-only trip owned by the system account, planned by the real engine.
Seed it once (it asks you to type the project id; about 60-100 Geoapify credits, and it caches Chicago):

```sh
cd backend && .venv/bin/python ../scripts/seed_demo_trip.py
```

Re-running it leaves an existing plan alone; `--regenerate` plans it again.
Then open the link while signed out: the plan shows with no edit controls and no assistant.

## Checklist after a deploy

1. `curl <modal-url>/health` returns `"firestore": "ok"`.
2. https://gowaypoint.vercel.app/browse loads trips, and the browser console has no CORS or `NEXT_PUBLIC_API_BASE_URL` errors.
3. Sign up, sign in with Google, create a trip, open it on the map, ask the assistant a question.
4. Signed out, "See an example trip" on the landing page opens the example trip read-only.
