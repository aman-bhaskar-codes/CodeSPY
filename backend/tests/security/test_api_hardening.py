# ruff: noqa: E501
"""Findings S-3, S-4, S-5 and S-6 of the security review: headers, rate limits, audit entries, hosted Gemini."""

import base64
import os
from pathlib import Path

import httpx
import pytest
from app.adapters.storage.local import LocalObjectStore
from app.api.application import ApiSettings, ApplicationPorts, create_app
from app.api.rate_limit import CLASSES, RateLimiter, classify
from app.services.agent.audit import AuditLog
from app.services.agent.runtime import AgentRuntimeSettings, SettingsError

# -- S-5: headers (no database) ---------------------------------------------------------------------


async def _ready():
    return True


def _app(**settings):
    origin = settings.pop("origin", "http://localhost:5173")
    return create_app(
        ApiSettings(
            environment=settings.pop("environment", "local"),
            auth_mode="disabled",
            origin=origin,
            **settings,
        ),
        ApplicationPorts(factory=None, store=None, readiness=_ready),  # type: ignore[arg-type]
    )


async def test_every_api_response_carries_the_baseline_security_headers():
    app = _app()
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://localhost:5173"
    ) as client:
        for response in (
            await client.get("/health/live"),
            await client.get("/api/v1/session"),  # an unauthenticated read
            await client.post("/api/v1/repositories", json={}),  # refused before any work: 401
        ):
            h = response.headers
            assert (
                h["x-content-type-options"] == "nosniff" and h["referrer-policy"] == "no-referrer"
            )
            assert (
                h["x-frame-options"] == "DENY"
                and h["cross-origin-resource-policy"] == "same-origin"
            )
            assert (
                "frame-ancestors 'none'" in h["content-security-policy"]
                and h["cache-control"] == "no-store"
            )
            assert "strict-transport-security" not in h  # plain http: no HSTS


async def test_a_https_deployment_also_sends_hsts():
    app = _app(environment="hosted", origin="https://app.example.test")
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="https://app.example.test"
    ) as client:
        response = await client.get("/health/live")
        assert "max-age=" in response.headers["strict-transport-security"]


# -- S-3: rate limits -------------------------------------------------------------------------------


def test_routes_fall_into_classes_and_health_and_the_webhook_are_exempt():
    assert (
        classify("GET", "/health/live") is None
        and classify("POST", "/api/v1/webhooks/github") is None
    )
    assert classify("GET", "/api/v1/auth/github/start") == "auth"
    assert classify("POST", "/api/v1/repositories/abc/uploads") == "heavy"
    assert classify("POST", "/api/v1/github-imports") == "heavy"
    assert classify("POST", "/api/v1/repositories/abc/snapshots/def/scans") == "heavy"
    assert classify("POST", "/api/v1/repositories/abc/snapshots/def/search/lexical") == "search"
    assert classify("POST", "/api/v1/agent-sessions/x/messages") == "write"
    assert classify("GET", "/api/v1/repositories") == "read"


def test_a_bucket_empties_refuses_with_a_wait_refills_and_is_per_caller_and_class():
    now = [1000.0]
    limiter = RateLimiter(clock=lambda: now[0])
    burst = int(CLASSES["auth"].capacity)
    assert all(limiter.take("auth", "a:1.2.3.4") is None for _ in range(burst))
    wait = limiter.take("auth", "a:1.2.3.4")
    assert wait is not None and wait >= 1
    assert limiter.take("auth", "a:5.6.7.8") is None  # another caller
    assert limiter.take("heavy", "a:1.2.3.4") is None  # another class
    now[0] += wait + 1
    assert limiter.take("auth", "a:1.2.3.4") is None  # refilled


def test_the_limiter_forgets_the_longest_idle_callers_when_it_grows_too_large(monkeypatch):
    import app.api.rate_limit as module

    monkeypatch.setattr(module, "MAX_KEYS", 50)
    limiter = RateLimiter()
    for i in range(80):
        limiter.take("read", f"a:{i}")
    assert (
        len(limiter._buckets) == 50
        and ("read", "a:0") not in limiter._buckets
        and ("read", "a:79") in limiter._buckets
    )


async def test_hammering_sign_in_gets_429_with_retry_after_while_health_stays_open():
    app = _app()
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://localhost:5173"
    ) as client:
        codes = [
            (await client.get("/api/v1/auth/github/start")).status_code
            for _ in range(int(CLASSES["auth"].capacity) + 3)
        ]
        assert codes[: int(CLASSES["auth"].capacity)] == [503] * int(
            CLASSES["auth"].capacity
        )  # not configured here, but reached
        limited = await client.get("/api/v1/auth/github/start")
        assert limited.status_code == 429 and int(limited.headers["retry-after"]) >= 1
        assert limited.json()["code"] == "rate_limited" and limited.json()["retryable"] is True
        assert (
            limited.headers["x-content-type-options"] == "nosniff"
        )  # the refusal carries the headers too
        assert (await client.get("/health/live")).status_code == 200


