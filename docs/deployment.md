# Deployment Guide

## 1. Local Docker Compose (Recommended for Full Stack)

```bash
cp .env.example .env
# Edit .env: set POSTGRES_PASSWORD, optional GROQ_API_KEY, API_ACCESS_KEY
docker compose up --build -d
docker compose ps
```

Startup sequence handled automatically by Compose:
1. `postgres` (healthcheck `pg_isready`) & `redis` (healthcheck `redis-cli ping`, AOF enabled).
2. `migrate` runs `alembic upgrade head` once and exits `0`.
3. `backend` and `worker` start after `migrate` succeeds (`restart: unless-stopped`, graceful `SIGTERM` 30s on worker).
4. `frontend` (Nginx) serves built static assets on port `5173`.

Seed database once:
```bash
docker compose exec backend python /app/scripts/seed_database.py
```

## 2. Cloud Hosting Blueprint (Not Currently Deployed)

> **Honest Status:** VoiceOps AI is **not** publicly deployed. Do not claim live deployment URLs.

- **Frontend:** Vercel / Netlify / Cloudflare Pages (`frontend/dist`, build arg `VITE_API_BASE_URL`).
- **Backend API:** Render / Railway / Fly.io / Cloud Run (`backend/Dockerfile`, command `uvicorn app.main:app --host 0.0.0.0 --port $PORT`).
- **Worker:** Separate service running the same backend image with `celery -A app.workers.celery_app.celery_app worker --loglevel=info --concurrency=2`.
- **PostgreSQL & Redis:** Managed PostgreSQL 16 (Neon / Supabase / RDS) + Managed Redis 7 (Upstash / Redis Cloud).
- **Mandatory Production Env Vars:** `APP_ENV=production`, `API_ACCESS_KEY=<strong-random-secret>`, `CORS_ORIGINS=https://<your-frontend-domain>`, `DATABASE_URL`, `REDIS_URL`, `GROQ_API_KEY` (if `MOCK_LLM=false`).
