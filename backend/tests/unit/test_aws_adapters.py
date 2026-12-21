"""The S3 and SQS adapters serve Amazon in a hosted deployment and still refuse it in tests."""

from types import SimpleNamespace

import pytest
from app.adapters.aws_clients import aws_client
from app.adapters.queue.sqs import SQSQueue
from app.adapters.storage.local import LocalObjectStore
from app.adapters.storage.s3 import S3ObjectStore
from app.domain.errors import ProviderCapacityUnsupported
from app.main import build_object_store, build_queue
from app.settings import ServiceSettings, SettingsError
from botocore.exceptions import ClientError

EMULATOR = SimpleNamespace(meta=SimpleNamespace(endpoint_url="http://127.0.0.1:4567"))
S3 = SimpleNamespace(meta=SimpleNamespace(endpoint_url="https://s3.ap-south-1.amazonaws.com"))
SQS = SimpleNamespace(meta=SimpleNamespace(endpoint_url="https://sqs.ap-south-1.amazonaws.com"))
QUEUE = "https://sqs.ap-south-1.amazonaws.com/123456789012/codespy-jobs"
HOSTED = {
    "environment": "hosted",
    "origin": "https://app.example.com",
    "auth_mode": "github_app",
    "cursor_key": "a" * 44,
    "object_store": "s3",
    "s3_bucket": "codespy-prod-objects",
    "aws_region": "ap-south-1",
    "sqs_queue_url": QUEUE,
    "github_client_id": "client",
    "github_client_secret": "not-a-real-" + "secret",
    "grant_key": "Z2dnZ2dnZ2dnZ2dnZ2dnZ2dnZ2dnZ2dnZ2dnZ2dnZ2c=",
    "github_allowed_ids": "101",
}


def test_aws_mode_accepts_real_endpoints_only(tmp_path):
    spool = LocalObjectStore(tmp_path)
    S3ObjectStore(S3, "codespy-prod-objects", spool, aws=True)
    for client, bucket in [(EMULATOR, "codespy-prod-objects"), (S3, "Bad_Bucket"), (S3, "ab")]:
        with pytest.raises(ValueError, match="Amazon S3"):
            S3ObjectStore(client, bucket, spool, aws=True)
    SQSQueue(SQS, QUEUE, aws=True)
    for client, url in [
        (EMULATOR, QUEUE),
        (SQS, "http://sqs.ap-south-1.amazonaws.com/123456789012/q"),
        (SQS, "https://evil.example.com/123456789012/q"),
        (SQS, "https://sqs.ap-south-1.amazonaws.com/notanaccount/q"),
    ]:
        with pytest.raises(ValueError, match="Amazon SQS"):
            SQSQueue(client, url, aws=True)


def test_without_the_aws_flag_a_test_can_never_reach_amazon(tmp_path):
    with pytest.raises(ValueError, match="emulator"):
        S3ObjectStore(S3, "codespy-prod-objects", LocalObjectStore(tmp_path))
    with pytest.raises(ValueError, match="loopback"):
        SQSQueue(SQS, QUEUE)


def test_real_clients_ignore_endpoint_overrides_and_need_no_keys(monkeypatch):
    monkeypatch.setenv("AWS_ENDPOINT_URL", "http://evil.test:9999")
    monkeypatch.setenv("AWS_ENDPOINT_URL_S3", "http://evil.test:9999")
    for service, host in [
        ("s3", "s3.ap-south-1.amazonaws.com"),
        ("sqs", "sqs.ap-south-1.amazonaws.com"),
    ]:
        assert aws_client(service, "ap-south-1").meta.endpoint_url == f"https://{host}"  # type: ignore[arg-type]
    with pytest.raises(ValueError):
        aws_client("s3", "../x")
    with pytest.raises(ValueError):
        aws_client("ec2", "ap-south-1")  # type: ignore[arg-type]


class FakeBucket:
    """The few S3 calls qualification makes, with versioning and conditional creation."""

    def __init__(self, versioning="Enabled", conditional=True):
        self.meta = S3.meta
        self.versioning, self.conditional = versioning, conditional
        self.objects: dict[str, str] = {}
        self.n = 0

    def get_bucket_versioning(self, **_):
        return {"Status": self.versioning} if self.versioning else {}

    def put_object(self, *, Key, IfNoneMatch=None, **_):  # noqa: N803
        if self.conditional and IfNoneMatch == "*" and Key in self.objects:
            raise ClientError({"ResponseMetadata": {"HTTPStatusCode": 412}, "Error": {}}, "Put")
        self.n += 1
        self.objects[Key] = f"v{self.n}"
        return {"VersionId": self.objects[Key]}

    def head_object(self, *, Key, **_):  # noqa: N803
        return {"VersionId": self.objects[Key]}

    def delete_object(self, *, Key, **_):  # noqa: N803
        self.objects.pop(Key, None)


def test_a_qualified_bucket_starts_and_a_bad_one_stops_startup(tmp_path):
    settings = ServiceSettings(**HOSTED, object_root=tmp_path / "spool")
    assert isinstance(build_object_store(settings, FakeBucket()), S3ObjectStore)
    with pytest.raises(ProviderCapacityUnsupported):
        build_object_store(settings, FakeBucket(versioning=""))
    with pytest.raises(ProviderCapacityUnsupported):
        build_object_store(settings, FakeBucket(conditional=False))


def test_the_queue_needs_its_settings():
    assert build_queue(ServiceSettings(**HOSTED), SQS).url == QUEUE
    with pytest.raises(SettingsError, match="SQS_QUEUE_URL"):
        build_queue(ServiceSettings(**{**HOSTED, "sqs_queue_url": None}), SQS)
