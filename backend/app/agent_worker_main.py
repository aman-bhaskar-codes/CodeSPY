"""Run the durable agent consumer on a local workstation."""

import asyncio
import os
import signal

from app.core.database_config import DatabaseSettings
from app.db.session import build_engine, build_session_factory
from app.main import build_object_store
from app.scanners.docker import DockerController
from app.scanners.ownership import ScannerOwnership
from app.services.agent.runtime import AgentRuntimeSettings, build_agent_runtime
from app.services.agent.workflow_shadow import classify_locally
from app.settings import ServiceSettings, SettingsError
from app.source_read.adapter import DockerSourceReader


async def serve() -> None:
    service = ServiceSettings()
    if service.environment != "local" or service.object_store != "local":
        raise SettingsError("the agent worker currently supports a local object store only")
    agent = AgentRuntimeSettings.from_env(os.environ)
    if not agent.durable_wakeups or agent.sandbox_mode != "per_command":
        raise SettingsError(
            "the local agent worker needs durable wakeups and per-command sandboxes"
        )
    database = DatabaseSettings()
    if database.DB_POOL_SIZE + database.DB_MAX_OVERFLOW < 2:
        raise SettingsError("the local agent worker needs at least two database connections")
    image = service.source_reader_image
    if not image:
        raise SettingsError("CODESPY_SOURCE_READER_IMAGE is required")
    root = service.sandbox_root.resolve() / "agent-source-reader"
    owner = (
        ScannerOwnership.restore(root, image)
        if root.exists()
        else ScannerOwnership.create(root, image)
    )
    config = root / "docker-config"
    config.mkdir(mode=0o700, exist_ok=True)
    reader = DockerSourceReader(
        owner,
        DockerController(service.docker_executable, service.docker_socket, config),
        build_object_store(service),
    )
    engine = build_engine(database)
    stop = asyncio.Event()
    loop = asyncio.get_running_loop()
    for sig in (signal.SIGINT, signal.SIGTERM):
        loop.add_signal_handler(sig, stop.set)
    try:
        factory = build_session_factory(engine)
        runtime = build_agent_runtime(
            agent,
            api_factory=factory,
            worker_factory=factory,
            reader=reader,
            workflow_classifier=(
                classify_locally if os.environ.get("AGENT_ROUTING_SHADOW") == "local" else None
            ),
        )
        try:
            assert runtime.worker is not None
            await runtime.worker.serve(stop)
        finally:
            await runtime.aclose()
    finally:
        for sig in (signal.SIGINT, signal.SIGTERM):
            loop.remove_signal_handler(sig)
        await engine.dispose()


if __name__ == "__main__":
    asyncio.run(serve())
