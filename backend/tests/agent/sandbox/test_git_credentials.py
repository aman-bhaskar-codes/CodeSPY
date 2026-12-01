# ruff: noqa: E501, S105, RUF059
"""The credential relay on real containers (GH-2): git in the container gets a token for its one repository from the host's broker, and the token is never left behind.
Opt in with CODESPY_SANDBOX_IMAGE set to the universal dev image (it needs git and python3)."""

from datetime import UTC, datetime
from uuid import uuid4

import pytest
from app.adapters.sandbox.devcontainer import DevContainerSandbox
from app.contracts.workspace import ExecRequestV1, SandboxSpecV1
from app.services.git_tokens import BoundRepository, GitTokenBroker, MintedToken

from tests.agent.sandbox.docker_support import IMAGE, Harness, requires_docker

pytestmark = [pytest.mark.sandbox, requires_docker]

SECRET = "ghs_SECRETTOKEN0123456789"
REPO = BoundRepository("Owner/Repo", repository_id=42, installation_id=7)
FILL = "printf 'protocol=https\\nhost=github.com\\npath=%s\\n\\n' {path} | git credential fill 2>&1"


class Minter:
    def __init__(self):
        self.calls = 0

    async def mint(self, repository, *, write):
        self.calls += 1
        return MintedToken(SECRET, datetime(2030, 1, 1, tzinfo=UTC), write)


async def run(sandbox, handle, command):
    out = ""
    async for chunk in sandbox.exec(
        handle, ExecRequestV1(argv=("sh", "-c", command), timeout_s=60)
    ):
        if chunk.kind != "exit":
            out += chunk.text or ""
    return out.strip()


async def open_session(handler_for):
    harness = Harness({}, cls=DevContainerSandbox, git_credentials=handler_for)
    spec = SandboxSpecV1(org_id=uuid4(), session_id=uuid4(), image=IMAGE)
    handle = await harness.sandbox.acquire(spec)
    return harness, spec, handle


async def test_git_in_the_container_gets_a_token_for_its_repository_only_and_nothing_is_left_behind():
    minter, audit = Minter(), []

    async def record(kind, detail):
        audit.append((kind, detail))

    broker = GitTokenBroker(minter, REPO, audit=record, per_hour=3)
    harness, spec, handle = await open_session(lambda s: broker.handle)
    try:
        asked = await run(harness.sandbox, handle, FILL.format(path="Owner/Repo.git"))
        assert f"password={SECRET}" in asked and "username=x-access-token" in asked
        # another repository, another host: git is given nothing and, with prompts off, gives up
        other = await run(harness.sandbox, handle, FILL.format(path="owner/other.git"))
        assert SECRET not in other and "password=" not in other
        assert minter.calls == 1  # the refusal never reached GitHub
        # the token is nowhere in the container once the answer is out: not in a file, not in any process's environment or command line
        scan = await run(
            harness.sandbox,
            handle,
            "grep -rIl 'ghs_SECRETTOKE[N]0123456789' /workspace /tmp /home /opt 2>/dev/null; "
            "grep -al 'ghs_SECRETTOKE[N]0123456789' /proc/[0-9]*/environ /proc/[0-9]*/cmdline 2>/dev/null; echo scanned",
        )
        assert scan == "scanned", scan
        env = await run(
            harness.sandbox, handle, "env | grep -i -c 'ghs_\\|token\\|password' || true"
        )
        assert env.splitlines()[-1] in (
            "0",
            "1",
        )  # at most GIT_TERMINAL_PROMPT-like names, never a value
        assert "ghs_" not in await run(harness.sandbox, handle, "env")
        # the rate limit holds through the real path
        for _ in range(2):
            await run(harness.sandbox, handle, FILL.format(path="owner/repo"))
        blocked = await run(harness.sandbox, handle, FILL.format(path="owner/repo"))
        assert "password=" not in blocked and SECRET not in blocked
        kinds = [k for k, _ in audit]
        assert kinds.count("git.token_issued") == 3 and "git.token_refused" in kinds
        assert SECRET not in str(audit)
    finally:
        await harness.sandbox.release(handle)
        await harness.close()
    assert harness.sandbox._relays == {}  # the relay is stopped with the session


async def test_a_broker_that_fails_gives_git_a_refusal_not_a_token_and_no_session_means_no_helper():
    async def broken(request):
        raise RuntimeError(f"boom {SECRET}")

    harness, spec, handle = await open_session(lambda s: broken)
    try:
        failed = await run(harness.sandbox, handle, FILL.format(path="owner/repo"))
        assert SECRET not in failed and "password=" not in failed
    finally:
        await harness.sandbox.release(handle)
        await harness.close()
    harness, spec, handle = await open_session(lambda s: None)  # a session with no bound repository
    try:
        none = await run(harness.sandbox, handle, FILL.format(path="owner/repo"))
        assert "password=" not in none
    finally:
        await harness.sandbox.release(handle)
        await harness.close()
