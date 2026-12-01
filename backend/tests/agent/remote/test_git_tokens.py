# ruff: noqa: E501, S603, S105
"""The Git token broker, the GitHub App token minter and the credential helper, without Docker or the network."""

import base64
import json
import os
import socket
import subprocess
import sys
import tempfile
import threading
from datetime import UTC, datetime
from pathlib import Path

import httpx
import pytest
from app.adapters.github.app_tokens import GitHubAppTokenMinter
from app.adapters.sandbox import git_credential_helper
from app.services.git_tokens import BoundRepository, GitTokenBroker, MintedToken, TokenUnavailable
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import padding, rsa
from pydantic import SecretStr

REPO = BoundRepository("Owner/Repo", repository_id=42, installation_id=7)
SECRET = "ghs_SECRETTOKEN0123456789"
EXPIRES = datetime(2030, 1, 1, tzinfo=UTC)


class Minter:
    def __init__(self, fail=None):
        self.calls: list[tuple[BoundRepository, bool]] = []
        self.fail = fail

    async def mint(self, repository, *, write):
        self.calls.append((repository, write))
        if self.fail:
            raise TokenUnavailable(self.fail)
        return MintedToken(SECRET, EXPIRES, write)


def ask(host="github.com", path="Owner/Repo.git", op="get"):
    return {"op": op, "host": host, "path": path}


async def test_the_broker_answers_only_for_its_repository_and_never_audits_the_token():
    minter, trail = Minter(), []

    async def audit(kind, detail):
        trail.append((kind, detail))

    broker = GitTokenBroker(minter, REPO, audit=audit)
    answer = await broker.handle(ask())
    assert answer == {
        "username": "x-access-token",
        "password": SECRET,
        "expires": EXPIRES.isoformat(),
    }
    assert minter.calls == [(REPO, True)]  # a write-capable token is asked for first
    for same in ("owner/repo", "/OWNER/REPO.git", "Owner/Repo"):
        assert "password" in await broker.handle(
            ask(path=same)
        )  # case, a leading slash and .git do not matter
    for other in (
        ask(path="owner/other.git"),
        ask(path="owner/repo/sub"),
        ask(path=""),
        ask(path="evil/Repo"),
        ask(host="gitlab.com"),
        ask(host="github.com.evil.test"),
        ask(op="store"),
        ask(op="erase"),
    ):
        assert await broker.handle(other) == {"error": "refused"}, other
    assert len(minter.calls) == 4  # the refusals never reached the minter
    assert all(
        SECRET not in json.dumps(detail) for _, detail in trail
    )  # the token is in no audit entry
    kinds = [k for k, _ in trail]
    assert kinds.count("git.token_issued") == 4 and kinds.count("git.token_refused") == 8
    assert trail[0][1]["repository"] == "Owner/Repo" and trail[0][1]["write"] is True


async def test_a_kill_switch_stops_new_tokens_and_a_session_may_ask_only_so_often():
    engaged = [False]

    async def killed():
        return engaged[0]

    clock = [1000.0]
    minter = Minter()
    broker = GitTokenBroker(minter, REPO, killed=killed, per_hour=3, clock=lambda: clock[0])
    for _ in range(3):
        assert "password" in await broker.handle(ask())
    assert await broker.handle(ask()) == {"error": "rate_limited"}  # the fourth in the hour
    clock[0] += 3601
    assert "password" in await broker.handle(ask())  # the window moved on
    engaged[0] = True
    assert await broker.handle(ask()) == {"error": "refused"}
    assert len(minter.calls) == 4


async def test_a_failing_minter_gives_the_helper_a_refusal_with_no_detail_and_still_counts_the_try():
    trail = []

    async def audit(kind, detail):
        trail.append((kind, detail))

    broker = GitTokenBroker(Minter(fail="app_not_authorised"), REPO, audit=audit, per_hour=2)
    assert await broker.handle(ask()) == {"error": "unavailable"}
    assert await broker.handle(ask()) == {"error": "unavailable"}
    assert await broker.handle(ask()) == {"error": "rate_limited"}
    assert trail[0] == (
        "git.token_refused",
        {"repository": "Owner/Repo", "reason": "app_not_authorised"},
    )


# -- the minter ---------------------------------------------------------------------------------------


def key_pair():
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    pem = key.private_bytes(
        serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()
    ).decode()
    return key, pem


def unb64(part: str) -> bytes:
    return base64.urlsafe_b64decode(part + "=" * (-len(part) % 4))


async def test_the_minter_signs_a_short_app_jwt_and_asks_for_one_repository_with_least_permissions():
    key, pem = key_pair()
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(201, json={"token": SECRET, "expires_at": "2030-01-01T00:00:00Z"})

    minter = GitHubAppTokenMinter(
        123,
        SecretStr(pem),
        transport=httpx.MockTransport(handler),
        fixture=True,
        clock=lambda: 1_800_000_000.0,
    )
    minted = await minter.mint(REPO, write=True)
    assert minted == MintedToken(SECRET, datetime(2030, 1, 1, tzinfo=UTC), True)
    [request] = seen
    assert (
        str(request.url) == "https://api.github.com/app/installations/7/access_tokens"
        and request.method == "POST"
    )
    assert json.loads(request.content) == {
        "repository_ids": [42],
        "permissions": {"contents": "write", "metadata": "read"},
    }
    header, claims, signature = request.headers["authorization"].removeprefix("Bearer ").split(".")
    assert json.loads(unb64(header)) == {"alg": "RS256", "typ": "JWT"}
    payload = json.loads(unb64(claims))
    assert (
        payload["iss"] == "123"
        and payload["exp"] - payload["iat"] <= 600
        and payload["iat"] < 1_800_000_000
    )  # at most ten minutes, backdated
    key.public_key().verify(
        unb64(signature), f"{header}.{claims}".encode(), padding.PKCS1v15(), hashes.SHA256()
    )  # signed by the App key


