# Krikbuzz Live

Real-time AI cricket match centre built with Next.js, FastAPI, PostgreSQL, Redis, and Groq.

## Current Foundation (Infra, DB Schema, Auth & Security)

- **Infrastructure**: Docker Compose with PostgreSQL 16, Redis 7, 2 FastAPI instances (`api-1`, `api-2`), and Nginx reverse proxy.
- **Database Schema & Migrations**: SQLAlchemy 2.0 async models + Alembic initial migration covering all 12 core tables (`users`, `oauth_accounts`, `refresh_tokens`, `matches`, `innings`, `balls`, `predictions`, `leaderboard_entries`, `chat_messages`, `innings_summaries`, `push_subscriptions`, `audit_logs`).
- **Seed Data**: Idempotent seed script creating demo `admin` & `fan` accounts plus the always-live demo match.
- **Auth & Security**:
  - Argon2id email/password signup & login with strict password validation
  - Google OIDC (Authorization Code + PKCE + state/nonce in Redis + JWKS validation, plus ID-token exchange)
  - Short-lived JWT access tokens + rotated hashed HttpOnly refresh tokens with family reuse detection
  - Server-enforced RBAC (`fan`, `admin`)
  - Atomic Redis sliding-window rate limiter
  - Audit logging, request-ID tracing, CORS allowlist, and strict security headers

## Quick Start

1. Copy `.env.example` to `.env` and fill in secrets (`JWT_SECRET_KEY`, optional `GOOGLE_CLIENT_ID` / `GOOGLE_CLIENT_SECRET`).
2. Start Docker Desktop, then run:
   ```bash
   docker compose up --build
   ```
3. Verify health:
   ```bash
   curl http://localhost:8000/api/health
   ```
4. Frontend dev server:
   ```bash
   cd frontend
   npm install
   npm run dev
   ```
