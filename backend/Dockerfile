# Backend with Tesseract, so the laptop runs what the server will run.
# The whole app (database, backend, frontend) starts with `docker compose up` in the
# project root. This image alone, from backend/:
#   docker build -t pdf-gateway-backend .
#   docker run --rm -p 8000:8000 --env-file .env -v pdf-gateway-files:/data pdf-gateway-backend
#
# Hardening: a non-root user, no shell login, structured JSON logs without access logs,
# and the parsing worker refuses itself every network socket (seccomp, scanner/netblock.py)
# while the app keeps the network it needs for the database. docker-compose.yml also
# makes the root filesystem read-only and drops every Linux capability.

FROM python:3.12-slim-bookworm

RUN apt-get update \
    && apt-get install -y --no-install-recommends tesseract-ocr tesseract-ocr-eng \
    && rm -rf /var/lib/apt/lists/*

COPY --from=ghcr.io/astral-sh/uv:0.8.9 /uv /usr/local/bin/uv

ENV UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    UV_PYTHON_DOWNLOADS=never \
    UV_PYTHON=/usr/local/bin/python3.12 \
    PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

WORKDIR /app

# Dependencies first (exact versions from uv.lock), so code changes rebuild quickly.
COPY pyproject.toml uv.lock .python-version ./
RUN uv sync --frozen --no-dev --no-install-project

COPY scanner ./scanner
COPY app ./app
COPY migrations ./migrations
COPY alembic.ini ./
RUN uv sync --frozen --no-dev

# Runs as an unprivileged user. Page images go to /data (mount a volume to keep them).
RUN useradd --system --uid 10001 --home-dir /nonexistent --shell /usr/sbin/nologin gateway \
    && mkdir -p /data/files && chown -R gateway /data
USER gateway

ENV PATH="/app/.venv/bin:$PATH" \
    GATEWAY_STORAGE_DIR=/data/files \
    GATEWAY_TESSERACT_CMD=/usr/bin/tesseract \
    GATEWAY_LOG_FORMAT=json \
    GATEWAY_WORKER_BLOCK_NETWORK=true

EXPOSE 8000

HEALTHCHECK --interval=30s --timeout=5s --start-period=20s --retries=3 \
    CMD ["python", "-c", "import os, urllib.request; urllib.request.urlopen('http://127.0.0.1:%s/health' % os.environ.get('PORT', '8000'), timeout=4)"]

# One process: the background runner fails "running" scans at startup (see app/runner.py).
# No access log: it holds client addresses and paths; the app logs one line per scan.
# PORT: Vercel's container runtime sends traffic to port 80 unless the project sets PORT
# (this image runs as a non-root user, so it sets PORT=8000; docs/deploy.md).
# GATEWAY_MIGRATE_ON_START=false: the hosted app's database role cannot change tables, so
# migrations run from the laptop before a deploy instead.
CMD ["sh", "-c", "if [ \"${GATEWAY_MIGRATE_ON_START:-true}\" = true ]; then alembic upgrade head || exit 1; fi; exec uvicorn app.main:app --host 0.0.0.0 --port \"${PORT:-8000}\" --workers 1 --no-access-log"]
