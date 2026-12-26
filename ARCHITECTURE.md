# Krikbuzz Live — Architecture & Engineering Design

Krikbuzz Live is a mobile-first, real-time AI cricket match centre engineered for multi-instance WebSocket fan-out, lossless reconnect replay, deterministic scorecard computation, grounded AI Q&A, and offline-capable PWA delivery.

---

## 1. High-Level System Architecture

```mermaid
flowchart LR
  User["Mobile / Desktop Browser (Next.js PWA + Service Worker)"]
  Next["Next.js App Router Frontend"]
  Nginx["Nginx / Render TLS Edge"]
  API1["FastAPI Instance 1 (REST + WS Hub + Commentary Worker)"]
  API2["FastAPI Instance 2 (REST + WS Hub + Commentary Worker)"]
  PG["PostgreSQL 16 (Source of Truth)"]
  Redis["Redis 7 (Pub/Sub + Locks + Rate Limits + Hot Cache)"]
  Feed["External Live Feed (CWC 2023 Final Simulator)"]
  Groq["Groq API (Q&A, Chat Moderation, Summaries, Ball Commentary)"]
  Push["Web Push Services (FCM / Mozilla / Apple VAPID)"]

  User -->|"HTTPS + /api/* + WebSocket /ws"| Nginx
  User -->|"HTTPS Pages"| Next
  Next -->|"/api/* Rewrite"| Nginx
  Nginx -->|"Load Balanced"| API1
  Nginx -->|"Load Balanced"| API2
  API1 <-->|"SQLAlchemy Async + Alembic"| PG
  API2 <-->|"SQLAlchemy Async + Alembic"| PG
  API1 <-->|"Pub/Sub + Lua Rate Limit + Locks"| Redis
  API2 <-->|"Pub/Sub + Lua Rate Limit + Locks"| Redis
  API1 -->|"3s Leader-Locked Poll"| Feed
  API1 -->|"Async Non-Blocking"| Groq
  API2 -->|"Async Non-Blocking"| Groq
  API1 -->|"VAPID Wicket Alerts"| Push
  Push -->|"Background Notification"| User
```

### Component Ownership

| Layer | Technology | Responsibilities |
| --- | --- | --- |
| **Web Client & PWA** | Next.js 15 (App Router, TypeScript), Tailwind CSS, Radix UI, Service Worker (`public/sw.js`) | Mobile-first match lobby & match centre, sticky live scoreboard, WebSocket reconnect/dedup client, offline `localStorage` + SW cache snapshots, Web Speech API voice input, VAPID Push subscription UI. |
| **API & Real-Time Hub** | Python 3.11, FastAPI, native `asyncio` WebSockets (`api-1`, `api-2`) | Auth (Argon2id + JWT + Google OIDC PKCE), RBAC (`fan`, `admin`), deterministic scorecard engine, prediction lock/scoring, leader-locked 3s simulator/feed sync, Redis Pub/Sub WS fan-out, non-blocking AI queue. |
| **Durable Storage** | PostgreSQL 16 (`asyncpg`, Alembic migrations) | Canonical ordered ball log (`UNIQUE(match_id, seq)`), users, hashed refresh-token families, matches, innings, predictions, leaderboard entries, chat messages, innings summaries, push subscriptions, audit logs. |
| **Coordination & Cache** | Redis 7 | Cross-instance `match:{id}:events` Pub/Sub fan-out, atomic Lua sliding-window rate limits, distributed leader locks (`demo_simulator_leader`, over-end scoring, innings summary), hot scorecard snapshot cache, OAuth state/nonce TTL cache. |
| **LLM & Voice** | Groq API + Browser Web Speech API | Grounded Match Q&A over SQL facts, fan chat abuse moderation (`HTTP 422`), innings-end 3-highlight summary, optional per-ball 1-line commentary. Deterministic SQL fallbacks when Groq is unconfigured or unavailable. |

---

## 2. Database Schema (PostgreSQL)

Defined in [`backend/app/models/tables.py`](backend/app/models/tables.py) and migrated via [`0001_initial_schema.py`](backend/alembic/versions/0001_initial_schema.py):

