"""A local API with only the agent, for the connected browser test and for trying the panel by hand.

It needs just the owned PostgreSQL (no emulator, no queues, no admission image): it migrates a fresh
database to the current head, creates one repository with a sealed demo snapshot, and serves the API with
the scripted local agent (a rule-based stand-in for the model over a demo workspace). Not for deployment.

    python scripts/agent_local.py --env-file <owned env file> [--ids-out ids.env] [--model gemini]

It prints ``CODESPY_E2E_REPOSITORY=... CODESPY_E2E_SNAPSHOT=...`` for the browser test, then serves on
127.0.0.1:8000. Run the frontend with ``npm --prefix frontend run dev`` (it proxies /api to port 8000).
"""

import argparse
import asyncio
import os
import shutil
import sys
from pathlib import Path
from uuid import uuid4

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))
sys.path.insert(0, str(ROOT))

import uvicorn
from app.adapters.storage.local import LocalObjectStore
from app.api.application import ApiSettings, ApplicationPorts, create_app
from app.contracts.persistence import RepositoryCreate
from app.models.phase2_tables import PHASE2_TABLES
from app.repositories.identity_repository import IdentityRepository
from app.repositories.repository_repository import RepositoryRepository
from app.services.agent.local_runtime import build_local_agent
from app.services.agent.retention import RetentionService
from app.services.extensions.wiring import gallery_from_environment, keyed_gallery_app
from sqlalchemy import insert, text
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from scripts import phase2_db as harness
from scripts.phase2_local import seed_demo_snapshot


def agent_model(kind: str):
    """The scripted demo model, or Gemini with the owner's own key (never read from any file here)."""
    if kind == "scripted":
        return None
    from app.adapters.model.gemini_agent import DEFAULT_MODELS, GeminiAgentModel
    from pydantic import SecretStr

    if os.environ.get("CODESPY_LIVE_GEMINI") != "1":
        raise SystemExit(
            "Gemini sends the conversation and the demo repository's files to Google. "
            "Set CODESPY_LIVE_GEMINI=1 to allow it."
        )
    key = os.environ.get("GEMINI_API_KEY", "")
    if not key:
        raise SystemExit("Set GEMINI_API_KEY in the environment (the owner's own key).")
    models = {
        profile: os.environ.get(f"GEMINI_MODEL_{profile.upper()}", default)
        for profile, default in DEFAULT_MODELS.items()
    }
    return GeminiAgentModel(SecretStr(key), models=models)


def remote_targets(args: argparse.Namespace):  # type: ignore[no-untyped-def]
    """A fixed VS Code server for every session, for trying the dev environment without a Docker sandbox."""
    if not args.remote_server:
        return None
    from app.ports.remote import RemoteTarget

    host, _, port = args.remote_server.partition(":")
    token = args.remote_token_file.read_text().strip() if args.remote_token_file else ""

    class Fixed:
        async def resolve(self, ctx, session_id):  # type: ignore[no-untyped-def]
            return RemoteTarget(host, int(port), token)

    return Fixed()


def preview_parts(args: argparse.Namespace):  # type: ignore[no-untyped-def]
    """(links for the API, the preview ASGI app) for ports of one running container, or (None, None)."""
    if not args.preview_container:
        return None, None
    import secrets
    from uuid import UUID

    from app.adapters.sandbox.exec_bridge import ExecBridge
    from app.api.preview_app import create_preview_app
    from app.ports.remote import RemoteTarget
    from app.services.preview import PreviewLinks, PreviewSigner, short_id

    signer = PreviewSigner(secrets.token_bytes(32))
    bridges: dict[int, ExecBridge] = {}

    class Container:
        async def port_target(self, org: UUID, session: UUID, port: int):  # type: ignore[no-untyped-def]
            bridge = bridges.get(port)
            if bridge is None or not bridge.started:
                bridge = ExecBridge("docker", args.preview_container, f"tcp:{port}")
                await bridge.start()
                bridges[port] = bridge
            return RemoteTarget(uds=bridge.path)

    def base(session: UUID, port: int) -> str:
        return f"http://{short_id(session)}-{port}.localhost:{args.preview_port}"

    return PreviewLinks(signer, base), create_preview_app(
        signer, Container(), domain="localhost"
    )


