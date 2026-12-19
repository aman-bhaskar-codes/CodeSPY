# ruff: noqa: E501, SIM117
"""The preview server and its links (DE-8), against a real upstream on a Unix socket; no database."""

import tempfile
import threading
import time
from uuid import uuid4

import pytest
import uvicorn
from app.api.preview_app import create_preview_app
from app.ports.remote import RemoteTarget
from app.services.preview import COOKIE_NAME, PreviewLinks, PreviewSigner, short_id
from fastapi import FastAPI, Request, WebSocket
from fastapi.responses import JSONResponse
from starlette.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

KEY = bytes(range(32))
DOMAIN = "localhost"
PORT = 3000


def _upstream() -> FastAPI:
    app = FastAPI()

    @app.api_route("/{path:path}", methods=["GET", "POST"])
    async def anything(request: Request, path: str) -> JSONResponse:
        response = JSONResponse(
            {"path": "/" + path, "headers": dict(request.headers), "query": request.url.query}
        )
        response.set_cookie("theirs", "1")
        return response

    @app.websocket("/ws/{rest:path}")
    async def sock(ws: WebSocket, rest: str) -> None:
        await ws.accept()
        while True:
            message = await ws.receive()
            if message["type"] == "websocket.disconnect":
                return
            await ws.send_text("echo:" + (message.get("text") or ""))

    return app


@pytest.fixture(scope="module")
def upstream_socket():
    sock = tempfile.mkdtemp(prefix="pv") + "/s.sock"
    server = uvicorn.Server(uvicorn.Config(_upstream(), uds=sock, log_level="error"))
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    for _ in range(100):
        if server.started:
            break
        time.sleep(0.05)
    yield sock
    server.should_exit = True
    thread.join(5)


class Targets:
    def __init__(self, uds):
        self.uds = uds
        self.calls: list[tuple] = []

    async def port_target(self, org, session, port):
        self.calls.append((org, session, port))
        return RemoteTarget(uds=self.uds) if self.uds else None


class World:
    def __init__(self, uds, clock=time.time):
        self.org, self.session, self.owner = uuid4(), uuid4(), uuid4()
        self.signer = PreviewSigner(KEY, clock)
        self.targets = Targets(uds)
        self.app = create_preview_app(self.signer, self.targets, domain=DOMAIN, now=clock)
        self.links = PreviewLinks(
            self.signer, lambda session, port: f"http://{short_id(session)}-{port}.{DOMAIN}:8010"
        )

    def host(self, session=None, port=PORT):
        return f"{short_id(session or self.session)}-{port}.{DOMAIN}"

    def client(self, session=None, port=PORT):
        return TestClient(
            self.app, base_url=f"http://{self.host(session, port)}", follow_redirects=False
        )

    def code(self, session=None, port=PORT):
        return self.signer.code(self.org, session or self.session, port, self.owner)

    def enter(self, client, code=None):
        return client.get("/__codespy/enter", params={"code": code or self.code()})


def test_a_link_opens_once_then_the_cookie_serves_and_the_dev_server_sees_none_of_ours(
    upstream_socket,
):
    w = World(upstream_socket)
    c = w.client()
    assert c.get("/").status_code == 401  # nothing before the link
    entered = w.enter(c)
    assert entered.status_code == 303 and entered.headers["location"] == "/"
    cookie = entered.headers["set-cookie"].lower()
    assert (
        COOKIE_NAME in cookie
        and "httponly" in cookie
        and "samesite=lax" in cookie
        and "max-age=3600" in cookie
    )
    c.cookies.set("their_own", "keep-me")
    reply = c.get("/some/page", params={"a": "1"})
    body = reply.json()
    assert reply.status_code == 200 and body["path"] == "/some/page" and body["query"] == "a=1"
    sent = body["headers"]
    assert (
        COOKIE_NAME not in sent.get("cookie", "") and "their_own=keep-me" in sent["cookie"]
    )  # theirs pass, ours never
    assert sent["host"] == f"localhost:{PORT}" and sent["x-forwarded-host"].startswith(
        short_id(w.session)
    )
    assert (
        reply.headers["cross-origin-resource-policy"] == "same-origin"
        and reply.headers["referrer-policy"] == "no-referrer"
    )
    assert "theirs=1" in reply.headers["set-cookie"]  # the dev server's own cookie passes through
    assert w.targets.calls[-1] == (w.org, w.session, PORT)


def test_embedded_preview_is_limited_to_the_workbench_and_uses_a_partitioned_cookie(
    upstream_socket,
):
    w = World(upstream_socket)
    headers = {"Sec-Fetch-Dest": "iframe"}
    params = {"code": w.code()}
    blocked = w.client().get("/__codespy/enter", params=params, headers=headers)
    assert blocked.status_code == 403
    assert blocked.headers["content-security-policy"] == "frame-ancestors 'none'"

    origin = "https://ide.example.test"
    app = create_preview_app(
        w.signer, w.targets, domain=DOMAIN, secure_cookie=True, embed_origin=origin
    )
    client = TestClient(app, base_url=f"https://{w.host()}", follow_redirects=False)
    opened = client.get("/__codespy/enter", params=params, headers=headers)
    assert opened.status_code == 303
    cookie = opened.headers["set-cookie"]
    assert cookie.startswith("__Host-cs_preview_embed=")
    assert all(flag in cookie for flag in ("HttpOnly", "SameSite=none", "Secure", "Partitioned"))
    reply = client.get("/page", headers=headers)
    assert reply.status_code == 200
    assert reply.headers["content-security-policy"] == f"frame-ancestors {origin}"
    assert reply.headers["cache-control"] == "no-store"
    assert "__Host-cs_preview_embed" not in reply.json()["headers"].get("cookie", "")


