"""The session gateway against a real upstream server (HTTP and WebSocket), no database."""
# ruff: noqa: SIM117, E501

import socket
import tempfile
import threading
import time
from uuid import uuid4

import httpx
import pytest
import uvicorn
from app.api.remote_gateway import register_remote_gateway
from app.domain.scope import OrgRole, TenantContext
from app.ports.remote import RemoteTarget
from fastapi import FastAPI, HTTPException, Request, WebSocket
from fastapi.responses import JSONResponse, RedirectResponse
from starlette.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

TOKEN = "t0ken-SECRET-value"  # noqa: S105
STAND_IN = ("codespy-gateway-" * 2)[: len(TOKEN)]  # what the browser sees in the token's place
ORIGIN = "http://app.test"
V = "stable-0123abc"


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def _upstream() -> FastAPI:
    app = FastAPI()

    @app.get("/" + V + "/echo")
    async def echo(request: Request) -> JSONResponse:
        response = JSONResponse(
            {"tkn": request.query_params.getlist("tkn"), "headers": dict(request.headers)}
        )
        response.set_cookie("vscode-tkn", TOKEN)
        return response

    @app.get("/vscode-remote-resource")
    async def resource(request: Request) -> JSONResponse:
        assert request.query_params.getlist("tkn") == [TOKEN]
        return JSONResponse(
            {"path": request.query_params["path"]},
            headers={"Content-Security-Policy": "default-src 'none'; sandbox"},
        )

    @app.post("/" + V + "/post")
    async def post(request: Request) -> dict[str, int]:
        return {"bytes": len(await request.body())}

    @app.get("/" + V + "/redirect")
    async def redirect() -> RedirectResponse:
        return RedirectResponse(f"/{V}/next?tkn={TOKEN}&x=1")

    @app.websocket("/" + V + "/leak")
    async def leak(ws: WebSocket) -> None:
        await ws.accept()
        await ws.send_text('{"pid":10,"connectionToken":"' + TOKEN + '"}')
        await ws.send_bytes(b"\x01\x02" + TOKEN.encode() + b"\x03")
        echoed = await ws.receive()
        await ws.send_text(
            "server-saw-real" if TOKEN in (echoed.get("text") or "") else "server-saw-other"
        )
        await ws.close()

    @app.websocket("/" + V + "/auth")
    async def auth(ws: WebSocket) -> None:
        await ws.accept()
        first = await ws.receive()
        await ws.send_text("saw:" + (first.get("text") or first["bytes"].decode()))
        await ws.close()

    @app.websocket("/" + V + "/sock")
    async def sock(ws: WebSocket) -> None:
        if ws.query_params.get("tkn") != TOKEN:
            await ws.close(code=1008)
            return
        await ws.accept()
        try:
            while True:
                message = await ws.receive()
                if message["type"] == "websocket.disconnect":
                    return
                if message.get("bytes") is not None:
                    await ws.send_bytes(message["bytes"][::-1])
                else:
                    await ws.send_text("echo:" + message["text"])
        except Exception:
            return

    return app


@pytest.fixture(scope="module")
def upstream_port():
    port = _free_port()
    server = uvicorn.Server(uvicorn.Config(_upstream(), port=port, log_level="error"))
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    for _ in range(100):
        if server.started:
            break
        time.sleep(0.05)
    yield port
    server.should_exit = True
    thread.join(5)


class Targets:
    def __init__(self, port):
        self.port = port
        self.up = True

    async def resolve(self, ctx, session_id):
        return RemoteTarget("127.0.0.1", self.port, TOKEN) if self.up else None


def _gateway(port, *, role=OrgRole.MEMBER, signed_in=True, **kw):
    app = FastAPI()
    sessions: dict = {}

    async def resource_context(request, table, session_id, *, write=False):
        if not signed_in:
            raise HTTPException(401)
        return TenantContext(org_id=uuid4(), principal_id=uuid4(), role=role)

    targets = Targets(port)
    register_remote_gateway(app, targets, resource_context=resource_context, origin=ORIGIN, **kw)
    return app, targets, sessions


def _url(sid, path="echo", version=V):
    return f"/api/v1/agent-sessions/{sid}/remote/{version}/{path}"