async def test_a_write_token_that_github_refuses_falls_back_to_read_only_and_every_failure_is_a_code():
    _, pem = key_pair()
    permissions = []

    def refuse_write(request: httpx.Request) -> httpx.Response:
        asked = json.loads(request.content)["permissions"]["contents"]
        permissions.append(asked)
        if asked == "write":
            return httpx.Response(
                422,
                json={"message": "The permissions requested are not granted to this installation."},
            )
        return httpx.Response(201, json={"token": SECRET, "expires_at": "2030-01-01T00:00:00Z"})

    minter = GitHubAppTokenMinter(
        1, SecretStr(pem), transport=httpx.MockTransport(refuse_write), fixture=True
    )
    minted = await minter.mint(REPO, write=True)
    assert permissions == ["write", "read"] and minted.write is False

    for status, code in (
        (401, "app_not_authorised"),
        (403, "app_not_authorised"),
        (404, "installation_not_found"),
        (500, "github_refused"),
        (201, "github_reply_unusable"),
    ):
        body = {"token": 5} if status == 201 else {"message": f"secret detail {SECRET}"}
        failing = GitHubAppTokenMinter(
            1,
            SecretStr(pem),
            transport=httpx.MockTransport(lambda r, s=status, b=body: httpx.Response(s, json=b)),
            fixture=True,
        )
        with pytest.raises(TokenUnavailable) as failure:
            await failing.mint(REPO, write=False)
        assert failure.value.code == code and SECRET not in str(
            failure.value
        )  # nothing of GitHub's reply is kept

    def unreachable(request):
        raise httpx.ConnectError("down")

    with pytest.raises(TokenUnavailable) as down:
        await GitHubAppTokenMinter(
            1, SecretStr(pem), transport=httpx.MockTransport(unreachable), fixture=True
        ).mint(REPO, write=False)
    assert down.value.code == "github_unreachable"


def test_the_minter_refuses_a_missing_or_wrong_key_and_an_unexplained_transport():
    _, pem = key_pair()
    with pytest.raises(ValueError):
        GitHubAppTokenMinter(0, SecretStr(pem))
    with pytest.raises(ValueError):
        GitHubAppTokenMinter(1, SecretStr(""))
    with pytest.raises(ValueError):
        GitHubAppTokenMinter(
            1, SecretStr(pem), transport=httpx.MockTransport(lambda r: httpx.Response(200))
        )  # not flagged as a fixture


# -- the credential helper ---------------------------------------------------------------------------


class Relay:
    """A stand-in for the relay: a Unix socket that answers each request line with a fixed reply."""

    def __init__(self, reply):
        self.path = tempfile.mkdtemp(prefix="cr") + "/s.sock"
        self.reply = reply
        self.requests: list[dict] = []
        self.server = socket.socket(socket.AF_UNIX)
        self.server.bind(self.path)
        self.server.listen(4)
        threading.Thread(target=self.loop, daemon=True).start()

    def loop(self):
        while True:
            try:
                conn, _ = self.server.accept()
            except OSError:
                return
            with conn:
                data = b""
                while not data.endswith(b"\n"):
                    data += conn.recv(4096)
                self.requests.append(json.loads(data))
                conn.sendall((json.dumps(self.reply) + "\n").encode())

    def close(self):
        self.server.close()


def run_helper(operation, stdin, relay_path):
    return subprocess.run(
        [sys.executable, git_credential_helper.__file__, operation],
        input=stdin,
        capture_output=True,
        text=True,
        timeout=20,
        env={**os.environ, "CODESPY_CRED_SOCKET": relay_path},
    )


def test_the_helper_speaks_gits_protocol_and_forwards_only_https_github_requests():
    relay = Relay({"username": "x-access-token", "password": SECRET})
    try:
        got = run_helper(
            "get", "protocol=https\nhost=github.com\npath=Owner/Repo.git\n\n", relay.path
        )
        assert got.returncode == 0 and got.stdout == f"username=x-access-token\npassword={SECRET}\n"
        assert relay.requests == [{"op": "get", "host": "github.com", "path": "Owner/Repo.git"}]
        for stdin in (
            "protocol=http\nhost=github.com\n\n",
            "protocol=https\nhost=gitlab.com\n\n",
            "protocol=ssh\nhost=github.com\n\n",
        ):
            other = run_helper("get", stdin, relay.path)
            assert (
                other.returncode == 0 and other.stdout == ""
            )  # not ours: nothing printed, nothing asked
        assert len(relay.requests) == 1
        for noop in ("store", "erase"):
            done = run_helper(
                noop,
                f"protocol=https\nhost=github.com\nusername=x\npassword={SECRET}\n\n",
                relay.path,
            )
            assert (
                done.returncode == 0 and done.stdout == "" and len(relay.requests) == 1
            )  # nothing is remembered or forwarded
    finally:
        relay.close()


def test_a_refusal_or_no_relay_gives_git_nothing_to_use():
    relay = Relay({"error": "refused"})
    try:
        refused = run_helper("get", "protocol=https\nhost=github.com\npath=a/b\n\n", relay.path)
        assert refused.returncode == 1 and "password" not in refused.stdout
    finally:
        relay.close()
    nobody = run_helper(
        "get",
        "protocol=https\nhost=github.com\npath=a/b\n\n",
        str(Path(tempfile.mkdtemp()) / "none.sock"),
    )
    assert nobody.returncode == 1 and nobody.stdout == ""
