"""Service settings read from the environment (``CODESPY_*``), validated before anything starts.

One place states what a deployment must provide. A hosted deployment cannot start with a fixture
identity, plain HTTP, a missing cursor key or a local object store: it fails here, with the name of
the setting, not later with a half-built application.
"""

import base64
import binascii
import re
from pathlib import Path
from typing import Literal, Self

from pydantic import Field, SecretStr, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class SettingsError(ValueError):
    """The environment does not describe a startable deployment."""


class ServiceSettings(BaseSettings):
    model_config = SettingsConfigDict(
        env_prefix="CODESPY_", extra="ignore", hide_input_in_errors=True
    )

    environment: Literal["local", "hosted"] = "local"
    #: The exact public origin of the web app, e.g. ``https://app.example.com``.
    origin: str = "http://localhost:5173"
    auth_mode: Literal["disabled", "github_app"] = "disabled"
    #: Base64 of at least 32 random bytes, shared by every API replica.
    cursor_key: SecretStr | None = Field(default=None, repr=False)
    object_store: Literal["local", "s3"] = "local"
    #: Directory of the ``local`` object store.
    object_root: Path = Path("work/objects")
    #: Name of the ``s3`` bucket and the worker's ``sqs`` queue (used once the AWS adapters exist).
    s3_bucket: str | None = None
    sqs_queue_url: str | None = None
    aws_region: str | None = None
    #: Worker only: the pinned admission image ID (``sha256:...``) and its scratch directory.
    admission_image: str | None = None
    sandbox_root: Path = Path("work/sandbox")
    #: Admission policy new uploads are checked under; ``v5`` also admits ELF/PE/Mach-O binaries
    #: and bundles under ``dist/`` or ``build/``. Stored snapshots keep their own policy.
    admission_policy: Literal["v1", "v2", "v3", "v4", "v5"] = "v1"
    #: Worker only: job kinds it consumes, comma separated: ``admission``, ``analysis``,
    #: ``investigation``.
    worker_operations: str = "admission"
    #: API only: bearer token that opens ``GET /metrics`` (request counts and latency per route).
    metrics_token: SecretStr | None = Field(default=None, repr=False)
    #: API, ``github_app`` sign-in: the App's OAuth credentials, a base64 32-byte key that
    #: encrypts stored provider grants, and the numeric GitHub ids allowed to sign in
    #: (comma separated). The callback is ``<origin>/api/v1/auth/github/callback``.
    github_client_id: str | None = None
    github_client_secret: SecretStr | None = Field(default=None, repr=False)
    grant_key: SecretStr | None = Field(default=None, repr=False)
    github_allowed_ids: str = ""
    #: Worker only, for ``index``: the pinned indexer and source-reader image IDs (``sha256:...``),
    #: the runtime source hash the indexer must report, and the Docker CLI and daemon socket.
    index_image: str | None = None
    index_runtime_source_sha256: str | None = None
    source_reader_image: str | None = None
    #: Worker ``scan`` and API scan configuration: the file ``python -m app.scanners.inputs`` wrote
    #: (pinned scanner image and its runtime manifest) and an optional offline advisory bundle.
    scan_inputs_file: Path | None = None
    advisory_bundle_file: Path | None = None
    docker_executable: Path = Path("/usr/local/bin/docker")
    docker_socket: Path = Path("/var/run/docker.sock")
    #: Worker only, for ``investigation``: model runtime settings (JSON of ``ModelRuntimeSettings``)
    #: and the base64 32-byte key that encrypts continuations and stored model results.
    model_config_file: Path | None = None
    continuation_key: SecretStr | None = Field(default=None, repr=False)
    #: Worker only, optional: a second database role for the admission step of model calls.
    admission_database_url: SecretStr | None = Field(default=None, repr=False)
    #: Worker only: the pinned analysis image ID and the toolchain hash its label must carry.
    analysis_image: str | None = None
    analysis_toolchain_hash: str | None = None
    log_level: Literal["debug", "info", "warning", "error"] = "info"
    #: Requests allowed per route class and caller; off only for local development.
    rate_limit: bool = True

    @model_validator(mode="after")
    def startable(self) -> Self:
        if self.environment == "hosted":
            if not self.origin.startswith("https://"):
                raise SettingsError("CODESPY_ORIGIN must be an https:// origin when hosted")
            if self.auth_mode != "github_app":
                raise SettingsError("CODESPY_AUTH_MODE must be github_app when hosted")
            if self.cursor_key is None:
                raise SettingsError("CODESPY_CURSOR_KEY is required when hosted")
            if self.object_store != "s3":
                raise SettingsError("CODESPY_OBJECT_STORE must be s3 when hosted")
            if not self.rate_limit:
                raise SettingsError("CODESPY_RATE_LIMIT cannot be off when hosted")
        if self.auth_mode == "github_app":
            if not (self.github_client_id and self.github_client_secret and self.grant_key):
                raise SettingsError(
                    "CODESPY_GITHUB_CLIENT_ID, CODESPY_GITHUB_CLIENT_SECRET and "
                    "CODESPY_GRANT_KEY are required for github_app"
                )
            self.grant_secret()
            self.allowed_github_ids()
            if self.environment == "hosted" and not self.allowed_github_ids():
                raise SettingsError("CODESPY_GITHUB_ALLOWED_IDS is required when hosted")
        if self.object_store == "s3" and not (self.s3_bucket and self.aws_region):
            raise SettingsError("CODESPY_S3_BUCKET and CODESPY_AWS_REGION are required for s3")
        if self.cursor_key is not None:
            self.cursor_secret()  # fail now, not on the first page request
        return self

    def grant_secret(self) -> bytes:
        try:
            raw = base64.b64decode(self.grant_key.get_secret_value(), validate=True)  # type: ignore[union-attr]
        except (binascii.Error, ValueError, AttributeError):
            raise SettingsError("CODESPY_GRANT_KEY must be base64") from None
        if len(raw) != 32:
            raise SettingsError("CODESPY_GRANT_KEY must decode to exactly 32 bytes")
        return raw

    def allowed_github_ids(self) -> frozenset[int] | None:
        names = [n.strip() for n in self.github_allowed_ids.split(",") if n.strip()]
        if not names:
            return None
        if not all(n.isdigit() and int(n) > 0 for n in names):
            raise SettingsError("CODESPY_GITHUB_ALLOWED_IDS must be numeric GitHub ids")
        return frozenset(int(n) for n in names)

    def cursor_secret(self) -> bytes | None:
        if self.cursor_key is None:
            return None
        try:
            raw = base64.b64decode(self.cursor_key.get_secret_value(), validate=True)
        except (binascii.Error, ValueError):
            raise SettingsError("CODESPY_CURSOR_KEY must be base64") from None
        if len(raw) < 32:
            raise SettingsError("CODESPY_CURSOR_KEY must decode to at least 32 bytes")
        return raw

    def operations(self) -> frozenset[str]:
        """The worker's operations; naming one makes its settings mandatory."""
        names = frozenset(n.strip() for n in self.worker_operations.split(",") if n.strip())
        unknown = names - {"admission", "analysis", "investigation", "index", "scan"}
        if unknown or not names:
            raise SettingsError(
                "CODESPY_WORKER_OPERATIONS must list admission, analysis, investigation, index "
                "and/or scan"
            )
        if "admission" in names and not self.admission_image:
            raise SettingsError("CODESPY_ADMISSION_IMAGE (a sha256:... image ID) is required")
        if "analysis" in names:
            if not self.analysis_image:
                raise SettingsError("CODESPY_ANALYSIS_IMAGE (a sha256:... image ID) is required")
            h = self.analysis_toolchain_hash or ""
            if len(h) != 64 or h == "0" * 64 or any(c not in "0123456789abcdef" for c in h):
                raise SettingsError(
                    "CODESPY_ANALYSIS_TOOLCHAIN_HASH must be 64 lowercase hex characters"
                )
        if "scan" in names and self.scan_inputs_file is None:
            raise SettingsError("CODESPY_SCAN_INPUTS_FILE is required for scan")
        if "index" in names:
            for value, setting in (
                (self.index_image, "CODESPY_INDEX_IMAGE"),
                (self.source_reader_image, "CODESPY_SOURCE_READER_IMAGE"),
            ):
                if not value or not re.fullmatch(r"sha256:[0-9a-f]{64}", value):
                    raise SettingsError(f"{setting} (a sha256:... image ID) is required")
            h = self.index_runtime_source_sha256 or ""
            if len(h) != 64 or h == "0" * 64 or any(c not in "0123456789abcdef" for c in h):
                raise SettingsError(
                    "CODESPY_INDEX_RUNTIME_SOURCE_SHA256 must be 64 lowercase hex characters"
                )
        if "investigation" in names:
            if self.model_config_file is None:
                raise SettingsError("CODESPY_MODEL_CONFIG_FILE is required for investigation")
            self.continuation_cipher_key()
        return names

    def continuation_cipher_key(self) -> bytes:
        if self.continuation_key is None:
            raise SettingsError("CODESPY_CONTINUATION_KEY is required for investigation")
        try:
            raw = base64.b64decode(self.continuation_key.get_secret_value(), validate=True)
        except (binascii.Error, ValueError):
            raise SettingsError("CODESPY_CONTINUATION_KEY must be base64") from None
        if len(raw) != 32:
            raise SettingsError("CODESPY_CONTINUATION_KEY must decode to exactly 32 bytes")
        return raw
