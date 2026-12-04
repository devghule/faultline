"""FastAPI application factory."""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel

from faultline_api import __version__
from faultline_api.jobs import app as jobs_app
from faultline_api.routes import auth, costs, demo, events, incidents, investigations, webhooks
from faultline_api.settings import get_settings


class Health(BaseModel):
    status: str
    version: str
    env: str


@asynccontextmanager
async def lifespan(_: FastAPI) -> AsyncIterator[None]:
    async with jobs_app.open_async():  # lets request handlers enqueue jobs
        yield


def create_app() -> FastAPI:
    settings = get_settings()
    app = FastAPI(title="Faultline API", version=__version__, lifespan=lifespan)

    @app.get("/healthz", response_model=Health, tags=["ops"])
    def healthz() -> Health:
        """Liveness: the process is up."""
        return Health(status="ok", version=__version__, env=settings.app_env)

    if (
        settings.app_env == "production"
        and settings.faultline_auth_mode == "github"
        and settings.session_secret.get_secret_value() == "change-me-in-dotenv-please"
    ):
        raise RuntimeError("SESSION_SECRET must be set in production")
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
