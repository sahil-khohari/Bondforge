# Stage 1: Build React + Vite + Tailwind frontend using pinned Node & package-lock.json
FROM node:22.14.0-bookworm-slim AS frontend-builder
WORKDIR /frontend
COPY frontend/package.json frontend/package-lock.json ./
RUN npm ci --no-audit --no-fund
COPY frontend/index.html frontend/tsconfig.json frontend/vite.config.ts ./
COPY frontend/src ./src
RUN npm run build

# Stage 2: Build locked production Python environment without dev dependencies
FROM python:3.13.11-slim-bookworm AS python-builder
COPY --from=ghcr.io/astral-sh/uv:0.7.12 /uv /uvx /bin/
WORKDIR /app
ENV UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy
COPY pyproject.toml uv.lock README.md ./
COPY src ./src
RUN uv sync --locked --no-dev --no-editable

# Stage 3: Minimal non-root runtime image
FROM python:3.13.11-slim-bookworm AS runtime
WORKDIR /app

RUN groupadd --system bondforge \
    && useradd --system --gid bondforge --home-dir /app --shell /usr/sbin/nologin bondforge

ENV PATH="/app/.venv/bin:$PATH" \
    PYTHONPATH="/app/src" \
    PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    BONDFORGE_DATA_DIR="/app/data" \
    BONDFORGE_FRONTEND_DIST="/app/frontend/dist" \
    PORT="8000"

COPY --from=python-builder --chown=bondforge:bondforge /app/.venv /app/.venv
COPY --from=python-builder --chown=bondforge:bondforge /app/src /app/src
COPY --from=frontend-builder --chown=bondforge:bondforge /frontend/dist /app/frontend/dist
COPY --chown=bondforge:bondforge data /app/data
COPY --chown=bondforge:bondforge scripts/docker-entrypoint.sh /app/scripts/docker-entrypoint.sh
RUN chmod 0755 /app/scripts/docker-entrypoint.sh

USER bondforge
EXPOSE 8000
STOPSIGNAL SIGTERM

HEALTHCHECK --interval=15s --timeout=3s --start-period=10s --retries=3 \
    CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/api/v1/health', timeout=2)" || exit 1

ENTRYPOINT ["/app/scripts/docker-entrypoint.sh"]
