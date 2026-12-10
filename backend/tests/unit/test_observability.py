"""Request ids reach the response and every log line, and logs carry identifiers only."""

import json
import logging

import pytest
from app.logging_safe import describe
from app.main import build_app
from app.observability import JsonFormatter, configure_logging, request_id_var
from app.settings import ServiceSettings
from fastapi.testclient import TestClient


@pytest.fixture
def client(tmp_path):
    from app.core.database_config import DatabaseSettings

    db = DatabaseSettings(DATABASE_URL="postgresql://u:p@127.0.0.1:1/none")  # type: ignore[arg-type]
    app = build_app(ServiceSettings(object_root=tmp_path / "o", origin="http://app.test"), db)
    with TestClient(app, base_url="http://app.test") as c:
        yield c


def test_a_request_id_is_returned_generated_or_echoed(client):
    generated = client.get("/health/live").headers["x-request-id"]
    assert len(generated) == 32 and generated.isalnum()
    echoed = client.get("/health/live", headers={"X-Request-ID": "trace-abc_123.x"})
    assert echoed.headers["x-request-id"] == "trace-abc_123.x"
    for bad in ("short", "has space in it!", "x" * 65):
        got = client.get("/health/live", headers={"X-Request-ID": bad})
        assert got.headers["x-request-id"] != bad


def test_refused_hosts_and_errors_still_get_an_id(client):
    wrong = client.get("/health/live", headers={"Host": "evil.test"})
    assert wrong.status_code == 400 and "x-request-id" in wrong.headers
    assert "x-request-id" in client.get("/no-such-route").headers


def test_the_access_line_has_the_id_and_no_query_string(client, caplog):
    with caplog.at_level(logging.INFO, logger="codespy.access"):
        client.get("/health/live?token=secret", headers={"X-Request-ID": "trace-0001-abcd"})
    record = next(r for r in caplog.records if r.name == "codespy.access")
    assert record.path == "/health/live" and record.status == 200 and record.method == "GET"
    line = json.loads(JsonFormatter().format(record))
    assert line["path"] == "/health/live" and "secret" not in json.dumps(line)


def test_json_lines_carry_the_request_id_and_describe_errors_without_their_text():
    token = request_id_var.set("rid-12345678")
    try:
        try:
            raise ValueError("AKIAIOSFODNN7EXAMPLE leaked in a message")
        except ValueError:
            import sys

            record = logging.LogRecord(
                "x", logging.ERROR, __file__, 1, "failed", (), sys.exc_info()
            )
        line = json.loads(JsonFormatter().format(record))
    finally:
        request_id_var.reset(token)
    assert line["request_id"] == "rid-12345678" and line["level"] == "error"
    assert line["error"].startswith("ValueError") and "AKIA" not in json.dumps(line)
    assert describe(ValueError("x")) == "ValueError"


def test_configure_logging_replaces_handlers_with_json_and_silences_uvicorn_access():
    configure_logging("warning")
    root = logging.getLogger()
    assert len(root.handlers) == 1 and isinstance(root.handlers[0].formatter, JsonFormatter)
    assert root.level == logging.WARNING and logging.getLogger("uvicorn.access").disabled
    logging.getLogger("uvicorn.access").disabled = False
    root.handlers[:] = []


TOKEN = "metrics-" + "test-token"


def test_metrics_exist_only_with_a_token_and_count_by_route_template(tmp_path):
    from app.core.database_config import DatabaseSettings
    from fastapi.testclient import TestClient

    db = DatabaseSettings(DATABASE_URL="postgresql://u:p@127.0.0.1:1/none")  # type: ignore[arg-type]
    off = build_app(ServiceSettings(_env_file=None, object_root=tmp_path / "a"), db)
    with TestClient(off, base_url="http://localhost:5173") as client:
        assert client.get("/metrics").status_code == 404
    on = build_app(
        ServiceSettings(_env_file=None, object_root=tmp_path / "b", metrics_token=TOKEN), db
    )
    with TestClient(on, base_url="http://localhost:5173") as client:
        client.get("/health/live")
        client.get("/health/live")
        client.get("/api/v1/repositories/0000/anything-unknown")
        assert client.get("/metrics").status_code == 401
        assert client.get("/metrics", headers={"Authorization": "Bearer wrong"}).status_code == 401
        body = client.get("/metrics", headers={"Authorization": "Bearer " + TOKEN}).text
    assert 'codespy_http_requests_total{method="GET",route="/health/live",status="2xx"} 2' in body
    assert "0000" not in body  # raw paths never become labels
    assert 'route="unmatched"' in body
    assert 'codespy_http_request_seconds_count{method="GET",route="/health/live"} 2' in body
