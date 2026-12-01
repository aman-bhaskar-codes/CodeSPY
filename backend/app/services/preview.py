# ruff: noqa: E501
"""Preview links for a person's dev server (DE-8).

A dev server in a session's container is served on its own origin (``<session>-<port>.<preview domain>``), never on the application's, because it
runs arbitrary HTML and script: it must not share cookies or storage with the app. Access works in two steps, both signed with a key the API
and the preview server share (so they can run as separate processes):

1. The signed-in owner asks the API for a link. The link carries a **one-time code**, valid 60 seconds, bound to the organisation, session, port and
   person. Only the session's owner can ask (the route checks it).
2. The preview origin trades the code (once) for an HttpOnly, SameSite=Lax cookie valid one hour and bound to the same session and port. The application's
   own session cookie is never sent there (another origin), and the preview cookie is never forwarded to the dev server.
"""

import base64
import hashlib
import hmac
import json
import secrets
import time
from collections.abc import Callable
from dataclasses import dataclass
from uuid import UUID

CODE_SECONDS = 60
COOKIE_SECONDS = 3600
COOKIE_NAME = "cs_preview"


@dataclass(frozen=True)
class PreviewGrant:
    org: UUID
    session: UUID
    port: int
    principal: UUID
    expires: float
    jti: str

    @property
    def short(self) -> str:
        """The part of the session id in the host name (the cookie, not this, is what authorises)."""
        return self.session.hex[:12]


def short_id(session: UUID) -> str:
    return session.hex[:12]


class PreviewSigner:
    def __init__(self, key: bytes, now: Callable[[], float] = time.time) -> None:
        if len(key) < 32:
            raise ValueError("the preview key must be at least 32 bytes")
        self._key = key
        self._now = now

    def _sign(
        self, kind: str, org: UUID, session: UUID, port: int, principal: UUID, seconds: int
    ) -> str:
        payload = {
            "k": kind,
            "o": str(org),
            "s": str(session),
            "p": port,
            "u": str(principal),
            "e": self._now() + seconds,
            "j": secrets.token_hex(8),
        }
        body = (
            base64.urlsafe_b64encode(json.dumps(payload, separators=(",", ":")).encode())
            .decode()
            .rstrip("=")
        )
        mac = hmac.new(self._key, f"{kind}.{body}".encode(), hashlib.sha256).hexdigest()
        return f"{body}.{mac}"

    def _read(self, kind: str, token: str) -> PreviewGrant | None:
        try:
            body, mac = token.rsplit(".", 1)
            expected = hmac.new(self._key, f"{kind}.{body}".encode(), hashlib.sha256).hexdigest()
            if not hmac.compare_digest(mac, expected):
                return None
            payload = json.loads(base64.urlsafe_b64decode(body + "=" * (-len(body) % 4)))
            if payload["k"] != kind or float(payload["e"]) < self._now():
                return None
            port = int(payload["p"])
            if not 1 <= port <= 65535:
                return None
            return PreviewGrant(
                UUID(payload["o"]),
                UUID(payload["s"]),
                port,
                UUID(payload["u"]),
                float(payload["e"]),
                str(payload["j"]),
            )
        except (ValueError, KeyError, TypeError):
            return None

    def code(self, org: UUID, session: UUID, port: int, principal: UUID) -> str:
        return self._sign("code", org, session, port, principal, CODE_SECONDS)

    def read_code(self, token: str) -> PreviewGrant | None:
        return self._read("code", token)

    def cookie(self, grant: PreviewGrant) -> str:
        return self._sign(
            "cookie", grant.org, grant.session, grant.port, grant.principal, COOKIE_SECONDS
        )

    def read_cookie(self, token: str) -> PreviewGrant | None:
        return self._read("cookie", token)


class PreviewLinks:
    """What the API hands out: the address on the preview origin that opens a session's port once."""

    def __init__(self, signer: PreviewSigner, base: Callable[[UUID, int], str]) -> None:
        self.signer = signer
        self._base = base

    def link(self, org: UUID, session: UUID, port: int, principal: UUID) -> str:
        code = self.signer.code(org, session, port, principal)
        return f"{self._base(session, port)}/__codespy/enter?code={code}"
