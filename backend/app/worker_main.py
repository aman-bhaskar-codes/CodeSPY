"""The worker process: ``python -m app.worker_main``.

Composes the queue consumer, outbox dispatcher, recovery, cleanup and event retention from the
environment and runs until SIGTERM or SIGINT, then stops its loops and closes the database engine.
It uses the database role in ``DATABASE_URL`` (give the worker its own role, not the API's).

What this entrypoint does not compose yet, and says so at startup: structural analysis, scans,
indexing, embeddings and investigations. Those jobs are not consumed here until their operations
are wired in (they need the analysis images and a model runtime, which are separate decisions).
"""

import asyncio
import logging
import signal
from collections.abc import Awaitable, Callable
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.admission.process import DockerAdmissionRunner
from app.core.database_config import DatabaseSettings
from app.db.session import build_engine, build_session_factory
from app.main import build_object_store, build_queue
from app.observability import configure_logging
from app.settings import ServiceSettings, SettingsError
from app.workers.cleanup import CleanupWorker
from app.workers.composition import build_worker_runtime
from app.workers.memory_maintenance import MemoryMaintenanceWorker
from app.workers.operations.admit_source import StoredAdmissionProcessor
from app.workers.recovery import RecoveryWorker
from app.workers.retention import RetentionWorker
from app.workers.runtime import WorkerRuntime

Tick = Callable[[], Awaitable[int]]
logger = logging.getLogger("codespy.worker")


def build_worker(
    settings: ServiceSettings,
    factory: async_sessionmaker[AsyncSession],
    *,
    store: Any = None,
    queue: Any = None,
    runner: Any = None,
) -> tuple[WorkerRuntime, Tick, Tick, Tick]:
    """The runtime and its recovery, cleanup and maintenance ticks; ports are injectable."""
    if runner is None:
        if not settings.admission_image:
            raise SettingsError("CODESPY_ADMISSION_IMAGE (a sha256:... image ID) is required")
        runner = DockerAdmissionRunner(settings.admission_image, settings.sandbox_root)
    store = store or build_object_store(settings)
    queue = queue or build_queue(settings)
    runtime = build_worker_runtime(
        factory=factory,
        queue=queue,
        store=store,
        admission=StoredAdmissionProcessor(factory, store, runner),
    )
    retention = RetentionWorker(factory)
    memory = MemoryMaintenanceWorker(factory)

    async def maintenance() -> int:
        return await memory.tick() + await retention.tick()

    return runtime, RecoveryWorker(factory).tick, CleanupWorker(factory, store).tick, maintenance


async def serve(settings: ServiceSettings, database: DatabaseSettings) -> None:
    engine = build_engine(database)
    stop = asyncio.Event()
    loop = asyncio.get_running_loop()
    for sig in (signal.SIGTERM, signal.SIGINT):
        loop.add_signal_handler(sig, stop.set)
    try:
        runtime, recovery, cleanup, maintenance = build_worker(
            settings, build_session_factory(engine)
        )
        logger.info(
            "worker starting; analysis, scan, index and investigation jobs are not consumed"
        )
        await runtime.run(stop, recovery, cleanup, memory_maintenance=maintenance)
        logger.info("worker stopped")
    finally:
        await engine.dispose()


def main() -> None:
    settings = ServiceSettings()
    configure_logging(settings.log_level)
    asyncio.run(serve(settings, DatabaseSettings()))


if __name__ == "__main__":
    main()
