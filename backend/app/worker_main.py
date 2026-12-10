"""The worker process: ``python -m app.worker_main``.

Composes the queue consumer, outbox dispatcher, recovery, cleanup and event retention from the
environment and runs until SIGTERM or SIGINT, then stops its loops and closes the database engine.
It uses the database role in ``DATABASE_URL`` (give the worker its own role, not the API's).

``CODESPY_WORKER_OPERATIONS`` chooses what it consumes: ``admission`` (the default) and/or
``analysis`` (structural, AST-facts and binary/bundle-facts jobs in the analysis container). Naming
an operation makes its settings mandatory and a startup check proves its sandbox image before any
job is taken. Scans, indexing, embeddings and investigations are not composed here yet, and the
startup log says so.
"""

import asyncio
import logging
import signal
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import AsyncExitStack, asynccontextmanager
from typing import Any, NamedTuple

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.admission.process import DockerAdmissionRunner
from app.analyzers.runner import AnalysisProcessError, DockerAnalysisRunner
from app.core.bedrock_runtime import build_bedrock_wiring
from app.core.database_config import DatabaseSettings
from app.core.model_config import ModelRuntimeSettings, build_model_runtime
from app.db.session import build_engine, build_session_factory
from app.main import build_object_store, build_queue
from app.observability import configure_logging
from app.services.ast_finalization import AstFactsFinalizer
from app.services.binary_finalization import BinaryFactsFinalizer
from app.services.model_continuations import ContinuationCipher
from app.services.structural_finalization import StructuralFinalizer
from app.settings import ServiceSettings, SettingsError
from app.workers.cleanup import CleanupWorker
from app.workers.composition import build_worker_runtime
from app.workers.memory_maintenance import MemoryMaintenanceWorker
from app.workers.operations.admit_source import StoredAdmissionProcessor
from app.workers.operations.analyze_structure import StructuralAnalysisOperation
from app.workers.operations.ast_facts import AstFactsOperation, ProfileDispatchOperation
from app.workers.operations.binary_facts import BinaryFactsOperation
from app.workers.recovery import RecoveryWorker
from app.workers.retention import RetentionWorker
from app.workers.runtime import WorkerRuntime

Tick = Callable[[], Awaitable[int]]
logger = logging.getLogger("codespy.worker")


class WorkerParts(NamedTuple):
    runtime: WorkerRuntime
    recovery: Tick
    cleanup: Tick
    maintenance: Tick
    startup: Callable[[], Awaitable[None]]


def build_worker(
    settings: ServiceSettings,
    factory: async_sessionmaker[AsyncSession],
    *,
    store: Any = None,
    queue: Any = None,
    runner: Any = None,
    analysis_runner: Any = None,
    model_runtime: Any = None,
) -> WorkerParts:
    """The runtime, its ticks and a startup check; ports are injectable for tests.

    Each sandbox runner owns its own directory under ``sandbox_root``: a runner claims its
    directory with an exclusive ownership marker, so two runners (or a restart) cannot share one.
    """
    operations = settings.operations()
    store = store or build_object_store(settings)
    queue = queue or build_queue(settings)
    if "admission" in operations and runner is None:
        assert settings.admission_image  # operations() guarantees it
        runner = DockerAdmissionRunner(
            settings.admission_image, settings.sandbox_root / "admission"
        )
    if "analysis" in operations and analysis_runner is None:
        assert settings.analysis_image
        analysis_runner = DockerAnalysisRunner(
            settings.analysis_image, settings.sandbox_root / "analysis"
        )
    structural = None
    if "analysis" in operations:
        structural = ProfileDispatchOperation(
            factory,
            StructuralAnalysisOperation(
                factory, store, StructuralFinalizer(factory, store), analysis_runner
            ),
            AstFactsOperation(factory, store, AstFactsFinalizer(factory, store), analysis_runner),
            BinaryFactsOperation(
                factory, store, BinaryFactsFinalizer(factory, store), analysis_runner
            ),
        )
    if "investigation" in operations:
        if model_runtime is None:
            raise SettingsError("investigation needs an opened model runtime")
        if not any(p.enabled for p in model_runtime.registry.config.profiles):
            raise SettingsError("the model configuration enables no model profile")
    runtime = build_worker_runtime(
        factory=factory,
        queue=queue,
        store=store,
        admission=StoredAdmissionProcessor(factory, store, runner),
        structural=structural,
        model_runtime=model_runtime if "investigation" in operations else None,
    )
    retention = RetentionWorker(factory)
    memory = MemoryMaintenanceWorker(factory)

    async def maintenance() -> int:
        return await memory.tick() + await retention.tick()

    async def startup() -> None:
        """Prove each sandbox image before any job is taken; refuse to start on a mismatch."""
        if "admission" in operations:
            await runner.qualify()
        if "analysis" in operations:
            await analysis_runner.qualify_analysis()
            if await analysis_runner.readiness() != settings.analysis_toolchain_hash:
                raise AnalysisProcessError("analysis_unavailable")
            await analysis_runner.cleanup_pending()

    return WorkerParts(
        runtime,
        RecoveryWorker(factory).tick,
        CleanupWorker(factory, store).tick,
        maintenance,
        startup,
    )


