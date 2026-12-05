# ===================== Requirements Export Stage =====================
# Export requirements from uv.lock for reproducible, secure builds
FROM python:3.12-slim AS requirements-stage

WORKDIR /tmp

# Use official uv image with pinned version for reproducibility
COPY --from=ghcr.io/astral-sh/uv:0.9.9 /uv /usr/local/bin/uv

# Copy the workspace manifests and uv.lock for deterministic export
COPY server/pyproject.toml server/uv.lock ./
COPY server/api/pyproject.toml api/pyproject.toml
COPY server/agent/sdk/pyproject.toml agent/sdk/pyproject.toml
COPY server/agent/tools/pyproject.toml agent/tools/pyproject.toml
COPY server/agent/server/pyproject.toml agent/server/pyproject.toml

# Export from lock file (not re-resolving dependencies!)
# Filter out the local project line and keep only external dependencies
RUN uv export --package nexus-backend --no-dev --no-editable -o /tmp/req-full.txt && \
    grep -vE "^\.(/api|/agent/[a-z]+)?$" /tmp/req-full.txt > requirements-prod.txt

# Export dev requirements from lock file
RUN uv export --package nexus-backend --extra dev --no-editable -o /tmp/req-dev-full.txt && \
    grep -vE "^\.(/api|/agent/[a-z]+)?$" /tmp/req-dev-full.txt > requirements-dev.txt

# ===================== Production Base Stage =====================
FROM python:3.12-slim AS base

WORKDIR /app

# Install uv for fast, secure package installation
COPY --from=ghcr.io/astral-sh/uv:0.9.9 /uv /usr/local/bin/uv

# Copy and install production requirements with uv (fast + hash verification)
COPY --from=requirements-stage /tmp/requirements-prod.txt .
RUN --mount=type=cache,target=/root/.cache/uv \
    uv pip install --system -r requirements-prod.txt && \
    rm requirements-prod.txt

# The engine packages are workspace members; their third-party dependencies are in the requirements above
COPY server/agent/sdk ./agent/sdk
COPY server/agent/tools ./agent/tools
COPY server/agent/server ./agent/server
RUN --mount=type=cache,target=/root/.cache/uv \
    uv pip install --system --no-deps ./agent/sdk ./agent/tools ./agent/server

# Copy source code, with the migrations and their configuration the readiness check reads,
# and the scripts an upgrade runs inside the container
COPY server/api/src ./src
COPY server/api/migrations ./migrations
COPY server/api/alembic.ini .
COPY server/api/scripts ./scripts

# Set Python path
ENV PYTHONPATH=/app:/app/src
ENV ALEMBIC_CONFIG=/app/alembic.ini

# ===================== Development Stage =====================
FROM base AS dev

WORKDIR /app/src

# Copy and install dev requirements with uv (fast + hash verification)
COPY --from=requirements-stage /tmp/requirements-dev.txt .
RUN --mount=type=cache,target=/root/.cache/uv \
    uv pip install --system -r requirements-dev.txt && \
    rm requirements-dev.txt

# Copy test files for development
COPY server/api/tests ./tests

# Create non-root user for security (same as production)
RUN groupadd -r appuser && useradd -r -m -g appuser appuser
RUN chown -R appuser:appuser /app
USER appuser

# Add quality-of-life configs for development
ENV PYTHONUNBUFFERED=1

# Development command with FastAPI CLI auto-reload
CMD ["fastapi", "dev", "interfaces/main.py", "--host", "0.0.0.0", "--port", "8000"]

# ===================== Migration Stage =====================
FROM base AS migrate

# Create non-root user for security
RUN groupadd -r appuser && useradd -r -m -g appuser appuser
RUN chown -R appuser:appuser /app
USER appuser

# The database URL is supplied when the container runs, never baked into the image
# Default command runs migrations
CMD ["alembic", "upgrade", "head"]

# ===================== Production Stage =====================
FROM base AS prod

WORKDIR /app/src

# Create non-root user for security
RUN groupadd -r appuser && useradd -r -m -g appuser appuser
RUN chown -R appuser:appuser /app
USER appuser

# Production command with FastAPI CLI and configurable workers
ENV WORKERS=1
CMD ["sh", "-c", "fastapi run interfaces/main.py --host 0.0.0.0 --port 8000 --workers $WORKERS"]
