"""Settings of a hosted deployment, read once from the process environment.

Secrets (database password, OAuth secret) arrive as environment variables injected by the
platform from its secret store; nothing here reads a file or calls a cloud API. Every value
is validated, so a misconfigured task stops at start-up.
"""

import base64
import re
from collections.abc import Mapping
from urllib.parse import urlsplit

from pydantic import BaseModel, ConfigDict, field_validator

_REGION = re.compile(r"[a-z]{2}(-[a-z]+)+-\d")


class HostedSettings(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, frozen=True)
    database_url: str
    origin: str
    aws_region: str
    bucket: str
    github_client_id: str
    github_client_secret: str
    #: Base64 of 32 random bytes: encrypts GitHub grants at rest. Injected from the secret store.
    grant_key: str
    grant_key_id: str = "grant-1"
    queue_url: str = ""
    log_level: str = "INFO"
    port: int = 8000

    @field_validator("database_url")
    @classmethod
    def _database(cls, value: str) -> str:
        parsed = urlsplit(value)
        if parsed.scheme != "postgresql+asyncpg" or not parsed.hostname or not parsed.username:
            raise ValueError("a postgresql+asyncpg URL with a host and a user is required")
        return value

    @field_validator("origin")
    @classmethod
    def _origin(cls, value: str) -> str:
        parsed = urlsplit(value)
        if parsed.scheme != "https" or not parsed.hostname or parsed.path not in {"", "/"}:
            raise ValueError("the public origin must be an exact HTTPS origin")
        return value.rstrip("/")

    @field_validator("github_client_id", "github_client_secret")
    @classmethod
    def _github(cls, value: str) -> str:
        if not value.strip() or value.strip().upper() in {"REPLACE_ME", "CHANGEME", "TODO"}:
            raise ValueError("a real GitHub App credential is required, not a placeholder")
        return value

    @field_validator("grant_key")
    @classmethod
    def _grant_key(cls, value: str) -> str:
        try:
            raw = base64.b64decode(value, validate=True)
        except ValueError:
            raise ValueError("grant key must be base64") from None
        if len(raw) != 32:
            raise ValueError("grant key must be 32 bytes")
        return value

    @field_validator("queue_url")
    @classmethod
    def _queue(cls, value: str) -> str:
        if value and not (value.startswith("https://sqs.") and ".amazonaws.com/" in value):
            raise ValueError("an AWS SQS queue URL is required")
        return value

    @field_validator("aws_region")
    @classmethod
    def _region(cls, value: str) -> str:
        if not _REGION.fullmatch(value):
            raise ValueError("an AWS region such as ap-south-1 is required")
        return value

    @field_validator("log_level")
    @classmethod
    def _level(cls, value: str) -> str:
        if value not in {"DEBUG", "INFO", "WARNING", "ERROR"}:
            raise ValueError("unknown log level")
        return value

    @field_validator("port")
    @classmethod
    def _port(cls, value: int) -> int:
        if not 1 <= value <= 65535:
            raise ValueError("port out of range")
        return value

    @classmethod
    def from_environment(cls, env: Mapping[str, str]) -> "HostedSettings":
        names = {
            "database_url": "CODESPY_DATABASE_URL",
            "origin": "CODESPY_ORIGIN",
            "aws_region": "AWS_REGION",
            "bucket": "CODESPY_BUCKET",
            "github_client_id": "CODESPY_GITHUB_CLIENT_ID",
            "github_client_secret": "CODESPY_GITHUB_CLIENT_SECRET",
            "grant_key": "CODESPY_GRANT_KEY",
        }
        optional = {
            "log_level": "CODESPY_LOG_LEVEL",
            "port": "CODESPY_PORT",
            "queue_url": "CODESPY_QUEUE_URL",
            "grant_key_id": "CODESPY_GRANT_KEY_ID",
        }
        missing = [name for name in names.values() if not env.get(name)]
        if missing:
            raise ValueError("missing environment: " + ", ".join(sorted(missing)))
        values: dict[str, object] = {key: env[name] for key, name in names.items()}
        for key, name in optional.items():
            if env.get(name):
                values[key] = int(env[name]) if key == "port" else env[name]
        return cls(**values)  # type: ignore[arg-type]
