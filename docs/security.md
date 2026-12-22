# Security Hardening & Privacy Controls

Implemented in [security.py](../backend/app/core/security.py) and [logging_utils.py](../backend/app/core/logging_utils.py).

## Controls Implemented

1. **API Key & Admin Access Control:**
   - Constant-time `hmac.compare_digest` verification via `X-API-Key` header (`API_ACCESS_KEY`).
   - Protects write/expensive routes (`POST /experiments`, `POST /experiments/{id}/start`, `POST /reports`).
   - Enforces fail-closed `503` if `APP_ENV=production` and `API_ACCESS_KEY` is unset.
   - `include_hidden=true` (borrowers) and `include_holdout_details=true` (scenarios) require admin access in production and are **redacted by default** everywhere.
2. **Redis-Backed Rate Limiting:**
   - `voice_transcribe`: 30/min/IP
   - `voice_synthesize`: 40/min/IP
   - `voice_turn`: 25/min/IP
   - `experiment_start`: 20/min/IP
   - Explicit in-memory fallback when Redis is unavailable.
3. **Upload & Audio Hardening:**
   - Extension whitelist + max size (`MAX_AUDIO_UPLOAD_MB=10`) + max duration (`120s`) + **binary magic-byte header validation** (`RIFF/WAVE`, `fLaC`, `OggS`, `EBML/WebM`, `ID3`/MPEG, `ftyp`/MP4). Rejects spoofed `MZ`/HTML/script uploads.
   - Temporary audio deleted in `finally` unless `RETAIN_SYNTHETIC_AUDIO=true`.
4. **Atomic Voice Turn Deduplication:**
   - Redis `SET voiceops:dedup:{conv}:{turn_id} 1 NX EX 3600` rejects duplicate submissions with `HTTP 409`.
5. **Standalone TTS Safety Gate:**
   - `POST /api/v1/voice/synthesize` runs `inspect_agent_output()` to block threats, harassment, and OTP/PIN requests before synthesis.
6. **Secret & PII Redaction in Structured JSON Logs:**
   - Automatically scrubs `gsk_...` keys, `Authorization: Bearer ...` tokens, passwords, and `birth_year=...` values.
7. **HTTP Security Headers & CORS:**
   - `X-Content-Type-Options: nosniff`, `X-Frame-Options: DENY`, `Referrer-Policy: strict-origin-when-cross-origin`, `Permissions-Policy: camera=(), geolocation=(), microphone=(self)` on both FastAPI and Nginx.
   - Restrictive origin list via `CORS_ORIGINS`.
8. **CI Security Scanning:**
   - GitHub Actions runs `pip-audit` and `gitleaks` secret scanning on pushes/PRs.
9. **Container Hardening:**
   - Backend and Celery worker run as non-root user `voiceops` (`uid 10001`).
