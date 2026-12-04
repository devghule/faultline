"""FastAPI application factory."""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI
from pydantic import BaseModel

from faultline_api import __version__
from faultline_api.jobs import app as jobs_app
from faultline_api.routes import webhooks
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

    app.include_router(webhooks.router)
    return app


app = create_app()