async def test_the_limit_can_be_turned_off_for_a_test():
    app = _app(rate_limit=False)
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://localhost:5173"
    ) as client:
        codes = {(await client.get("/api/v1/auth/github/start")).status_code for _ in range(40)}
        assert codes == {503}


# -- S-6: Gemini is not for a hosted deployment -----------------------------------------------------

BASE = {
    "AGENT_EVENT_KEY": base64.b64encode(bytes(range(32))).decode(),
    "AGENT_SANDBOX_IMAGE": "codespy-sandbox:dev",
    "AGENT_SANDBOX_ROOT": "/var/lib/codespy/sandbox",
}


def test_a_hosted_deployment_refuses_gemini_even_with_every_opt_in():
    env = {**BASE, "AGENT_MODEL": "gemini", "GEMINI_API_KEY": "k", "CODESPY_LIVE_GEMINI": "1"}
    assert AgentRuntimeSettings.from_env(env).model == "gemini"  # owner testing: allowed
    with pytest.raises(SettingsError, match="owner testing only"):
        AgentRuntimeSettings.from_env({**env, "CODESPY_ENVIRONMENT": "hosted"})
    assert (
        AgentRuntimeSettings.from_env(
            {**BASE, "AGENT_MODEL": "scripted", "CODESPY_ENVIRONMENT": "hosted"}
        ).model
        == "scripted"
    )


# -- S-4: audit entries (needs the database) --------------------------------------------------------

pytestmark_db = pytest.mark.skipif(
    os.environ.get("CODESPY_TEST_SCHEMA_TARGET") != "head",
    reason="requires the current schema head",
)


@pytestmark_db
async def test_sensitive_actions_leave_an_audit_entry_and_failures_and_reads_do_not(
    factory, tmp_path
):
    from tests.phase2.api.test_session_upload_api import (
        fixture_api,
        scenario,  # noqa: F401
    )

    app, ctx, _ = await fixture_api(factory, tmp_path)
    audit = AuditLog()
    # the same application with the audit trail wired in
    app = create_app(
        ApiSettings(environment="test", auth_mode="local_fixture", origin="http://testserver"),
        ApplicationPorts(
            factory=factory,
            store=LocalObjectStore(Path(tmp_path) / "objects2"),
            fixture_context=ctx,
            audit=audit,
        ),
    )
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://testserver"
    ) as client:
        csrf = (await client.get("/api/v1/session")).json()["csrf_token"]
        headers = {
            "Origin": "http://testserver",
            "X-CSRF-Token": csrf,
            "Idempotency-Key": "audited-1",
        }
        body = {
            "repository_key": "audited-repo",
            "display_name": "Audited",
            "source_kind": "archive",
        }
        assert (
            await client.post("/api/v1/repositories", json=body, headers=headers)
        ).status_code == 201
        bad = await client.post(
            "/api/v1/repositories",
            json={"nope": 1},
            headers={**headers, "Idempotency-Key": "audited-2"},
        )
        assert bad.status_code == 422
        await client.get("/api/v1/repositories")  # a read: not audited
    async with factory() as s, s.begin():
        entries = await audit.read(s, ctx.org_id, 0, 100)
    created = [e for e in entries if e.kind == "repository.created"]
    assert len(created) == 1 and created[0].principal_id == ctx.principal_id
    assert (
        "audited-repo" not in created[0].detail and "Audited" not in created[0].detail
    )  # no request content
    assert [e.kind for e in entries].count("repository.created") == 1
    assert (await audit.verify(factory, ctx.org_id)).ok


@pytestmark_db
async def test_the_csrf_cookie_is_http_only_like_the_session_cookie(factory, tmp_path):
    from tests.phase2.api.test_session_upload_api import fixture_api

    app, _, _ = await fixture_api(factory, tmp_path)
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://testserver"
    ) as client:
        response = await client.get("/api/v1/session")
        cookies = response.headers.get_list("set-cookie")
        csrf = next(c for c in cookies if c.startswith("codespy_dev_csrf="))
        session = next(c for c in cookies if c.startswith("codespy_dev="))
        assert "HttpOnly" in csrf and "HttpOnly" in session and "SameSite=lax" in csrf
        assert response.json()["csrf_token"]  # the page still gets its token from the body