def test_http_adds_the_token_and_drops_what_identifies_the_person(upstream_port):
    app, _, _ = _gateway(upstream_port)
    client = TestClient(app)
    sid = uuid4()
    r = client.get(
        _url(sid) + "?tkn=browser-chosen&a=1",
        headers={
            "Cookie": "codespy_session=secret",
            "Authorization": "Bearer abc",
            "X-CSRF-Token": "c",
        },
    )
    assert r.status_code == 200
    body = r.json()
    assert body["tkn"] == [TOKEN]  # the browser's own tkn was replaced
    seen = {k.lower() for k in body["headers"]}
    assert not {"cookie", "authorization", "x-csrf-token"} & seen
    assert "set-cookie" not in {k.lower() for k in r.headers}
    assert TOKEN not in r.headers.get("location", "") and TOKEN not in str(dict(r.headers))


def test_remote_resources_use_the_servers_unversioned_handler(upstream_port):
    app, _, _ = _gateway(upstream_port)
    response = TestClient(app).get(
        _url(uuid4(), "vscode-remote-resource"),
        params={"path": "/extensions/a & b/icon.png", "tkn": "browser-chosen"},
    )
    assert response.status_code == 200
    assert response.json() == {"path": "/extensions/a & b/icon.png"}
    assert response.headers["Content-Security-Policy"] == "default-src 'none'; sandbox"


def test_a_redirect_does_not_carry_the_token_to_the_browser(upstream_port):
    app, _, _ = _gateway(upstream_port)
    r = TestClient(app).get(_url(uuid4(), "redirect"), follow_redirects=False)
    assert r.status_code in (302, 307)
    assert "tkn" not in r.headers["location"] and "x=1" in r.headers["location"]


def test_a_post_needs_this_applications_origin(upstream_port):
    app, _, _ = _gateway(upstream_port)
    client = TestClient(app)
    assert client.post(_url(uuid4(), "post"), content=b"x").status_code == 403
    assert (
        client.post(
            _url(uuid4(), "post"), content=b"x", headers={"Origin": "http://evil.test"}
        ).status_code
        == 403
    )
    ok = client.post(_url(uuid4(), "post"), content=b"abc", headers={"Origin": ORIGIN})
    assert ok.status_code == 200 and ok.json() == {"bytes": 3}


def test_not_signed_in_wrong_role_unready_and_bad_version_are_refused(upstream_port):
    sid = uuid4()
    anon, _, _ = _gateway(upstream_port, signed_in=False)
    assert TestClient(anon).get(_url(sid)).status_code == 404
    viewer, _, _ = _gateway(upstream_port, role=OrgRole.VIEWER)
    assert TestClient(viewer).get(_url(sid)).status_code == 404  # no agent_terminal capability
    app, targets, _ = _gateway(upstream_port)
    client = TestClient(app)
    assert client.get(_url(sid, version="..%2f")).status_code in (404, 422)
    assert client.get(_url(sid, version="NOPE")).status_code == 404
    targets.up = False
    refused = client.get(_url(sid))
    assert refused.status_code == 409 and refused.json()["code"] == "dev_environment_unavailable"


def test_an_unreachable_server_is_a_502_without_details():
    app, _, _ = _gateway(_free_port())
    r = TestClient(app).get(_url(uuid4()))
    assert r.status_code == 502 and r.json() == {"code": "dev_environment_unreachable"}


def test_websocket_frames_pass_both_ways_and_the_token_is_added(upstream_port):
    app, _, _ = _gateway(upstream_port)
    client = TestClient(app)
    with client.websocket_connect(_url(uuid4(), "sock"), headers={"Origin": ORIGIN}) as ws:
        ws.send_text("hi")
        assert ws.receive_text() == "echo:hi"
        ws.send_bytes(b"abc")
        assert ws.receive_bytes() == b"cba"