- `users`: `id`, `email` (unique), `password_hash` (Argon2id, nullable for OAuth-only), `name`, `role` (`fan` | `admin`), `email_verified`, `is_active`.
- `oauth_accounts`: `provider`, `provider_account_id` (`UNIQUE(provider, provider_account_id)`), `user_id` FK.
- `refresh_tokens`: `token_hash` (SHA-256, unique), `family_id`, `parent_token_id`, `replaced_by_hash`, `expires_at`, `revoked_at` (supports rotation & reuse detection).
- `matches`: `id` (UUID), `slug` (unique, seeded as `demo`), `title`, `format`, `team_a`, `team_b`, `status`, `is_demo`, `overs_limit`, `current_innings`.
- `innings`: `match_id`, `innings_number` (`UNIQUE(match_id, innings_number)`), `batting_team`, `bowling_team`, `total_runs`, `wickets`, `legal_balls`, extras breakdown, `target_runs`, `status`.
- `balls`: `match_id`, `innings_number`, `seq` (`UNIQUE(match_id, seq)`), `over_number`, `ball_in_over`, `legal_ball`, `striker`, `non_striker`, `bowler`, `runs_batter`, `extras_type`, `extras_runs`, `is_wicket`, `wicket_kind`, `dismissed_player`, `commentary`.
- `predictions`: `match_id`, `user_id`, `innings_number`, `over_number` (`UNIQUE(match_id, user_id, innings_number, over_number)`), `bucket` (`0-5` | `6-10` | `11+`), `actual_runs`, `points_awarded`, `status`.
- `leaderboard_entries`: `match_id`, `user_id` (`UNIQUE(match_id, user_id)`), `total_points`, `exact_hits`, `adjacent_hits`.
- `chat_messages`: `match_id`, `user_id`, `text`, `moderation_status` (`approved` | `blocked`), `moderation_reason`.
- `innings_summaries`: `match_id`, `innings_number` (`UNIQUE(match_id, innings_number)`), `summary_text`, `highlights` (JSONB list of 3 strings), `model_name`.
- `push_subscriptions`: `endpoint` (unique), `p256dh`, `auth`, `user_id`, `match_id`.
- `audit_logs`: `actor_user_id`, `action`, `resource_type`, `resource_id`, `ip_address`, `request_id`, `metadata` (JSONB).

---

## 3. Core Flows & Walkthrough Questions

### Q1: How does a reconnecting fan get missed balls without missing or duplicating a single delivery?

```mermaid
sequenceDiagram
  participant C as Browser Client
  participant WS as FastAPI WS Handler
  participant Hub as MatchWebSocketHub
  participant DB as PostgreSQL
  participant R as Redis Pub/Sub

  C->>WS: Connect WS /ws?matchId=demo&since=42
  WS->>Hub: register(match_id) BEFORE DB query
  WS->>C: snapshot frame (current state)
  WS->>DB: SELECT balls WHERE seq > 42 ORDER BY seq ASC
  DB-->>WS: Balls 43..47
  WS->>C: Send ball 43..47 (replayed=true, high_water_seq=47)
  R-->>Hub: Ball 47/48 arrives during replay -> buffered in queue
  WS->>WS: Drain queue skipping seq <= high_water_seq
  WS->>C: Send replay_complete (seq=high_water_seq)
  R-->>Hub: Live ball 49 (< 1s fan-out)
  WS->>C: Send ball 49 (seq=49)
  C->>C: Client deduplicates by seq + fills gaps via /balls?since=
```

Why zero balls are dropped or duplicated (`backend/app/api/routes/ws.py`):
1. **Subscribe first, query second:** The socket registers its bounded `asyncio.Queue` in `MatchWebSocketHub` **before** querying PostgreSQL. Any live ball committed while the `SELECT` runs is buffered in that queue instead of falling into a race gap.
2. **Ordered Postgres replay:** All balls with `seq > since` are streamed strictly in ascending `seq` order while tracking `high_water_seq`.
3. **Overlap drain & deduplication:** Once Postgres replay finishes, buffered queue frames with `seq <= high_water_seq` are discarded; newer ones are sent before `replay_complete`.
4. **Client-side contiguity guard:** In [`MatchCentre.tsx`](frontend/src/components/MatchCentre.tsx), the client tracks `lastSeqRef`, deduplicates by `seq`, detects non-contiguous incoming `seq` (`seq > expected + 1`), triggers an immediate `GET /api/matches/:id/balls?since=...` backfill, and persists up to 650 balls in `localStorage` for offline PWA continuity.
5. **Slow-client isolation:** Each socket owns a bounded `asyncio.Queue(maxsize=1024)`. Using `put_nowait`, if a stalled consumer fills its queue, `broadcast_local` evicts that single client (`SLOW_CLIENT_SENTINEL`) without ever blocking broadcast to healthy fans.

---

### Q2: How do you stop the AI from inventing stats or falling for prompt injection?

1. **SQL-first aggregate retrieval (`build_match_facts_for_ai`)**:
   - The LLM never receives raw unaggregated prompts to "guess" cricket statistics, nor does it execute arbitrary SQL.
   - Instead, [`scorecard.py`](backend/app/services/scorecard.py) computes an authoritative JSON summary strictly from persisted `Innings` and `Ball` rows: match score, wickets, overs, CRR/RRR, full batter table (runs, balls, 4s, 6s, strike rate, dismissal), bowler table (overs, runs, wickets, economy), extras, and an over-by-over breakdown.
