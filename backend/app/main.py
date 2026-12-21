"""The API process: ``uvicorn --factory app.main:create_app_from_env``.

Reads ``CODESPY_*`` settings and the database settings from the environment, builds the ports
and returns the application. Nothing is read from files, and no credential is logged. AWS clients
use the standard credential chain (a task or instance role); a bucket that is not versioned or does
not support conditional writes stops startup rather than failing on the first upload.
"""

import asyncio
from collections.abc import Callable
from typing import TYPE_CHECKING, Any

from fastapi import FastAPI
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.adapters.aws_clients import aws_client
from app.adapters.github.oauth import GitHubOAuthProvider
from app.adapters.queue.sqs import SQSQueue
from app.adapters.storage.local import LocalObjectStore
from app.adapters.storage.s3 import S3ObjectStore
from app.api.application import ApiSettings, ApplicationPorts, create_app
from app.contracts.ingestion import (
    AdmissionPolicyV1,
    AdmissionPolicyV2,
    AdmissionPolicyV3,
    AdmissionPolicyV4,
    AdmissionPolicyV5,
)
from app.core.database_config import DatabaseSettings
from app.db.session import build_engine, build_session_factory
from app.observability import configure_logging
from app.ports.object_store import ObjectStore
from app.scanners.inputs import MetadataScanCapabilities, load_bundle, load_inputs
from app.scanners.inputs import scan_defaults as scan_defaults_for
from app.security.oauth import GrantCipher, OAuthService

if TYPE_CHECKING:
    from app.services.agent.runtime import AgentRuntime
from app.settings import ServiceSettings, SettingsError

ADMISSION_POLICIES = {
    "v1": AdmissionPolicyV1,
    "v2": AdmissionPolicyV2,
    "v3": AdmissionPolicyV3,
    "v4": AdmissionPolicyV4,
    "v5": AdmissionPolicyV5,
}


def build_object_store(settings: ServiceSettings, client: Any = None) -> ObjectStore:
    """The configured store. For S3 the bucket is checked once (versioning, conditional writes)
    before the process serves, so a misconfigured bucket stops startup, not the first upload."""
    if settings.object_store == "local":
        return LocalObjectStore(settings.object_root)
    assert settings.s3_bucket and settings.aws_region  # ServiceSettings guarantees both
    s3 = client or aws_client("s3", settings.aws_region)
    spool = LocalObjectStore(settings.object_root)
    return asyncio.run(S3ObjectStore.qualified(s3, settings.s3_bucket, spool, aws=True))


def build_queue(settings: ServiceSettings, client: Any = None) -> SQSQueue:
    """The worker's job queue (Amazon SQS)."""
    if not (settings.sqs_queue_url and settings.aws_region):
        raise SettingsError("CODESPY_SQS_QUEUE_URL and CODESPY_AWS_REGION are required")
    sqs = client or aws_client("sqs", settings.aws_region)
    return SQSQueue(sqs, settings.sqs_queue_url, aws=True)


def readiness(factory: async_sessionmaker[AsyncSession]) -> Any:
    async def ready() -> bool:
        try:
            async with factory() as session:
                await session.execute(text("SELECT 1"))
            return True
        except Exception:
            return False

    return ready


def build_app(
    settings: ServiceSettings,
    database: DatabaseSettings,
    *,
    agent: Callable[[async_sessionmaker[AsyncSession]], "AgentRuntime"] | None = None,
) -> FastAPI:
    """The API. With ``agent`` (the single-host deployment), the agent runtime is built over the
    same database factory and its commands, event cipher and gateway targets are served."""
    factory = build_session_factory(build_engine(database))
    runtime = agent(factory) if agent is not None else None
    oauth = None
    if settings.auth_mode == "github_app":
        assert settings.github_client_id and settings.github_client_secret  # checked at startup
        oauth = OAuthService(
            factory,
            GitHubOAuthProvider(
                settings.github_client_id,
                settings.github_client_secret.get_secret_value(),
                settings.origin.rstrip("/") + "/api/v1/auth/github/callback",
            ),
            GrantCipher("grant-1", settings.grant_secret()),
            settings.allowed_github_ids(),
        )
    api = ApiSettings(
        environment=settings.environment,
        auth_mode=settings.auth_mode,
        origin=settings.origin,
        rate_limit=settings.rate_limit,
        metrics_token=(
            settings.metrics_token.get_secret_value() if settings.metrics_token else None
        ),
    )
    scan_capabilities = scan_defaults = None
    if settings.scan_inputs_file is not None:
        inputs = load_inputs(settings.scan_inputs_file)
        bundle = (
            load_bundle(settings.advisory_bundle_file)
            if settings.advisory_bundle_file is not None
            else None
        )
        scan_capabilities = MetadataScanCapabilities(inputs, bundle)
        scan_defaults = scan_defaults_for(inputs, bundle)
    ports = ApplicationPorts(
        scan_capabilities=scan_capabilities,
        scan_defaults=scan_defaults,
        oauth=oauth,
        factory=factory,
        store=build_object_store(settings),
        readiness=readiness(factory),
        cursor_secret=settings.cursor_secret(),
        admission_policy=ADMISSION_POLICIES[settings.admission_policy](),
        agent_event_cipher=runtime.cipher if runtime else None,
        agent_commands=runtime.commands if runtime else None,
        agent_journal=runtime.deps.journal if runtime else None,
        agent_remote_targets=runtime.remote_targets if runtime else None,
    )
    app = create_app(api, ports)
    app.state.agent_runtime = runtime
    app.state.session_factory = factory
    return app


def create_app_from_env() -> FastAPI:
    """The uvicorn factory: settings come from the process environment only."""
    settings = ServiceSettings()
    configure_logging(settings.log_level)
    return build_app(settings, DatabaseSettings())
