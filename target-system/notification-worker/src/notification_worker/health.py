"""Tiny HTTP server for liveness/readiness (and, from #26, fault switches). Never instrumented."""

from collections.abc import Callable

from aiohttp import web

from notification_worker.chaos import FaultRegistry, add_chaos_routes


def create_app(
    is_ready: Callable[[], bool], faults: FaultRegistry | None = None
) -> web.Application:
    async def healthz(_: web.Request) -> web.Response:
        return web.json_response({"status": "ok"})

    async def readyz(_: web.Request) -> web.Response:
        ready = is_ready()
        return web.json_response(
            {
                "status": "ready" if ready else "not_ready",
                "checks": [{"name": "rabbitmq", "ok": ready}],
            },
            status=200 if ready else 503,
        )

    app = web.Application()
    app.router.add_get("/healthz", healthz)
    app.router.add_get("/readyz", readyz)
    add_chaos_routes(app, faults or FaultRegistry())
    return app
