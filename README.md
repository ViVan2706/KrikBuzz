# Krikbuzz Live

A mobile-first, real-time AI cricket match centre where fans follow a live match together with sub-second WebSocket updates, make over-by-over predictions on a live leaderboard, chat with AI abuse moderation, ask grounded AI questions via text or voice, receive wicket push notifications, and read cached scorecards offline as an installable PWA.

---

## Features

- **Live Match Lobby & Always-Live Demo (`demo`)**: Streams the 2023 ICC Cricket World Cup Final (India vs Australia) ball-by-ball every ~3 seconds via an external feed simulator (with built-in weighted fallback simulator and admin override controls).
- **Sticky Live Scoreboard & Deterministic Engine**: Runs, wickets, legal-ball overs (`0.1`–`50.0`), CRR/RRR, target, batting/bowling pair, recent-over ball strip, full batting/bowling/extras scorecards, and live vs offline connection indicator.
- **Sub-Second WebSockets + Lossless Replay**: `/ws?matchId=demo&since=<seq>` replays missed deliveries from PostgreSQL in exact `seq` order before streaming live Redis Pub/Sub events across multiple FastAPI instances (`api-1`, `api-2`), with slow-client eviction and client-side contiguity backfill.
- **Over Predictions & Live Leaderboard**: Fans predict runs per over (`0-5`, `6-10`, `11+`) before the over starts; predictions auto-lock on the first ball of the over, enforce one entry per fan per over, and auto-score (`+10` exact, `+3` adjacent) once the over completes.
- **Moderated Fan Chat**: Real-time match chat over WebSockets with a Redis sliding-window rate limit (**5 messages / 10 seconds**) and AI moderation blocking abusive content with `HTTP 422`.
- **Grounded "Ask the Match" (Text + Voice)**: Conversational Q&A powered by Groq over SQL-computed match facts (never inventing stats and explicitly refusing unanswerable questions), plus Web Speech API voice input.
- **Innings-End AI Summary & Wicket Push Alerts**: Automatic 3-highlight innings summary on innings completion and Web Push (`VAPID`) browser notifications when a wicket falls.
- **Offline PWA Support**: Web App Manifest + Service Worker shell cache + `localStorage` match/ball snapshot so disconnected fans can read the last score and catch up automatically on reconnect.
- **Dual Auth & RBAC**: Email/password (Argon2id + rotated `HttpOnly` refresh cookies with family reuse detection) + Google OIDC (PKCE + `state`/`nonce` + JWKS verification) with server-enforced `fan` and `admin` roles.

For deep architectural details and scaling analysis, see [`ARCHITECTURE.md`](ARCHITECTURE.md).

---

## Tech Stack

- **Frontend (`frontend/`)**: Next.js 15 (App Router, TypeScript), Tailwind CSS, Radix UI, Service Worker (`public/sw.js`), Web Push API, Web Speech API
- **Backend (`backend/`)**: Python 3.11, FastAPI, native `asyncio` WebSockets, SQLAlchemy 2.0 (`asyncpg`), Alembic, Argon2id, PyJWT, `pywebpush`
- **Databases & Messaging**: PostgreSQL 16, Redis 7, Nginx reverse proxy (Docker Compose)
- **AI Provider**: Groq Chat Completions API (with deterministic SQL fallbacks when no API key is set)

---

## Project Structure

```text
KrikBuzz/
├── backend/
│   ├── alembic/                 # PostgreSQL schema migrations
│   ├── app/
│   │   ├── api/routes/          # auth, matches, admin, push, health, ws
│   │   ├── core/                # config, database, redis, security, middleware
│   │   ├── models/              # SQLAlchemy ORM tables (12 tables)
│   │   ├── schemas/             # Pydantic request/response contracts
│   │   └── services/            # scorecard, predictions, groq_ai, ws_hub, feed_sync, simulator, push, seed
│   ├── scripts/ws_load_test.py  # 50-client concurrent WS latency & replay check
│   ├── tests/                   # 24 pytest unit/contract/WS/PubSub tests
│   └── Dockerfile
├── frontend/
│   ├── public/                  # manifest.webmanifest, sw.js, icon.svg
│   └── src/
│       ├── app/                 # Match lobby, match centre (/matches/[id]), Google OAuth callback
│       ├── components/          # MatchCentre, ScorecardPanel, PredictionsAndLeaderboard, FanChatPanel, AskMatchPanel, AdminControlsBar, AuthDialog
│       └── lib/                 # api.ts, ws.ts, scorecard-client.ts, auth-context.tsx, push.ts, offline-store.ts
├── nginx/nginx.conf             # Load balancer for api-1 & api-2
├── docker-compose.yml           # Local Postgres + Redis + 2 FastAPI instances + Nginx
├── render.yaml                  # Render Blueprint deployment
├── ARCHITECTURE.md
└── README.md
```

---

## Run Locally (Step by Step)

### Prerequisites
- **Docker Desktop** (for PostgreSQL 16, Redis 7, 2 FastAPI instances, and Nginx)
- **Node.js 20+** and **npm** (for the Next.js frontend)
- *(Optional, for running backend tests outside Docker)* **Python 3.11+**

### 1. Configure environment variables
Copy `.env.example` to `.env` in the repository root:

```powershell
Copy-Item .env.example .env
```

