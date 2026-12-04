# syntax=docker/dockerfile:1
# Faultline API image. Build context: repository root.
#   docker build -f apps/api/Dockerfile -t faultline-api .

ARG PYTHON_IMAGE=python:3.12-slim-bookworm

# ---------------------------------------------------------------- build
FROM ${PYTHON_IMAGE} AS build
COPY --from=ghcr.io/astral-sh/uv:0.11.32 /uv /usr/local/bin/uv
ENV UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    UV_PYTHON_DOWNLOADS=never \
    UV_PROJECT_ENVIRONMENT=/app/.venv
WORKDIR /src

# 1) Dependencies only: this layer is cached until the lockfile changes.
COPY pyproject.toml uv.lock .python-version ./
COPY apps/api/pyproject.toml apps/api/pyproject.toml
COPY apps/investigator/pyproject.toml apps/investigator/pyproject.toml
COPY chaos-lab/pyproject.toml chaos-lab/pyproject.toml
RUN --mount=type=cache,target=/root/.cache/uv \
    uv sync --frozen --no-dev --package faultline-api --no-install-workspace

# 2) Application code, installed non-editable so the runtime needs only the venv.
COPY apps/api apps/api
COPY apps/investigator apps/investigator
RUN --mount=type=cache,target=/root/.cache/uv \
    uv sync --frozen --no-dev --package faultline-api --no-editable

# ---------------------------------------------------------------- runtime
FROM ${PYTHON_IMAGE} AS runtime
RUN groupadd --system app && useradd --system --gid app --no-create-home app
COPY --from=build --chown=app:app /app/.venv /app/.venv
# Migrations run from the same image (the faultline-migrate service).
COPY --chown=app:app apps/api/alembic.ini /app/alembic.ini
COPY --chown=app:app apps/api/migrations /app/migrations
WORKDIR /app
ENV PATH="/app/.venv/bin:$PATH" \
    PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1
USER app
EXPOSE 8000
HEALTHCHECK --interval=10s --timeout=3s --start-period=10s --retries=3 \
  CMD ["python", "-c", "import urllib.request,sys; sys.exit(0 if urllib.request.urlopen('http://127.0.0.1:8000/healthz', timeout=2).status == 200 else 1)"]
CMD ["uvicorn", "faultline_api.main:app", "--host", "0.0.0.0", "--port", "8000", "--proxy-headers"]