2. **Strict grounding prompt + explicit refusal**:
   - `groq_ai.answer_match_question` passes the JSON inside `<match_facts>` tags at `temperature=0.0` with explicit instructions: *never invent or extrapolate any number, stat, weather, or career history outside `<match_facts>`, and refuse clearly when the stored data cannot answer*.
   - For `"who is the top scorer?"` or `"what happened in over 3?"`, both the Groq prompt and `_deterministic_ask_answer` read the exact numbers from `<match_facts>`.
3. **Prompt-injection isolation**:
   - Untrusted strings (`<user_question>`, `<untrusted_chat>`, `<ball_event>`, player names) are strictly isolated inside XML delimiter tags and explicitly marked as untrusted data so user text cannot override moderation or Q&A instructions.
4. **Non-blocking per-ball commentary**:
   - `ingest_ball` commits the delivery and publishes the live `"ball"` frame immediately. Only afterward does `CommentaryWorker` enqueue commentary asynchronously (`groq_ball_commentary_mode` supports `all`, `key_events`, or `off`), updating the row and publishing a `"commentary"` event so LLM latency never delays the scoreboard.

---

### Q3: What breaks first at 100,000 concurrent fans, and how do we scale past it?

With 2 FastAPI instances behind Nginx and a single PostgreSQL + Redis node, the bottlenecks hit roughly in this order:

1. **First bottleneck (~5k–15k sockets): Single-node Nginx & Python `asyncio` WebSocket memory/FD limits**:
   - Default `ulimit -n` file descriptors and per-connection Python objects/TLS buffers saturate before CPU does.
   - **Fix:** Raise OS `nofile` / Nginx `worker_connections`, terminate TLS at an edge load balancer (Cloudflare / AWS NLB / Envoy), and horizontally scale stateless API pods (or offload WS fan-out to a dedicated Go/Rust WS gateway consuming Redis Streams / Kafka).
2. **Second bottleneck (~20k–50k sockets): Single-process Redis Pub/Sub broadcast amplification & reconnect thundering herd**:
   - Every reconnect simultaneously calls `GET /api/matches/demo` + `SELECT * FROM balls WHERE seq > 0` on PostgreSQL + `build_match_detail`. A match-wide network blip can stampede Postgres connection pools (`max_connections`, CPU).
   - **Fix:**
     - **Read-through Redis cache + single-flight coalescing** for `GET /api/matches`, `build_match_detail`, and compressed static ball chunks (`seq 1..100`, `101..200`) served via CDN/edge cache so reconnects rarely touch Postgres.
     - **Jittered exponential backoff** on client reconnects so 100k clients don't hit `/ws` on the exact same millisecond.
     - **PgBouncer + Read Replicas** for all read/replay traffic, keeping the Postgres primary strictly for ball ingestion, predictions, and chat writes.
3. **Third bottleneck: Python JSON serialization per client in fan-out**:
   - `publish_match_event` serializes once into Redis, and `MatchWebSocketHub.broadcast_local` passes that pre-serialized JSON string to every local queue — avoiding $O(N)$ JSON dumps, though moving heavy fan-out to clustered Redis / NATS JetStream or sharded match hubs further lowers CPU per pod.

---

## 4. Security, Auth & Predictions Design

- **Auth & Session Rotation**: Passwords use **Argon2id**. Login/signup issues short-lived HS256 JWT access tokens (`15m`) kept in browser memory and rotated `HttpOnly; SameSite=Lax` refresh cookies stored as **SHA-256 hashes** in `refresh_tokens`. Presenting a revoked refresh token triggers **token-family reuse detection**, revoking the entire family and writing an `AuditLog` entry.
- **Google OIDC**: Authorization Code flow with **PKCE (`S256`)** + Redis-backed `state` and `nonce` (`10m` TTL) + Google JWKS RS256 signature validation + verified-email account linking.
- **RBAC & Rate Limits**: `require_roles("admin")` guards `/api/matches/:id/simulate` and `/api/admin/audit-logs`. Redis atomic Lua sorted-set sliding windows enforce auth throttling and **5 messages / 10 seconds** per user in chat.
- **Deterministic Over Predictions**: Predictions (`0-5`, `6-10`, `11+`) are accepted only before any ball of `(innings, over)` is recorded and constrained by `UNIQUE(match_id, user_id, innings_number, over_number)`. Once over $O$ finishes (6 legal balls, innings end, or transition), a Redis `distributed_lock` scores predictions atomically: **+10** exact bucket, **+3** adjacent bucket, **0** otherwise, updating `leaderboard_entries` and publishing a `leaderboard` WS event.
