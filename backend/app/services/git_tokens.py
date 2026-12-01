# ruff: noqa: E501
"""The Git token broker (GH-2): what decides whether a dev container may have a token for one repository, and for how long.

One broker serves one session. Git's credential helper in the container asks for a password for ``github.com/<owner>/<repo>``; the broker answers only when

* the request is for the repository this session is bound to (the host and the ``owner/repo`` path match, ignoring case and a trailing ``.git``; any other repository, host or path is refused),
* no kill switch is engaged for the organisation, and
* the session has not asked for more than ``per_hour`` tokens in the last hour.

A token comes from a ``TokenMinter`` (a GitHub App installation token scoped to this one repository), is returned to the helper and nowhere else, and is never logged, audited or kept here.
Git does not say whether a request is a fetch or a push, so a write-capable token is asked for first and GitHub itself refuses it (the minter then falls back to read-only) when the App lacks write permission.
Each answer, token or refusal, is one audit entry with the repository, whether write was asked for, and the expiry; never the token.
"""

import time
from collections import deque
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import datetime
from typing import Protocol

PER_HOUR = 60


@dataclass(frozen=True)
class BoundRepository:
    """The repository a session is bound to, as the import recorded it."""

    full_name: str  # owner/repo
    repository_id: int  # GitHub's numeric id
    installation_id: int
    host: str = "github.com"


@dataclass(frozen=True)
class MintedToken:
    token: str
    expires_at: datetime
    write: bool


class TokenUnavailable(Exception):  # noqa: N818
    """GitHub would not give a token. ``code`` is stable and safe to show; nothing else about the reply is kept."""

    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


class TokenMinter(Protocol):
    async def mint(self, repository: BoundRepository, *, write: bool) -> MintedToken: ...


Audit = Callable[[str, dict[str, object]], Awaitable[None]]


def _normalise(path: str) -> str:
    path = path.strip().strip("/")
    return (path[:-4] if path.endswith(".git") else path).lower()


class GitTokenBroker:
    def __init__(
        self,
        minter: TokenMinter,
        bound: BoundRepository,
        *,
        killed: Callable[[], Awaitable[bool]] | None = None,
        audit: Audit | None = None,
        per_hour: int = PER_HOUR,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._minter, self._bound, self._killed = minter, bound, killed
        self._audit, self._limit, self._clock = audit, per_hour, clock
        self._issued: deque[float] = deque()

    async def _record(self, kind: str, detail: dict[str, object]) -> None:
        if self._audit is not None:
            await self._audit(kind, {"repository": self._bound.full_name, **detail})

    async def handle(self, request: dict[str, str]) -> dict[str, str]:
        """The helper's answer: ``username``, ``password`` and ``expires``, or ``{"error": code}`` (never a reason that helps guess another repository)."""
        if request.get("op") != "get" or request.get("host") != self._bound.host:
            await self._record("git.token_refused", {"reason": "not_this_host"})
            return {"error": "refused"}
        if _normalise(str(request.get("path", ""))) != self._bound.full_name.lower():
            await self._record("git.token_refused", {"reason": "not_this_repository"})
            return {"error": "refused"}
        if self._killed is not None and await self._killed():
            await self._record("git.token_refused", {"reason": "kill_switch"})
            return {"error": "refused"}
        now = self._clock()
        while self._issued and now - self._issued[0] > 3600:
            self._issued.popleft()
        if len(self._issued) >= self._limit:
            await self._record("git.token_refused", {"reason": "rate_limited"})
            return {"error": "rate_limited"}
        self._issued.append(
            now
        )  # counted before the call: a failing minter still costs the session a try
        try:
            minted = await self._minter.mint(self._bound, write=True)
        except TokenUnavailable as unavailable:
            await self._record("git.token_refused", {"reason": unavailable.code})
            return {"error": "unavailable"}
        await self._record(
            "git.token_issued", {"write": minted.write, "expires_at": minted.expires_at.isoformat()}
        )
        return {
            "username": "x-access-token",
            "password": minted.token,
            "expires": minted.expires_at.isoformat(),
        }
