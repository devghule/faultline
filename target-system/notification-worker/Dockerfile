# syntax=docker/dockerfile:1
# notification-worker image. Build context: repository root.
#   docker build -f target-system/notification-worker/Dockerfile -t notification-worker .

ARG PYTHON_IMAGE=python:3.12-slim-bookworm

FROM ${PYTHON_IMAGE} AS build
COPY --from=ghcr.io/astral-sh/uv:0.11.32 /uv /usr/local/bin/uv
ENV UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    UV_PYTHON_DOWNLOADS=never \
    UV_PROJECT_ENVIRONMENT=/app/.venv
WORKDIR /src

# Workspace manifests first: dependency layer is cached until uv.lock changes.
COPY pyproject.toml uv.lock .python-version ./
COPY apps/api/pyproject.toml apps/api/pyproject.toml
COPY apps/investigator/pyproject.toml apps/investigator/pyproject.toml
COPY chaos-lab/pyproject.toml chaos-lab/pyproject.toml
COPY target-system/notification-worker/pyproject.toml target-system/notification-worker/pyproject.toml
RUN --mount=type=cache,target=/root/.cache/uv \
    uv sync --frozen --no-dev --package notification-worker --no-install-workspace

COPY target-system/notification-worker target-system/notification-worker
RUN --mount=type=cache,target=/root/.cache/uv \
    uv sync --frozen --no-dev --package notification-worker --no-editable

FROM ${PYTHON_IMAGE} AS runtime
RUN groupadd --system app && useradd --system --gid app --no-create-home app
COPY --from=build --chown=app:app /app/.venv /app/.venv
ENV PATH="/app/.venv/bin:$PATH" \
    PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1
USER app
EXPOSE 8084
HEALTHCHECK --interval=10s --timeout=3s --start-period=15s --retries=3 \
  CMD ["python", "-c", "import urllib.request,sys; sys.exit(0 if urllib.request.urlopen('http://127.0.0.1:8084/healthz', timeout=2).status == 200 else 1)"]
CMD ["notification-worker"]
