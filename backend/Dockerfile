FROM python:3.11-slim

WORKDIR /app

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1

RUN apt-get update && apt-get install -y --no-install-recommends \
    build-essential \
    libpq-dev \
    ffmpeg \
    && rm -rf /var/lib/apt/lists/* \
    && groupadd --gid 10001 voiceops \
    && useradd --uid 10001 --gid 10001 --create-home voiceops

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY --chown=voiceops:voiceops app ./app
COPY --chown=voiceops:voiceops alembic ./alembic
COPY --chown=voiceops:voiceops alembic.ini .
COPY --chown=voiceops:voiceops pyproject.toml .

RUN mkdir -p /app/temp_audio /app/reports && chown -R voiceops:voiceops /app/temp_audio /app/reports

USER voiceops

EXPOSE 8000

HEALTHCHECK --interval=15s --timeout=5s --start-period=10s --retries=3 \
    CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/health/live')"

CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]
