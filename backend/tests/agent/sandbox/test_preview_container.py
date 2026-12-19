# ruff: noqa: E501
"""A dev server inside a real dev container, reached through the preview server (opt in with CODESPY_SANDBOX_IMAGE)."""

import asyncio
from uuid import uuid4

import httpx
import pytest
from app.adapters.sandbox.devcontainer import DevContainerSandbox
from app.api.preview_app import create_preview_app
from app.contracts.workspace import ExecRequestV1, SandboxSpecV1
from app.services.preview import COOKIE_NAME, PreviewSigner, short_id

from tests.agent.sandbox.docker_support import IMAGE, Harness, requires_docker

pytestmark = [pytest.mark.sandbox, requires_docker]
DOMAIN = "localhost"


async def run(sandbox, handle, command):
    out = ""
    async for chunk in sandbox.exec(
        handle, ExecRequestV1(argv=("sh", "-c", command), timeout_s=30)
    ):
        out += chunk.text or "" if chunk.kind != "exit" else ""
    return out


class Targets:
    def __init__(self, sandbox):
        self.sandbox = sandbox

    async def port_target(self, org, session, port):
        return await self.sandbox.port_target(org, session, port)


async def test_a_dev_server_in_the_container_is_previewed_behind_the_one_time_link_and_a_closed_port_says_so():
    harness = Harness({}, cls=DevContainerSandbox)
    spec = SandboxSpecV1(org_id=uuid4(), session_id=uuid4(), image=IMAGE)
    owner = uuid4()
    try:
        handle = await harness.sandbox.acquire(spec)
        await run(
            harness.sandbox,
            handle,
            "echo '<h1>hello from the container</h1>' > index.html; nohup python3 -m http.server 3000 --bind 127.0.0.1 >/dev/null 2>&1 &",
        )
        await asyncio.sleep(1.5)
        signer = PreviewSigner(bytes(range(32)))
        app = create_preview_app(signer, Targets(harness.sandbox), domain=DOMAIN)

        def host(port):
            return f"{short_id(spec.session_id)}-{port}.{DOMAIN}"

        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url=f"http://{host(3000)}"
        ) as client:
            assert (await client.get("/")).status_code == 401
            entered = await client.get(
                "/__codespy/enter",
                params={"code": signer.code(spec.org_id, spec.session_id, 3000, owner)},
            )
            assert entered.status_code == 303
            page = await client.get("/")
            assert page.status_code == 200 and "hello from the container" in page.text
            assert page.headers["cross-origin-resource-policy"] == "same-origin"
            missing = await client.get("/nope.html")
            assert missing.status_code == 404  # the dev server's own answer passes through
            cookie = client.cookies.get(COOKIE_NAME)

        # nothing listens on 3001: a page that says so, not a hang or a stack trace
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url=f"http://{host(3001)}"
        ) as client:
            await client.get(
                "/__codespy/enter",
                params={"code": signer.code(spec.org_id, spec.session_id, 3001, owner)},
            )
            closed = await client.get("/")
            assert closed.status_code == 502 and "port 3001" in closed.text

        # the cookie for 3000 does not open 3001, and a port below 1024 is never reachable
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app),
            base_url=f"http://{host(3001)}",
            cookies={COOKIE_NAME: cookie},
        ) as client:
            assert (await client.get("/")).status_code == 401
        assert await harness.sandbox.port_target(spec.org_id, spec.session_id, 22) is None
        assert (
            await harness.sandbox.port_target(spec.org_id, uuid4(), 3000) is None
        )  # another session has no such container

        await harness.sandbox.release(handle)
        assert await harness.sandbox.port_target(spec.org_id, spec.session_id, 3000) is None
    finally:
        await harness.close()


async def test_isolated_chromium_renders_preview_without_running_page_scripts():
    import os

    from app.adapters.sandbox.preview_browser import DockerPreviewRenderer

    browser_image = os.environ.get("CODESPY_PREVIEW_BROWSER_TEST_IMAGE")
    if not browser_image:
        pytest.skip("set CODESPY_PREVIEW_BROWSER_TEST_IMAGE to the built preview browser image")
    html = (
        b"<h1>Expected content</h1>"
        b"<script>document.querySelector('h1').textContent = 'changed by script'</script>"
        b'<iframe src="http://127.0.0.1:3000/forbidden"></iframe>'
    )
    async with asyncio.timeout(20):
        result = await DockerPreviewRenderer(browser_image).render(html)
    assert b"<h1>Expected content</h1>" in result
    assert b"<h1>changed by script</h1>" not in result
