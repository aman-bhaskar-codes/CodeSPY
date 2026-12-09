import base64
from types import SimpleNamespace

import pytest
from app.adapters.queue.sqs import SQSQueue
from app.adapters.storage.local import LocalObjectStore
from app.adapters.storage.s3 import S3ObjectStore
from app.hosted_settings import HostedSettings
from app.main import build_app

GOOD = {
    "CODESPY_DATABASE_URL": "postgresql+asyncpg://u:p@db.example.com:5432/codespy",
    "CODESPY_ORIGIN": "https://app.example.com",
    "AWS_REGION": "ap-south-1",
    "CODESPY_BUCKET": "codespy-prod-1",
    "CODESPY_GITHUB_CLIENT_ID": "id",
    "CODESPY_GITHUB_CLIENT_SECRET": "secret",
    "CODESPY_GRANT_KEY": base64.b64encode(b"k" * 32).decode(),
}


def client(endpoint: str):
    return SimpleNamespace(meta=SimpleNamespace(endpoint_url=endpoint))


def test_settings_read_the_environment() -> None:
    settings = HostedSettings.from_environment({**GOOD, "CODESPY_PORT": "9000"})
    assert settings.port == 9000 and settings.origin == "https://app.example.com"


@pytest.mark.parametrize(
    "change",
    [
        {"CODESPY_ORIGIN": "http://app.example.com"},
        {"CODESPY_ORIGIN": "https://app.example.com/path"},
        {"CODESPY_DATABASE_URL": "postgresql://u:p@h/db"},
        {"AWS_REGION": "mars"},
        {"CODESPY_GRANT_KEY": base64.b64encode(b"short").decode()},
        {"CODESPY_GRANT_KEY": "not base64!"},
        {"CODESPY_QUEUE_URL": "http://127.0.0.1:4567/queue"},
        {"CODESPY_LOG_LEVEL": "TRACE"},
        {"CODESPY_GITHUB_CLIENT_ID": "REPLACE_ME"},
        {"CODESPY_GITHUB_CLIENT_SECRET": " "},
    ],
)
def test_settings_refuse_unsafe_values(change: dict[str, str]) -> None:
    with pytest.raises(ValueError):
        HostedSettings.from_environment({**GOOD, **change})


def test_settings_name_every_missing_variable() -> None:
    with pytest.raises(ValueError, match="CODESPY_BUCKET"):
        HostedSettings.from_environment({k: v for k, v in GOOD.items() if k != "CODESPY_BUCKET"})


def test_s3_store_takes_a_real_aws_bucket_only_on_the_regional_endpoint(tmp_path) -> None:  # type: ignore[no-untyped-def]
    spool = LocalObjectStore(tmp_path)
    S3ObjectStore(client("https://s3.ap-south-1.amazonaws.com"), "codespy-prod-1", spool, aws=True)
    for endpoint in (
        "http://127.0.0.1:4567",
        "https://evil.example.com",
        "http://s3.ap-south-1.amazonaws.com",
    ):
        with pytest.raises(ValueError):
            S3ObjectStore(client(endpoint), "codespy-prod-1", spool, aws=True)
    with pytest.raises(ValueError):
        S3ObjectStore(client("https://s3.ap-south-1.amazonaws.com"), "Bad_Bucket", spool, aws=True)
    # the default is still the owned emulator only
    with pytest.raises(ValueError):
        S3ObjectStore(client("https://s3.ap-south-1.amazonaws.com"), "codespy-prod-1", spool)


def test_sqs_queue_takes_only_the_regional_aws_url() -> None:
    url = "https://sqs.ap-south-1.amazonaws.com/123456789012/codespy-jobs"
    SQSQueue(client("https://sqs.ap-south-1.amazonaws.com"), url, aws=True)
    with pytest.raises(ValueError):
        SQSQueue(client("https://sqs.us-east-1.amazonaws.com"), url, aws=True)
    with pytest.raises(ValueError):
        SQSQueue(client("https://sqs.ap-south-1.amazonaws.com"), url)


def test_the_hosted_app_builds_without_contacting_anything() -> None:
    app = build_app(GOOD)
    assert app.title
