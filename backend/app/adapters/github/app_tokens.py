# ruff: noqa: E501
"""GitHub App installation tokens (GH-2): what the token broker asks for when a dev container needs to talk to one repository.

The App proves who it is with a short-lived JWT signed with its private key (RS256, valid at most 10 minutes), then asks GitHub for an installation access
token limited to one repository and to the permissions Git needs: ``contents`` read, or read and write, plus ``metadata`` read. A write token that GitHub
refuses (the App was not granted write, or the repository does not allow it) falls back to a read-only one. The private key is an owner-managed secret: it is
read once from an explicit setting, never logged, never in an error, and the token is returned to the caller and not kept. Every failure becomes a stable code
and nothing of GitHub's reply. Traffic goes through the pinned transport that reaches ``api.github.com`` only.
"""

import base64
import json
import time
from collections.abc import Callable
from datetime import UTC, datetime

import httpx
from app.adapters.github.transport import FixedGitHubTransport
from app.services.git_tokens import BoundRepository, MintedToken, TokenUnavailable
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import padding, rsa
from pydantic import SecretStr

API = "https://api.github.com"
JWT_SECONDS = 540  # GitHub allows ten minutes; a little less leaves room for clock differences
BACKDATE = 30  # issued slightly in the past, as GitHub advises, for the same reason


def _b64(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode()


def app_jwt(app_id: int, key: rsa.RSAPrivateKey, now: float) -> str:
    header = _b64(json.dumps({"alg": "RS256", "typ": "JWT"}, separators=(",", ":")).encode())
    claims = _b64(
        json.dumps(
            {"iat": int(now) - BACKDATE, "exp": int(now) + JWT_SECONDS, "iss": str(app_id)},
            separators=(",", ":"),
        ).encode()
    )
    signature = key.sign(f"{header}.{claims}".encode(), padding.PKCS1v15(), hashes.SHA256())
    return f"{header}.{claims}.{_b64(signature)}"


class GitHubAppTokenMinter:
    def __init__(
        self,
        app_id: int,
        private_key_pem: SecretStr,
        *,
        transport: httpx.AsyncBaseTransport | None = None,
        fixture: bool = False,
        clock: Callable[[], float] = time.time,
    ) -> None:
        if app_id <= 0 or not private_key_pem.get_secret_value():
            raise ValueError("the App id and private key are explicit settings")
        loaded = serialization.load_pem_private_key(
            private_key_pem.get_secret_value().encode(), password=None
        )
        if not isinstance(loaded, rsa.RSAPrivateKey):
            raise ValueError("the App key must be an RSA private key")
        if transport is not None and not (fixture and isinstance(transport, httpx.MockTransport)):
            raise ValueError("only an explicit fixture may override the pinned transport")
        self._app_id, self._key, self._clock = app_id, loaded, clock
        self._transport = transport or FixedGitHubTransport({"api.github.com"})

    async def _request(
        self, repository: BoundRepository, permissions: dict[str, str]
    ) -> httpx.Response:
        token = app_jwt(self._app_id, self._key, self._clock())
        async with httpx.AsyncClient(
            transport=self._transport,
            trust_env=False,
            follow_redirects=False,
            timeout=httpx.Timeout(15, connect=5),
        ) as client:
            return await client.post(
                f"{API}/app/installations/{repository.installation_id}/access_tokens",
                headers={
                    "Authorization": f"Bearer {token}",
                    "Accept": "application/vnd.github+json",
                    "X-GitHub-Api-Version": "2022-11-28",
                },
                json={"repository_ids": [repository.repository_id], "permissions": permissions},
            )

    async def mint(self, repository: BoundRepository, *, write: bool) -> MintedToken:
        asked = write
        try:
            response = await self._request(
                repository, {"contents": "write" if write else "read", "metadata": "read"}
            )
            if (
                write and response.status_code == 422
            ):  # write not allowed for this installation: read-only is still useful
                asked = False
                response = await self._request(repository, {"contents": "read", "metadata": "read"})
        except (httpx.HTTPError, ValueError):
            raise TokenUnavailable("github_unreachable") from None
        if response.status_code in (401, 403):
            raise TokenUnavailable("app_not_authorised")
        if response.status_code == 404:
            raise TokenUnavailable("installation_not_found")
        if response.status_code != 201:
            raise TokenUnavailable("github_refused")
        try:
            body = response.json()
            token = body["token"]
            expires = datetime.fromisoformat(
                str(body["expires_at"]).replace("Z", "+00:00")
            ).astimezone(UTC)
        except (ValueError, KeyError, TypeError):
            raise TokenUnavailable("github_reply_unusable") from None
        if not isinstance(token, str) or not token or len(token) > 4096:
            raise TokenUnavailable("github_reply_unusable")
        return MintedToken(token, expires, asked)