def test_websocket_from_another_origin_or_without_a_session_is_refused(upstream_port):
    app, targets, _ = _gateway(upstream_port)
    client = TestClient(app)
    for headers in ({"Origin": "http://evil.test"}, {}):
        with pytest.raises(WebSocketDisconnect) as stop:
            with client.websocket_connect(_url(uuid4(), "sock"), headers=headers):
                pass
        assert stop.value.code == 1008
    targets.up = False
    with pytest.raises(WebSocketDisconnect) as stop:
        with client.websocket_connect(_url(uuid4(), "sock"), headers={"Origin": ORIGIN}):
            pass
    assert stop.value.code == 4409
    anon, _, _ = _gateway(upstream_port, signed_in=False)
    with pytest.raises(WebSocketDisconnect) as stop:
        with TestClient(anon).websocket_connect(_url(uuid4(), "sock"), headers={"Origin": ORIGIN}):
            pass
    assert stop.value.code == 1008


def test_a_session_may_hold_only_so_many_sockets_and_the_count_is_released(upstream_port):
    app, _, _ = _gateway(upstream_port, max_sockets=2)
    client = TestClient(app)
    sid = uuid4()
    url = _url(sid, "sock")
    with client.websocket_connect(url, headers={"Origin": ORIGIN}) as a:
        with client.websocket_connect(url, headers={"Origin": ORIGIN}) as b:
            with pytest.raises(WebSocketDisconnect) as stop:
                with client.websocket_connect(url, headers={"Origin": ORIGIN}):
                    pass
            assert stop.value.code == 4429
            b.send_text("x")
            assert b.receive_text() == "echo:x"
        a.send_text("y")
        assert a.receive_text() == "echo:y"
    time.sleep(0.3)
    with client.websocket_connect(url, headers={"Origin": ORIGIN}) as again:  # the slots came back
        again.send_text("z")
        assert again.receive_text() == "echo:z"


def test_an_idle_socket_is_closed(upstream_port):
    app, _, _ = _gateway(upstream_port, idle_s=0.5)
    client = TestClient(app)
    with client.websocket_connect(_url(uuid4(), "sock"), headers={"Origin": ORIGIN}) as ws:
        with pytest.raises(WebSocketDisconnect):
            ws.receive_text()  # nothing is sent, the gateway closes after the idle time


def test_a_large_post_is_refused(upstream_port):
    app, _, _ = _gateway(upstream_port)
    r = TestClient(app).post(
        _url(uuid4(), "post"), content=b"0" * (8 * 1024 * 1024 + 1), headers={"Origin": ORIGIN}
    )
    assert r.status_code == 413


_ = httpx  # the gateway's client type


def test_a_server_on_a_unix_socket_is_reached_the_same_way():
    sock = tempfile.mkdtemp(prefix="gw") + "/s.sock"  # a short path: socket paths are limited
    server = uvicorn.Server(uvicorn.Config(_upstream(), uds=sock, log_level="error"))
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    for _ in range(100):
        if server.started:
            break
        time.sleep(0.05)
    try:
        app = FastAPI()

        class UdsTargets:
            async def resolve(self, ctx, session_id):
                return RemoteTarget(token=TOKEN, uds=sock)

        async def resource_context(request, table, session_id, *, write=False):
            return TenantContext(org_id=uuid4(), principal_id=uuid4(), role=OrgRole.MEMBER)

        register_remote_gateway(app, UdsTargets(), resource_context=resource_context, origin=ORIGIN)
        client = TestClient(app)
        r = client.get(_url(uuid4()))
        assert r.status_code == 200 and r.json()["tkn"] == [TOKEN]
        with client.websocket_connect(_url(uuid4(), "sock"), headers={"Origin": ORIGIN}) as ws:
            ws.send_text("hi")
            assert ws.receive_text() == "echo:hi"
    finally:
        server.should_exit = True
        thread.join(5)


def test_the_placeholder_token_in_the_first_frame_is_replaced_by_the_real_one(upstream_port):
    app, _, _ = _gateway(upstream_port)
    client = TestClient(app)
    for send in ("send_text", "send_bytes"):
        with client.websocket_connect(_url(uuid4(), "auth"), headers={"Origin": ORIGIN}) as ws:
            frame = '{"type":"auth","auth":"placeholder","datetime":1}'
            getattr(ws, send)(frame if send == "send_text" else frame.encode())
            seen = ws.receive_text()
        assert (
            STAND_IN in seen
            and TOKEN not in seen
            and "placeholder" not in seen
            and '"datetime":1' in seen
        )
    # a first frame that is not an auth message passes through unchanged
    with client.websocket_connect(_url(uuid4(), "auth"), headers={"Origin": ORIGIN}) as ws:
        ws.send_text("hello")
        assert ws.receive_text() == "saw:hello"


