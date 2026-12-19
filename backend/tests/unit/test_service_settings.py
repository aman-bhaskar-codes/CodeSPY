"""A deployment that cannot start safely fails at settings, naming the setting."""

import base64

import pytest
from app.main import build_app
from app.settings import ServiceSettings, SettingsError
from pydantic import ValidationError

KEY = base64.b64encode(b"k" * 32).decode()
HOSTED = {
    "environment": "hosted",
    "origin": "https://app.example.com",
    "auth_mode": "github_app",
    "cursor_key": KEY,
    "object_store": "s3",
    "s3_bucket": "b",
    "aws_region": "ap-south-1",
    "github_client_id": "client",
    "github_client_secret": "not-a-real-" + "secret",
    "grant_key": KEY,
    "github_allowed_ids": "101,202",
}


def test_local_defaults_are_startable_and_have_no_cursor_key():
    s = ServiceSettings()
    assert s.environment == "local" and s.cursor_secret() is None and s.rate_limit


def test_a_complete_hosted_configuration_is_accepted():
    assert ServiceSettings(**HOSTED).cursor_secret() == b"k" * 32


@pytest.mark.parametrize(
    ("change", "message"),
    [
        ({"origin": "http://app.example.com"}, "https"),
        ({"auth_mode": "disabled"}, "github_app"),
        ({"cursor_key": None}, "CURSOR_KEY is required"),
        ({"object_store": "local"}, "must be s3"),
        ({"rate_limit": False}, "RATE_LIMIT"),
        ({"s3_bucket": None}, "S3_BUCKET"),
        ({"cursor_key": base64.b64encode(b"short").decode()}, "at least 32"),
        ({"cursor_key": "not base64!"}, "base64"),
        ({"github_client_id": None}, "GITHUB_CLIENT_ID"),
        ({"grant_key": base64.b64encode(b"short").decode()}, "exactly 32"),
        ({"github_allowed_ids": ""}, "ALLOWED_IDS is required"),
        ({"github_allowed_ids": "octocat"}, "numeric GitHub ids"),
    ],
)
def test_hosted_refuses_unsafe_or_incomplete_settings(change, message):
    with pytest.raises((SettingsError, ValidationError), match=message):
        ServiceSettings(**{**HOSTED, **change})


def test_the_environment_is_read_with_the_codespy_prefix(monkeypatch):
    monkeypatch.setenv("CODESPY_ORIGIN", "http://localhost:9999")
    monkeypatch.setenv("CODESPY_RATE_LIMIT", "false")
    s = ServiceSettings()
    assert s.origin == "http://localhost:9999" and not s.rate_limit


def test_github_sign_in_builds_with_an_invite_list(tmp_path):
    from app.core.database_config import DatabaseSettings

    db = DatabaseSettings(DATABASE_URL="postgresql://u:p@127.0.0.1:1/none")  # type: ignore[arg-type]
    settings = ServiceSettings(
        **{**HOSTED, "environment": "local", "object_store": "local", "object_root": tmp_path}
    )
    assert settings.allowed_github_ids() == frozenset({101, 202})
    app = build_app(settings, db)
    assert any(r.path == "/api/v1/auth/github/start" for r in app.routes)  # type: ignore[attr-defined]


def test_a_local_app_builds_and_reports_not_ready_without_a_database(tmp_path, monkeypatch):
    from app.core.database_config import DatabaseSettings
    from fastapi.testclient import TestClient

    db = DatabaseSettings(DATABASE_URL="postgresql://u:p@127.0.0.1:1/none")  # type: ignore[arg-type]
    app = build_app(ServiceSettings(object_root=tmp_path / "objects"), db)
    with TestClient(app, base_url="http://localhost:5173") as client:
        assert client.get("/health/live").status_code == 200
        assert client.get("/health/ready").status_code == 503  # the database is unreachable


def test_the_container_probe_works_with_the_origin_host_header(tmp_path):
    from app.core.database_config import DatabaseSettings
    from fastapi.testclient import TestClient

    db = DatabaseSettings(DATABASE_URL="postgresql://u:p@127.0.0.1:1/none")  # type: ignore[arg-type]
    app = build_app(ServiceSettings(object_root=tmp_path / "o", origin="http://app.test"), db)
    with TestClient(app, base_url="http://127.0.0.1:8000") as client:
        assert client.get("/health/live").status_code == 400  # a wrong Host is refused
        ok = client.get("/health/live", headers={"Host": "app.test"})
        assert ok.status_code == 200


def test_the_admission_policy_is_chosen_explicitly_and_defaults_to_v1():
    from app.contracts.ingestion import AdmissionPolicyV1, AdmissionPolicyV5
    from app.main import ADMISSION_POLICIES

    assert ServiceSettings(_env_file=None).admission_policy == "v1"
    chosen = ServiceSettings(_env_file=None, admission_policy="v5").admission_policy
    assert ADMISSION_POLICIES[chosen]().digest() == AdmissionPolicyV5().digest()
    assert ADMISSION_POLICIES["v1"]().digest() == AdmissionPolicyV1().digest()
    with pytest.raises(ValueError):
        ServiceSettings(_env_file=None, admission_policy="v9")
