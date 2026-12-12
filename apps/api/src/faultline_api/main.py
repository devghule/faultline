"""FastAPI application factory."""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Annotated

from fastapi import Depends, FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import PlainTextResponse
from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncSession

from faultline_api import __version__
from faultline_api.db import get_session
from faultline_api.jobs import app as jobs_app
from faultline_api.ops import metrics_text
from faultline_api.routes import auth, costs, demo, events, incidents, investigations, webhooks
from faultline_api.settings import Settings, get_settings


class Health(BaseModel):
    status: str
    version: str
    env: str


@asynccontextmanager
async def lifespan(_: FastAPI) -> AsyncIterator[None]:
    async with jobs_app.open_async():  # lets request handlers enqueue jobs
        yield


def check_production_settings(settings: Settings) -> None:
    """Fail fast instead of serving production with a guessable secret."""
    if settings.app_env != "production" or settings.allow_insecure_defaults:
        return
    problems = settings.insecure_defaults()
    if problems:
        raise RuntimeError(
            "refusing to start in production with placeholder settings: " + ", ".join(problems)
        )


def create_app() -> FastAPI:
    settings = get_settings()
    app = FastAPI(title="Faultline API", version=__version__, lifespan=lifespan)

    @app.get("/healthz", response_model=Health, tags=["ops"])
    def healthz() -> Health:
        """Liveness: the process is up."""
        return Health(status="ok", version=__version__, env=settings.app_env)

    @app.get("/metrics", tags=["ops"], include_in_schema=False)
    async def metrics(
        session: Annotated[AsyncSession, Depends(get_session)],
        settings: Annotated[Settings, Depends(get_settings)],
    ) -> PlainTextResponse:
        """Faultline's own health as Prometheus gauges (ADR 0016). Not routed by the ingress."""
        return PlainTextResponse(
            await metrics_text(session, settings), media_type="text/plain; version=0.0.4"
        )

    check_production_settings(settings)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=[settings.ui_base_url],
        allow_credentials=True,
        allow_methods=["GET", "POST"],
        allow_headers=["Content-Type", "X-Requested-With"],
    )
    app.include_router(webhooks.router)
    app.include_router(auth.router)
    app.include_router(incidents.router)
    app.include_router(investigations.router)
    app.include_router(demo.router)
    app.include_router(costs.router)
    app.include_router(events.router)
    return app


app = create_app()