def test_the_framed_auth_message_the_workbench_sends_is_rewritten_with_a_correct_length(
    upstream_port,
):
    app, _, _ = _gateway(upstream_port)
    client = TestClient(app)
    body = b'{"type":"auth","auth":"placeholder","datetime":1}'
    framed = (
        b"\x02"
        + (7).to_bytes(4, "big")
        + (0).to_bytes(4, "big")
        + len(body).to_bytes(4, "big")
        + body
    )
    with client.websocket_connect(_url(uuid4(), "auth"), headers={"Origin": ORIGIN}) as ws:
        ws.send_bytes(framed)
        seen = ws.receive_text()
    # the upstream test server echoes the frame as text; it decodes (latin-1 safe) to the rewritten bytes
    assert STAND_IN in seen and TOKEN not in seen and "placeholder" not in seen


def test_the_status_says_whether_a_dev_environment_is_ready_without_revealing_why(upstream_port):
    app, targets, _ = _gateway(upstream_port)
    client = TestClient(app)
    url = f"/api/v1/agent-sessions/{uuid4()}/remote-status"
    assert client.get(url).json() == {"state": "ready"}
    targets.up = False
    assert client.get(url).json() == {"state": "unavailable"}
    anon, _, _ = _gateway(upstream_port, signed_in=False)
    assert TestClient(anon).get(url).json() == {"state": "unavailable"}
    viewer, _, _ = _gateway(upstream_port, role=OrgRole.VIEWER)
    assert TestClient(viewer).get(url).json() == {"state": "unavailable"}


def test_a_connection_is_audited_when_it_opens_and_when_it_closes_and_a_failing_audit_changes_nothing(
    upstream_port,
):
    events: list = []

    async def record(kind, ctx, session_id, subject, detail):
        events.append((kind, subject, dict(detail)))
        if kind == "remote.disconnected" and events and events[0][0] == "boom":
            raise RuntimeError("never reached")

    app = FastAPI()

    async def resource_context(request, table, session_id, *, write=False):
        return TenantContext(org_id=uuid4(), principal_id=uuid4(), role=OrgRole.MEMBER)

    register_remote_gateway(
        app, Targets(upstream_port), resource_context=resource_context, origin=ORIGIN, audit=record
    )
    client = TestClient(app)
    with client.websocket_connect(_url(uuid4(), "sock"), headers={"Origin": ORIGIN}) as ws:
        ws.send_text("x")
        assert ws.receive_text() == "echo:x"
    time.sleep(0.3)
    assert [e[0] for e in events] == ["remote.connected", "remote.disconnected"]
    assert events[0][1] == events[1][1] and "seconds" in events[1][2]

    async def failing(kind, ctx, session_id, subject, detail):
        raise RuntimeError("audit store down")

    app2 = FastAPI()
    register_remote_gateway(
        app2,
        Targets(upstream_port),
        resource_context=resource_context,
        origin=ORIGIN,
        audit=failing,
    )
    with TestClient(app2).websocket_connect(
        _url(uuid4(), "sock"), headers={"Origin": ORIGIN}
    ) as ws:
        ws.send_text("y")
        assert ws.receive_text() == "echo:y"


def test_the_servers_own_token_never_reaches_the_browser_and_a_stand_in_comes_back_as_the_real_one(
    upstream_port,
):
    app, _, _ = _gateway(upstream_port)
    client = TestClient(app)
    with client.websocket_connect(_url(uuid4(), "leak"), headers={"Origin": ORIGIN}) as ws:
        text = ws.receive_text()
        binary = ws.receive_bytes()
        assert TOKEN not in text and TOKEN.encode() not in binary
        assert len(text) == len('{"pid":10,"connectionToken":""}') + len(
            TOKEN
        )  # same length, framing intact
        assert (
            binary.startswith(b"\x01\x02")
            and binary.endswith(b"\x03")
            and len(binary) == 2 + len(TOKEN) + 1
        )
        stand_in = text.split('"connectionToken":"')[1].rstrip('"}')
        ws.send_text("hello " + stand_in)  # the browser echoes what it was given
        assert ws.receive_text() == "server-saw-real"