async def run(args: argparse.Namespace) -> None:
    values = harness.read_env(args.env_file)
    harness.verify_marker(values, values["CODESPY_TEST_DATABASE"])
    root = ROOT / "work" / "phase2" / ("agent-" + uuid4().hex)
    root.mkdir(mode=0o700, parents=True)
    database = harness.create_database(values, "agent")
    engines = []

    def factory(role: str, field: str):
        engine = create_async_engine(
            harness.url(
                values, database, role, values[field], driver="postgresql+asyncpg"
            ),
            pool_size=5,
            max_overflow=0,
            hide_parameters=True,
            connect_args={
                "command_timeout": 20,
                "server_settings": {"timezone": "UTC"},
            },
        )
        engines.append(engine)
        return async_sessionmaker(engine, expire_on_commit=False)

    try:
        harness.migrate(values, database, "head")
        harness.grant_app(values, database)
        bootstrap = factory("p2_migration", "CODESPY_TEST_MIGRATION_PASSWORD")
        async with bootstrap.begin() as session:
            ctx = await IdentityRepository(session).create_fixture(
                "agent-" + uuid4().hex[:12]
            )
            repo = await RepositoryRepository(session).create(
                ctx,
                RepositoryCreate(
                    repository_key="archive",
                    display_name="Local demo",
                    source_kind="archive",
                ),
            )
            await session.execute(
                insert(PHASE2_TABLES["org_work_limits"]).values(org_id=ctx.org_id)
            )
            await session.execute(
                insert(PHASE2_TABLES["repository_grants"]).values(
                    org_id=ctx.org_id,
                    repository_id=repo.id,
                    principal_id=ctx.principal_id,
                    permission="write",
                )
            )
        repository_id, snapshot_id = await seed_demo_snapshot(bootstrap, ctx, repo.id)
        ids = (
            f"CODESPY_E2E_REPOSITORY={repository_id} CODESPY_E2E_SNAPSHOT={snapshot_id}"
        )
        print(ids, flush=True)
        if args.ids_out:
            args.ids_out.write_text(ids + "\n")

        api_factory = factory("p2_api", "CODESPY_TEST_APP_PASSWORD")
        broker = factory("p2_broker", "CODESPY_TEST_BROKER_PASSWORD")
        local_agent = build_local_agent(broker, model=agent_model(args.model))

        async def ready() -> bool:
            async with api_factory() as session:
                await session.execute(text("SELECT 1"))
            return True

        preview_links, preview_app = preview_parts(args)
        app = create_app(
            ApiSettings(origin="http://127.0.0.1:5173", auth_mode="local_fixture"),
            ApplicationPorts(
                api_factory,
                LocalObjectStore(root / "objects"),
                ctx,
                readiness=ready,
                agent_event_cipher=local_agent.cipher,
                agent_commands=local_agent.commands,
                agent_remote_targets=remote_targets(args),
                agent_preview_links=preview_links,
            ),
        )
        if args.check:
            await ready()
            print("The agent-only API is ready.")
            return
        print(
            "API: http://127.0.0.1:8000 · frontend: npm --prefix frontend run dev",
            flush=True,
        )
        retention = asyncio.create_task(RetentionService(broker).run_forever())
        servers = [
            uvicorn.Server(
                uvicorn.Config(
                    app,
                    host="127.0.0.1",
                    port=8000,
                    access_log=False,
                    proxy_headers=False,
                )
            )
        ]
        if (
            preview_app is not None
        ):  # the preview origin: another port, and *.localhost host names
            servers.append(
                uvicorn.Server(
                    uvicorn.Config(
                        preview_app,
                        host="127.0.0.1",
                        port=args.preview_port,
                        access_log=False,
                        proxy_headers=False,
                    )
                )
            )
        gallery = gallery_from_environment()
        if gallery is not None and gallery[1] is not None:
            # the dev container's server installs extensions from here (CODESPY_GALLERY_PORT, default 8011), outside the sign-in
            servers.append(
                uvicorn.Server(
                    uvicorn.Config(
                        keyed_gallery_app(*gallery),
                        host="0.0.0.0",  # containers reach the host through its gateway address
                        port=int(os.environ.get("CODESPY_GALLERY_PORT", "8011")),
                        access_log=False,
                    )
                )
            )
        try:
            await asyncio.gather(*(server.serve() for server in servers))
        finally:
            retention.cancel()
            await local_agent.scheduler.aclose()
    finally:
        for engine in engines:
            await engine.dispose()
        harness.drop_database(values, database)
        shutil.rmtree(root, ignore_errors=True)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--env-file", type=Path, required=True)
    parser.add_argument("--ids-out", type=Path)
    parser.add_argument("--check", action="store_true")
    parser.add_argument(
        "--remote-server",
        help="host:port of a VS Code server for every session (local try-out of the dev environment)",
    )
    parser.add_argument("--remote-token-file", type=Path)
    parser.add_argument(
        "--preview-container",
        help="a running container whose loopback ports the preview server may reach (local try-out of port previews)",
    )
    parser.add_argument("--preview-port", type=int, default=8010)
    parser.add_argument("--model", choices=("scripted", "gemini"), default="scripted")
    asyncio.run(run(parser.parse_args()))


if __name__ == "__main__":
    main()
