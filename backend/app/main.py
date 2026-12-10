"""The API process: ``uvicorn --factory app.main:create_app_from_env``.

Reads ``CODESPY_*`` settings and the database settings from the environment, builds the ports
and returns the application. Nothing is read from files, and no credential is logged. The
object store is local until the AWS adapters exist; a hosted setup that asks for S3 stops here
with a clear error rather than falling back.
"""

from typing import Any

from fastapi import FastAPI
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.adapters.storage.local import LocalObjectStore
from app.api.application import ApiSettings, ApplicationPorts, create_app
from app.core.database_config import DatabaseSettings
from app.db.session import build_engine, build_session_factory
from app.ports.object_store import ObjectStore
from app.settings import ServiceSettings, SettingsError


def build_object_store(settings: ServiceSettings) -> ObjectStore:
    if settings.object_store == "local":
        return LocalObjectStore(settings.object_root)
    raise SettingsError("the s3 object store is not available in this build")


def readiness(factory: async_sessionmaker[AsyncSession]) -> Any:
    async def ready() -> bool:
        try:
            async with factory() as session:
                await session.execute(text("SELECT 1"))
            return True
        except Exception:
            return False

    return ready


def build_app(settings: ServiceSettings, database: DatabaseSettings) -> FastAPI:
    if settings.auth_mode == "github_app":
        raise SettingsError("github_app authentication is not wired into this entrypoint yet")
    factory = build_session_factory(build_engine(database))
    api = ApiSettings(
        environment=settings.environment,
        auth_mode=settings.auth_mode,
        origin=settings.origin,
        rate_limit=settings.rate_limit,
    )
    ports = ApplicationPorts(
        factory=factory,
        store=build_object_store(settings),
        readiness=readiness(factory),
        cursor_secret=settings.cursor_secret(),
    )
    return create_app(api, ports)


def create_app_from_env() -> FastAPI:
    """The uvicorn factory: settings come from the process environment only."""
    return build_app(ServiceSettings(), DatabaseSettings())
