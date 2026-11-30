"""FastAPI application factory."""

from fastapi import FastAPI
from pydantic import BaseModel

from faultline_api import __version__
from faultline_api.settings import get_settings


class Health(BaseModel):
    status: str
    version: str
    env: str


def create_app() -> FastAPI:
    settings = get_settings()
    app = FastAPI(title="Faultline API", version=__version__)

    @app.get("/healthz", response_model=Health, tags=["ops"])
    def healthz() -> Health:
        """Liveness: the process is up. Readiness (DB, queue) arrives with M2."""
        return Health(status="ok", version=__version__, env=settings.app_env)

    return app


app = create_app()