Edit `.env` and set at least:
- `JWT_SECRET_KEY`: any random string of **32+ characters**
- Optional integrations (work without them using deterministic fallbacks, or set keys to enable live AI / OAuth / Push):
  - `GROQ_API_KEY` (and `GROQ_MODEL`, `GROQ_MODERATION_MODEL`, `GROQ_BALL_COMMENTARY_MODE=all|key_events|off`)
  - `GOOGLE_CLIENT_ID`, `GOOGLE_CLIENT_SECRET`, `GOOGLE_REDIRECT_URI=http://localhost:3000/auth/google/callback`
  - `VAPID_PUBLIC_KEY`, `VAPID_PRIVATE_KEY`, `VAPID_SUBJECT`

### 2. Start Backend, PostgreSQL, Redis & Nginx
Make sure Docker Desktop is running, then start the backend cluster from the repo root:

```powershell
docker compose up -d --build
```

`api-1` automatically runs `alembic upgrade head`, seeds the demo match (`slug="demo"`) and demo users, and starts alongside `api-2` behind Nginx on **`http://localhost:8000`**.

Verify the API is up:
```powershell
curl http://localhost:8000/api/health
# {"status":"ok"}
```

### 3. Start the Frontend (Next.js)
In a new terminal:

```powershell
cd frontend
npm install
npm run dev
```

Open **`http://localhost:3000`** in your browser.
*(For production PWA/Service Worker testing locally, run `npm run build` followed by `npm run start` instead of `npm run dev`.)*

### 4. Demo Accounts (Seeded in Development)
- **Fan account**: `fan@krikbuzz.dev` / `Fan@KrikBuzz2026!`
- **Admin account** *(unlocks Simulate Controls bar)*: `admin@krikbuzz.dev` / `Admin@KrikBuzz2026!`

*(You can also sign up as any new fan directly in the UI or via `POST /api/auth/signup`.)*

---

## API & WebSocket Contract

| Method & Path | Auth | Description |
| --- | --- | --- |
| `GET /api/health` | Public | Health check → `{"status": "ok"}` |
| `POST /api/auth/signup` | Public | `{email, password, name}` → `{"token", "user"}` (sets `fan` role, min 8 char password) |
| `POST /api/auth/login` | Public | `{email, password}` → `{"token", "user"}` + `HttpOnly` refresh cookie |
| `GET /api/auth/google/url`, `POST /api/auth/google/callback`, `POST /api/auth/google` | Public | Google OIDC PKCE flow & ID-token verification |
| `POST /api/auth/refresh`, `POST /api/auth/logout`, `GET /api/auth/me` | Cookie / Bearer | Session rotation, revocation, current user |
| `GET /api/matches` | Public | List matches (`demo` first) with score summaries |
| `GET /api/matches/:id` | Public | Full match detail, innings scorecards, summaries (`:id` accepts UUID, `"demo"`, or `"cwc-2023-final"`) |
| `GET /api/matches/:id/balls?since=<seq>` | Public | `{"balls": [...]}` for all deliveries with `seq > since` |
| `WS /ws?matchId=<id>&since=<seq>` | Public | Snapshot → ordered Postgres replay (`seq > since`) → `replay_complete` → live Redis Pub/Sub frames (`ball`, `commentary`, `chat`, `leaderboard`, `innings_summary`, `wicket_alert`) |
| `POST /api/matches/:id/predictions` | Bearer | `{innings, over, bucket}` (`0-5`, `6-10`, `11+`); auto-locked when over starts |
| `GET /api/matches/:id/leaderboard` | Public | Ranked fan prediction leaderboard |
| `GET /api/matches/:id/chat`, `POST /api/matches/:id/chat` | Public / Bearer | Match chat (`5 msgs / 10s` rate limit, `422` AI abuse block) |
| `POST /api/matches/:id/ask` | Public | `{question}` → `{"answer": "..."}` grounded strictly in SQL match data |
| `POST /api/matches/:id/simulate` | Admin | `{action: "ball" \| "next_over" \| "end_innings" \| "pause" \| "resume" \| "reset_demo"}` (`403` for fans) |
| `GET /api/push/vapid-public-key`, `POST /api/push/subscribe`, `DELETE /api/push/subscribe` | Public / Optional Bearer | Web Push VAPID key & subscription management |

---

## Testing & Verification

### Backend Unit, Contract, Auth, AI & Pub/Sub Tests
```powershell
cd backend
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -e ".[dev]"
ruff check app tests
pytest -v
```

### Frontend Typecheck & Production Build
```powershell
cd frontend
npm run typecheck
npm run build
```

### 50-Client WebSocket Load & Reconnect Replay Test
With the backend running (locally on `ws://localhost:8000` or deployed on `wss://<api-host>`):
```powershell
cd backend
.\.venv\Scripts\python.exe scripts/ws_load_test.py --ws-base ws://localhost:8000 --http-base http://localhost:8000 --clients 50 --match-id demo
```
The script verifies 50 concurrent WebSocket connections, measures fan-out delivery latency (`< 1s` on live balls or admin simulation when `--admin-email`/`--admin-password` are passed), and tests `since=<seq>` reconnect replay ordering.

---

## Deploying to Render

This repository includes [`render.yaml`](render.yaml) to deploy **PostgreSQL + Redis + FastAPI (`backend/Dockerfile`) + Next.js (`frontend/`)** on Render. See [`render.yaml`](render.yaml) for the full service and environment configuration.
