# syntax=docker/dockerfile:1
# Chaos Lab image (ADR 0009/0010): runs `chaoslab run --backend k8s` inside the cluster.
# Context: repository root.   docker build -f chaos-lab/Dockerfile .
ARG PYTHON_IMAGE=python:3.12-slim-bookworm

FROM ${PYTHON_IMAGE} AS build
COPY --from=ghcr.io/astral-sh/uv:0.11.32 /uv /usr/local/bin/uv
ENV UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy UV_PYTHON_DOWNLOADS=never UV_PROJECT_ENVIRONMENT=/app/.venv
WORKDIR /src
COPY pyproject.toml uv.lock .python-version ./
COPY apps/api/pyproject.toml apps/api/pyproject.toml
COPY apps/investigator/pyproject.toml apps/investigator/pyproject.toml
COPY chaos-lab/pyproject.toml chaos-lab/pyproject.toml
COPY target-system/notification-worker/pyproject.toml target-system/notification-worker/pyproject.toml
RUN --mount=type=cache,target=/root/.cache/uv \
    uv sync --frozen --no-dev --package faultline-chaoslab --no-install-workspace
COPY apps/investigator apps/investigator
COPY chaos-lab chaos-lab
RUN --mount=type=cache,target=/root/.cache/uv \
    uv sync --frozen --no-dev --package faultline-chaoslab --no-editable

# kubectl for Chaos Mesh resources, matching the build platform (amd64 or arm64).
FROM ${PYTHON_IMAGE} AS kubectl
ARG TARGETARCH
ADD https://dl.k8s.io/release/v1.33.5/bin/linux/${TARGETARCH}/kubectl /kubectl
RUN chmod 0755 /kubectl

FROM ${PYTHON_IMAGE} AS runtime
RUN groupadd --system app && useradd --system --gid app --home /out app && mkdir /out && chown app:app /out
COPY --from=build --chown=app:app /app/.venv /app/.venv
COPY --from=kubectl /kubectl /usr/local/bin/kubectl
ENV PATH="/app/.venv/bin:$PATH" PYTHONUNBUFFERED=1
USER app
WORKDIR /out
ENTRYPOINT ["chaoslab"]
CMD ["run", "--backend", "k8s", "--count", "20", "--out", "/out"]
