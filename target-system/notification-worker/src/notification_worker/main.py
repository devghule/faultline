import asyncio
import logging
import signal

from aiohttp import web

from notification_worker.chaos import FaultRegistry
from notification_worker.health import create_app
from notification_worker.sender import SimulatedSender
from notification_worker.settings import get_settings
from notification_worker.telemetry import configure_logging, start_telemetry
from notification_worker.worker import NotificationWorker

log = logging.getLogger("notification_worker")


async def serve() -> None:
    settings = get_settings()
    configure_logging(settings)
    providers = start_telemetry(settings)

    faults = FaultRegistry()
    worker = NotificationWorker(settings, SimulatedSender(settings.send_latency_ms, faults))
    runner = web.AppRunner(create_app(lambda: worker.ready, faults), access_log=None)
    await runner.setup()
    await web.TCPSite(runner, "0.0.0.0", settings.port).start()  # noqa: S104 (container port)
    await worker.start()
    log.info("notification-worker %s ready on :%d", settings.service_version, settings.port)

    stop = asyncio.Event()
    loop = asyncio.get_running_loop()
    for sig in (signal.SIGTERM, signal.SIGINT):
        loop.add_signal_handler(sig, stop.set)
    await stop.wait()

    log.info("shutting down")
    await worker.stop()
    await runner.cleanup()
    for provider in providers:
        provider.shutdown()


def run() -> None:
    asyncio.run(serve())


if __name__ == "__main__":
    run()
