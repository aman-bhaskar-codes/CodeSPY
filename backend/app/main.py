"""Production entry point of the API: ``uvicorn app.main:build_app --factory``.

Everything comes from the environment (``HostedSettings``); no file is read and nothing is
contacted at import.
The database and the object store are reached lazily, and ``/ready`` reports whether both answer.
"""

import base64
import logging
import os
from collections.abc import Mapping
from pathlib import Path
from tempfile import mkdtemp

import boto3
from fastapi import FastAPI
from pydantic import SecretStr
from sqlalchemy import text

from app.adapters.github.oauth import GitHubOAuthProvider
from app.adapters.io import blocking_call
from app.adapters.storage.local import LocalObjectStore
from app.adapters.storage.s3 import S3ObjectStore
from app.api.application import ApiSettings, ApplicationPorts, create_app
from app.core.database_config import DatabaseSettings
from app.db.session import build_engine, build_session_factory
from app.hosted_settings import HostedSettings
from app.security.oauth import GrantCipher, OAuthService


def build_app(env: Mapping[str, str] | None = None) -> FastAPI:
    settings = HostedSettings.from_environment(os.environ if env is None else env)
    logging.basicConfig(
        level=settings.log_level, format="%(asctime)s %(levelname)s %(name)s %(message)s"
    )
    engine = build_engine(DatabaseSettings(DATABASE_URL=SecretStr(settings.database_url)))
    factory = build_session_factory(engine)
    client = boto3.client(
        "s3",
        region_name=settings.aws_region,
        endpoint_url=f"https://s3.{settings.aws_region}.amazonaws.com",
    )
    spool = LocalObjectStore(_spool_root())
    store = S3ObjectStore(client, settings.bucket, spool, aws=True)
    oauth = OAuthService(
        factory,
        GitHubOAuthProvider(
            settings.github_client_id,
            settings.github_client_secret,
            settings.origin + "/api/v1/auth/github/callback",
        ),
        GrantCipher(settings.grant_key_id, base64.b64decode(settings.grant_key)),
    )
    versioning_checked = False

    async def ready() -> bool:
        nonlocal versioning_checked
        try:
            async with factory() as session:
                await session.execute(text("SELECT 1"))
            if not versioning_checked:
                status = await blocking_call(
                    lambda: client.get_bucket_versioning(Bucket=settings.bucket)
                )
                if status.get("Status") != "Enabled":
                    return False
                versioning_checked = True
        except Exception:  # not ready is an answer; the cause stays in the logs, never in the reply
            logging.getLogger("codespy.ready").warning("readiness check failed", exc_info=True)
            return False
        return True

    return create_app(
        ApiSettings(origin=settings.origin, auth_mode="github_app", environment="hosted"),
        ApplicationPorts(factory, store, oauth=oauth, readiness=ready),
    )


def _spool_root() -> Path:
    return Path(mkdtemp(prefix="codespy-spool-"))
