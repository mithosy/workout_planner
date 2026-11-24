# syntax=docker/dockerfile:1.7
# FastAPI backend for the VPS (issue #64). Build from the REPOSITORY ROOT:
#   docker build -f deploy/vps/backend.Dockerfile -t ghcr.io/mithosy/awp-backend:dev .
# The context is the root because the catalog loader reads data/sample/ (catalog + photos) at
# startup; .dockerignore at the root allow-lists only what the image needs.

FROM python:3.12-slim AS builder
# uv pinned to the version that wrote backend/uv.lock (see backend/README prerequisites)
COPY --from=ghcr.io/astral-sh/uv:0.12.7 /uv /uvx /bin/
ENV UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy UV_PYTHON_DOWNLOADS=never
WORKDIR /app/backend
COPY backend/pyproject.toml backend/uv.lock ./
# dependencies first (cached while the lock file is unchanged), then the project itself
RUN uv sync --locked --no-dev --no-install-project
COPY backend/app ./app
RUN uv sync --locked --no-dev

FROM python:3.12-slim AS runtime
RUN groupadd --system --gid 10001 app \
    && useradd --system --uid 10001 --gid app --home-dir /app --shell /usr/sbin/nologin app \
    && mkdir -p /var/data /backups && chown app:app /var/data /backups
WORKDIR /app/backend
COPY --from=builder --chown=app:app /app/backend/.venv ./.venv
COPY --chown=app:app backend/app ./app
COPY --chown=app:app data/sample /app/data/sample
ENV PATH="/app/backend/.venv/bin:$PATH" \
    PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    AWP_ENVIRONMENT=production \
    AWP_DATABASE_URL=sqlite:////var/data/awp.db
USER app
EXPOSE 8000
VOLUME ["/var/data"]
HEALTHCHECK --interval=30s --timeout=5s --start-period=30s --retries=3 \
    CMD ["python", "-c", "import json,sys,urllib.request; d=json.load(urllib.request.urlopen('http://127.0.0.1:8000/api/health', timeout=4)); sys.exit(0 if d.get('status')=='ok' else 1)"]
# Caddy is the only client; trust its X-Forwarded-For so per-IP limits see the real address.
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000", "--proxy-headers", "--forwarded-allow-ips", "*"]
