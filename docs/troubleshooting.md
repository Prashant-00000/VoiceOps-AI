# Troubleshooting

| Symptom | Cause | Fix |
| --- | --- | --- |
| `GROQ_API_KEY is required when MOCK_LLM=false` | Startup validation caught missing credentials | Set `MOCK_LLM=true` for credential-free runs, or add `GROQ_API_KEY` in `.env`. |
| `Redis transport requires redis-py >= 6.1.0` | Older `redis-py` installed with Celery 5.6+ | Run `pip install "redis>=6.1.0,<8.0.0"` (already pinned in `backend/requirements.txt`). |
| `Celery Workers: no_workers (0)` on Observability | Redis is running, but no Celery worker process is started | Run `celery -A app.workers.celery_app.celery_app worker --loglevel=info` or start via Docker Compose. |
| `ignore_call_window is forbidden` (`HTTP 403`) | Normal execution enforces IST `08:00–19:00` calling window | Expected behavior. Bypass is permitted only in `APP_ENV=test` fixtures. |
| `Malformed or spoofed audio content` (`HTTP 400`) | File content bytes do not match extension magic header | Upload genuine audio (`.wav`, `.webm`, `.mp3`, `.ogg`, `.flac`, `.m4a`). |
| `Prompt version 'v1' is immutable` (`HTTP 409`) | Prompt is locked by existing experiments | Create a new version (e.g., `v2`) instead of mutating historical prompts. |
| `docker: failed to connect to dockerDesktopLinuxEngine` | Docker Desktop daemon is stopped on Windows | Start Docker Desktop before running `docker compose up --build`. |
| Vitest fails on `tests/e2e/dashboard.spec.ts` | Playwright spec picked up by Vitest | Already excluded via `exclude: ['**/e2e/**']` in `frontend/vite.config.ts`. |
| Microphone permission denied in browser | Browser blocked mic access | Allow mic in site settings, or use **Upload Audio** / **text-mode fallback**. |
| `gTTS` fails with network error | gTTS needs outbound internet to Google Translate | Expected offline; Voice API degrades gracefully to text response + `tts_error`. |