def test_a_code_works_once_for_its_own_session_and_port_only_and_expires(upstream_socket):
    clock = [1000.0]
    w = World(upstream_socket, lambda: clock[0])
    code = w.code()
    assert w.enter(w.client(), code).status_code == 303
    assert w.enter(w.client(), code).status_code == 403  # used
    assert w.enter(w.client(), w.code(port=3001)).status_code == 403  # a code for another port
    assert (
        w.enter(w.client(port=3001), w.code()).status_code == 403
    )  # the host names another port than the code
    other = uuid4()
    assert (
        w.enter(w.client(session=other), w.code()).status_code == 403
    )  # the host names another session
    assert w.enter(w.client(), "not-a-code").status_code == 403
    stale = w.code()
    clock[0] += 61
    assert w.enter(w.client(), stale).status_code == 403  # expired
    forged = w.code().rsplit(".", 1)[0] + "." + "0" * 64
    assert w.enter(w.client(), forged).status_code == 403
    # a cookie is not accepted as a code and a code is not accepted as a cookie
    cookie = w.signer.cookie(w.signer.read_code(w.code()))
    assert w.enter(w.client(), cookie).status_code == 403
    c = w.client()
    c.cookies.set(COOKIE_NAME, w.code())
    assert c.get("/").status_code == 401


def test_a_cookie_is_bound_to_its_session_port_and_one_hour(upstream_socket):
    clock = [5000.0]
    w = World(upstream_socket, lambda: clock[0])
    c = w.client()
    w.enter(c)
    assert c.get("/").status_code == 200
    cookie = c.cookies.get(COOKIE_NAME)
    for session, port in ((uuid4(), PORT), (None, 3001)):
        other = w.client(session=session, port=port)
        other.cookies.set(COOKIE_NAME, cookie)
        assert (
            other.get("/").status_code == 401
        )  # the same cookie on another session's or port's host
    clock[0] += 3601
    assert c.get("/").status_code == 401  # an hour later


def test_not_a_preview_address_and_unsafe_next_targets(upstream_socket):
    w = World(upstream_socket)
    assert TestClient(w.app, base_url="http://example.com").get("/").status_code == 404
    assert (
        TestClient(w.app, base_url=f"http://{short_id(w.session)}-80.{DOMAIN}").get("/").status_code
        == 404
    )  # privileged port
    c = w.client()
    for target in ("//evil.test/x", "https://evil.test", "\\\\evil.test"):
        r = c.get("/__codespy/enter", params={"code": w.code(), "next": target})
        assert r.status_code == 303 and r.headers["location"] == "/"
    r = c.get("/__codespy/enter", params={"code": w.code(), "next": "/app?x=1"})
    assert r.headers["location"] == "/app?x=1"


def test_a_port_nothing_listens_on_and_a_missing_environment_say_so(upstream_socket):
    gone = World(tempfile.mkdtemp(prefix="pv") + "/nobody.sock")  # a socket nobody serves
    c = gone.client()
    gone.enter(c)
    refused = c.get("/")
    assert refused.status_code == 502 and f"port {PORT}" in refused.text
    none = World(None)
    c = none.client()
    none.enter(c)
    assert c.get("/").status_code == 502 and "not running" in c.get("/").text


def test_websockets_need_the_cookie_and_the_previews_own_origin(upstream_socket):
    w = World(upstream_socket)
    host = w.host()
    c = w.client()
    w.enter(c)
    mine = {
        "Host": host,
        "Cookie": f"{COOKIE_NAME}={c.cookies.get(COOKIE_NAME)}",
        "Origin": f"http://{host}",
    }
    with c.websocket_connect("/ws/a", headers=dict(mine)) as ws:
        ws.send_text("hi")
        assert ws.receive_text() == "echo:hi"
    attempts = (
        {**mine, "Origin": "http://evil.test"},  # a page on another origin
        {k: v for k, v in mine.items() if k != "Origin"},  # no origin at all
        {k: v for k, v in mine.items() if k != "Cookie"},  # no cookie
        {**mine, "Host": w.host(port=3001)},  # a cookie for another port's host
    )
    for headers in attempts:
        with pytest.raises(WebSocketDisconnect) as stop:
            with c.websocket_connect("/ws/a", headers=dict(headers)):
                pass
        assert stop.value.code == 1008


def test_signer_rejects_short_keys_and_links_carry_a_code_for_the_session_and_port():
    with pytest.raises(ValueError):
        PreviewSigner(b"short")
    w = World(None)
    link = w.links.link(w.org, w.session, 4321, w.owner)
    assert link.startswith(f"http://{short_id(w.session)}-4321.{DOMAIN}:8010/__codespy/enter?code=")
    grant = w.signer.read_code(link.split("code=")[1])
    assert (grant.org, grant.session, grant.port, grant.principal) == (
        w.org,
        w.session,
        4321,
        w.owner,
    )