@asynccontextmanager
async def open_model_runtime(
    settings: ServiceSettings,
    accounting_factory: async_sessionmaker[AsyncSession],
    admission_factory: async_sessionmaker[AsyncSession] | None,
) -> AsyncIterator[Any]:
    """The live Bedrock model runtime from the config file; nothing is called until a job runs."""
    import aioboto3  # type: ignore[import-untyped]

    assert settings.model_config_file is not None
    config = ModelRuntimeSettings.model_validate_json(settings.model_config_file.read_text())
    async with AsyncExitStack() as stack:
        wiring = await stack.enter_async_context(
            build_bedrock_wiring(
                config,
                session=aioboto3.Session(),
                reserve_sessions=accounting_factory,
                dispatch_sessions=accounting_factory,
            )
        )
        yield await stack.enter_async_context(
            build_model_runtime(
                config,
                accounting_factory=accounting_factory,
                admission_factory=admission_factory,
                bedrock_client=wiring.converse_client,
                continuation_cipher=ContinuationCipher(settings.continuation_cipher_key()),
            )
        )


async def serve(settings: ServiceSettings, database: DatabaseSettings) -> None:
    engine = build_engine(database)
    extra_engine = None
    stop = asyncio.Event()
    loop = asyncio.get_running_loop()
    for sig in (signal.SIGTERM, signal.SIGINT):
        loop.add_signal_handler(sig, stop.set)
    try:
        factory = build_session_factory(engine)
        async with AsyncExitStack() as stack:
            runtime = None
            if "investigation" in settings.operations():
                admission = None
                if settings.admission_database_url is not None:
                    extra_engine = build_engine(
                        DatabaseSettings(DATABASE_URL=settings.admission_database_url)
                    )
                    admission = build_session_factory(extra_engine)
                runtime = await stack.enter_async_context(
                    open_model_runtime(settings, factory, admission)
                )
            parts = build_worker(settings, factory, model_runtime=runtime)
            await run(parts, settings, stop)
    finally:
        await engine.dispose()
        if extra_engine is not None:
            await extra_engine.dispose()


async def run(parts: WorkerParts, settings: ServiceSettings, stop: asyncio.Event) -> None:
    await parts.startup()
    logger.info(
        "worker starting",
        extra={"operations": sorted(settings.operations())},
    )
    logger.info("scan, index and embedding jobs are not run by this worker")
    await parts.runtime.run(
        stop, parts.recovery, parts.cleanup, memory_maintenance=parts.maintenance
    )
    logger.info("worker stopped")


def main() -> None:
    settings = ServiceSettings()
    configure_logging(settings.log_level)
    asyncio.run(serve(settings, DatabaseSettings()))


if __name__ == "__main__":
    main()
