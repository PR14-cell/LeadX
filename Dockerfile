# Single-container LeadX image (FastAPI backend + Next.js standalone UI)
# Ideal for Render, Railway, Fly.io, Google Cloud Run, Coolify, or standalone docker run.

FROM node:20-bookworm-slim AS web-builder
WORKDIR /web
COPY apps/web/package.json apps/web/package-lock.json ./
RUN npm ci
COPY apps/web/ ./
RUN mkdir -p public && NEXT_OUTPUT=standalone npm run build

FROM python:3.12.10-slim-bookworm AS runner

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    NODE_ENV=production \
    NEXT_TELEMETRY_DISABLED=1 \
    STANDALONE_MODE=true \
    DISCOVERY_CACHE_PATH=/data/discovery_cache.sqlite \
    INTERNAL_API_URL=http://127.0.0.1:8000 \
    PORT=3000

WORKDIR /app

COPY --from=web-builder /usr/local/bin/node /usr/local/bin/node

COPY apps/api/requirements.txt /app/api/requirements.txt
RUN python3 -m pip install --no-cache-dir -r /app/api/requirements.txt \
    && groupadd --system leadx \
    && useradd --system --gid leadx --create-home leadx \
    && mkdir -p /data /app/api /app/web \
    && chown -R leadx:leadx /data /app

COPY apps/api/app /app/api/app
COPY apps/api/alembic /app/api/alembic
COPY apps/api/alembic.ini /app/api/alembic.ini

COPY --from=web-builder /web/public /app/web/public
COPY --from=web-builder --chown=leadx:leadx /web/.next/standalone /app/web/
COPY --from=web-builder --chown=leadx:leadx /web/.next/static /app/web/.next/static

COPY scripts/docker-entrypoint.sh /usr/local/bin/docker-entrypoint.sh
RUN sed -i 's/\r$//' /usr/local/bin/docker-entrypoint.sh \
    && chmod +x /usr/local/bin/docker-entrypoint.sh

# Entrypoint fixes /data volume ownership on boot if needed, then drops privileges to leadx:leadx.
VOLUME ["/data"]
EXPOSE 3000

HEALTHCHECK --interval=30s --timeout=5s --start-period=15s --retries=3 \
    CMD ["python3", "-c", "import os, urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/api/v1/health', timeout=2); urllib.request.urlopen(f'http://127.0.0.1:{os.environ.get(\"PORT\", \"3000\")}/', timeout=2)"]

ENTRYPOINT ["/usr/local/bin/docker-entrypoint.sh"]
