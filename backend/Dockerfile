# Backend with Tesseract, so the laptop runs what the server will run.
# Build and run from backend/:
#   docker build -t pdf-gateway-backend .
#   docker run --rm -p 8000:8000 --env-file .env -v pdf-gateway-files:/data pdf-gateway-backend
# Batch 8 adds docker-compose and takes network access away from the parsing worker.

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
    GATEWAY_TESSERACT_CMD=/usr/bin/tesseract

EXPOSE 8000

HEALTHCHECK --interval=30s --timeout=5s --start-period=20s --retries=3 \
    CMD ["python", "-c", "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/health', timeout=4)"]

# One process: the background runner fails "running" scans at startup (see app/runner.py).
CMD ["sh", "-c", "alembic upgrade head && exec uvicorn app.main:app --host 0.0.0.0 --port 8000 --workers 1"]
