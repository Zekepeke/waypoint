# Waypoint

CS307 (Purdue) Team 10 project. Waypoint lets a user describe a trip - destinations, length, budget, style - and generates an editable itinerary (destination trip or multi-stop road trip), with support for group collaboration. See `AGENTS.md` and `docs/` for full project detail, architecture, and design decisions.

## Setup

Copy `.env.example` to `.env` at the repo root and fill in the Firebase values before running either side.

### Frontend

```
cd frontend
npm install
npm run dev        # http://localhost:3000
```

### Backend

Each teammate needs their own Firebase service account key:

- Firebase console → Project settings → Service accounts → Generate new private key
- Save it as `backend/serviceAccountKey.json`
- Add `GOOGLE_APPLICATION_CREDENTIALS=backend/serviceAccountKey.json` to your root `.env` (copied from `.env.example`)
- Run `git check-ignore backend/serviceAccountKey.json` to confirm it's ignored

```
cd backend
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
uvicorn app.main:app --reload --port 8000
```

`GET /health` should return `{"status": "ok"}` once it's running.

## AI Usage Logging

Our class requires documenting AI usage: prompts plus a review note showing the output was checked, not just pasted in. Team convention: every AI session ends up recorded in `ai-log/`, whichever tool was used.

- **Claude Code**: automatic, nothing to set up - `.claude/settings.json` hooks every prompt to `scripts/ai_log.py`.
- **Antigravity**: automatic, nothing to set up - `.agents/hooks.json` hooks every prompt to `scripts/ai_log.py`.
- **Any other tool**:
  - If it supports prompt/output hooks, point them at `python3 scripts/ai_log.py hook --tool <name>`.
  - If it can export a chat transcript, import it with `python3 scripts/ai_log.py import <file> --topic <slug> --tool <name>`.
  - Otherwise, log prompts manually as you go: `python3 scripts/ai_log.py prompt "<text>" --tool <name>`.

See `AGENTS.md` for the full convention agents should follow when logging their own sessions.
