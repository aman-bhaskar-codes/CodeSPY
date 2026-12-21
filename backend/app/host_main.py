"""The single-host process: the API, the agent runtime and its worker in one place.

``python -m app.host_main`` serves the API on a loopback port (a reverse proxy terminates HTTPS in
front of it), runs the durable agent consumer and the retention loop, and stops all three together.
It is the demo deployment: ``CODESPY_ENVIRONMENT=local`` with GitHub App sign-in, an https
origin and an explicit invite list, a local object store on the host's disk and the host's Docker
for the per-session dev containers. It is not the multi-tenant hosted deployment (that needs S3,
queues and a separate worker fleet), and it refuses to start without an invite list.
"""

import asyncio
import os
import shutil
import signal

import uvicorn
from fastapi import FastAPI
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.adapters.queue.memory import MemoryQueue
from app.core.database_config import DatabaseSettings
from app.main import build_app, build_object_store
from app.observability import configure_logging
from app.scanners.docker import DockerController
from app.scanners.ownership import ScannerOwnership
from app.services.agent.runtime import AgentRuntime, AgentRuntimeSettings, build_agent_runtime
from app.services.agent.workflow_shadow import classify_locally
from app.services.extensions.wiring import gallery_from_environment, keyed_gallery_app
from app.settings import ServiceSettings, SettingsError
from app.source_read.adapter import DockerSourceReader
from app.worker_main import build_worker
from app.worker_main import run as run_worker


def check_host_settings(service: ServiceSettings, agent: AgentRuntimeSettings) -> None:
    """The conditions the demo host adds to the ordinary settings. Raises ``SettingsError``."""
    if service.environment != "local" or service.object_store != "local":
        raise SettingsError("the single-host process runs with a local environment and store")
    if service.auth_mode != "github_app":
        raise SettingsError("the single-host process needs CODESPY_AUTH_MODE=github_app")
    if not service.origin.startswith("https://"):
        raise SettingsError("CODESPY_ORIGIN must be the https:// address visitors use")
    if not service.allowed_github_ids():
        raise SettingsError("CODESPY_GITHUB_ALLOWED_IDS must list the invited accounts")
    if not agent.durable_wakeups:
        raise SettingsError("set AGENT_DURABLE_WAKEUPS=1: the worker runs beside the API")
    if agent.model == "scripted" and os.environ.get("CODESPY_HOST_ALLOW_SCRIPTED") != "1":
        raise SettingsError("the scripted model is for tests; choose a real model")
    if not service.source_reader_image:
        raise SettingsError("CODESPY_SOURCE_READER_IMAGE is required")
    if "investigation" in service.worker_operations.split(","):
        raise SettingsError("investigation needs Bedrock and is not run by the single host")


def build_reader(service: ServiceSettings) -> DockerSourceReader:
    assert service.source_reader_image  # check_host_settings ran first
    root = service.sandbox_root.resolve() / "agent-source-reader"
    image = service.source_reader_image
    owner = (
        ScannerOwnership.restore(root, image)
        if root.exists()
        else ScannerOwnership.create(root, image)
    )
    config = root / "docker-config"
    config.mkdir(mode=0o700, exist_ok=True)
    return DockerSourceReader(
        owner,
        DockerController(service.docker_executable, service.docker_socket, config),
        build_object_store(service),
    )


def clear_worker_workspaces(service: ServiceSettings) -> None:
    """Remove the worker's ownership workspaces left by an earlier start of this process.

    Each worker start claims its workspace exclusively (two runners must never share one), so a
    restart of the container would otherwise stop on the previous start's marker. On this host the
    process is the only user of the sandbox root, and its admission and analysis containers are
    short-lived, so a stale workspace holds nothing worth keeping. Only plain directories directly
    under the root are removed; a link is refused.
    """
    root = service.sandbox_root.resolve()
    for name in ("admission", "analysis"):
        path = root / name
        if path.is_symlink():
            raise SettingsError(f"{path} must not be a link")
        if path.is_dir():
            shutil.rmtree(path)


def build_host_app(
    service: ServiceSettings, agent: AgentRuntimeSettings, database: DatabaseSettings
) -> FastAPI:
    check_host_settings(service, agent)
    reader = build_reader(service)

    def runtime(factory: async_sessionmaker[AsyncSession]) -> AgentRuntime:
        return build_agent_runtime(
            agent,
            api_factory=factory,
            worker_factory=factory,
            reader=reader,
            workflow_classifier=(
                classify_locally if os.environ.get("AGENT_ROUTING_SHADOW") == "local" else None
            ),
        )

    return build_app(service, database, agent=runtime)


async def serve() -> None:
    service = ServiceSettings()
    configure_logging(service.log_level)
    agent = AgentRuntimeSettings.from_env(os.environ)
    app = build_host_app(service, agent, DatabaseSettings())
    runtime: AgentRuntime = app.state.agent_runtime
    assert runtime.worker is not None
    # Intake, admission and analysis share this process: wake-ups pass through memory, and the
    # recovery worker re-queues whatever a restart loses.
    clear_worker_workspaces(service)
    jobs = build_worker(service, app.state.session_factory, queue=MemoryQueue())
    port = int(os.environ.get("CODESPY_HOST_PORT", "8000"))
    server = uvicorn.Server(
        uvicorn.Config(
            app,
            host="127.0.0.1",
            port=port,
            access_log=False,
            proxy_headers=True,
            forwarded_allow_ips="127.0.0.1",
        )
    )
    stop = asyncio.Event()
    loop = asyncio.get_running_loop()
    for sig in (signal.SIGINT, signal.SIGTERM):
        loop.add_signal_handler(sig, stop.set)
    servers = [server]
    configured = gallery_from_environment()
    if configured is not None and configured[1] is not None:
        # The dev containers' editor servers install extensions from here, outside the sign-in.
        # They reach the host through Docker's gateway address, so it listens on all interfaces:
        # the host's firewall must not open this port to the internet (see the runbook).
        servers.append(
            uvicorn.Server(
                uvicorn.Config(
                    keyed_gallery_app(configured[0], configured[1]),
                    host="0.0.0.0",  # noqa: S104
                    port=int(os.environ.get("CODESPY_GALLERY_PORT", "8011")),
                    access_log=False,
                )
            )
        )
    tasks = [
        *(asyncio.create_task(s.serve()) for s in servers),
        asyncio.create_task(runtime.worker.serve(stop)),
        asyncio.create_task(runtime.retention.run_forever()),
        asyncio.create_task(run_worker(jobs, service, stop)),
    ]

    async def shutdown() -> None:
        await stop.wait()
        for s in servers:
            s.should_exit = True

    tasks.append(asyncio.create_task(shutdown()))
    try:
        done, _ = await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
        stop.set()
        for s in servers:
            s.should_exit = True
        for task in done:
            task.result()  # surface a crash
    finally:
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
        await runtime.aclose()


if __name__ == "__main__":
    asyncio.run(serve())
