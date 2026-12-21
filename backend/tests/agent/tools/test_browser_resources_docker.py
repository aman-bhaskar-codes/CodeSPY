"""The real browser image renders a page with its linked files, and only those files.

Skipped without Docker or the built ``codespy-preview-actions:local`` image
(``scripts/build_preview_actions_image.sh``). The container has no network.
"""

import shutil
import subprocess
from pathlib import Path

import pytest
from app.adapters.sandbox.browser_actions import DockerBrowserActions
from app.services.agent.tools.browser_actions import BrowserAction
from app.services.agent.tools.preview_assets import Resource

IMAGE = "codespy-preview-actions:local"
SECCOMP = Path(__file__).resolve().parents[4] / "docker/preview-actions/seccomp.json"


def image_ready() -> bool:
    if shutil.which("docker") is None:
        return False
    done = subprocess.run(  # noqa: S603
        ["docker", "image", "inspect", IMAGE],  # noqa: S607
        capture_output=True,
        check=False,
        timeout=20,
    )
    return done.returncode == 0


pytestmark = pytest.mark.skipif(not image_ready(), reason="needs Docker and the built image")

PAGE = (
    b"<!doctype html><title>t</title>"
    b"<style>.late{display:none}</style>"
    b'<link rel="stylesheet" href="/site.css">'
    b'<button class="late">Go</button><script src="/app.js"></script>'
    b'<p id="out"></p>'
)
CSS = Resource("/site.css", "text/css", b".late{display:block}")
JS = Resource(
    "/app.js",
    "text/javascript",
    b"document.querySelector('.late').addEventListener('click',()=>"
    b"{document.getElementById('out').textContent='clicked'})",
)
STEPS = [
    BrowserAction(action="assert_visible", role="button", name="Go"),
    BrowserAction(action="click", role="button", name="Go"),
]


async def test_a_linked_stylesheet_and_script_make_the_page_work_as_a_person_sees_it():
    browser = DockerBrowserActions(IMAGE, SECCOMP)
    result = await browser.run(PAGE, STEPS, resources=[CSS, JS])
    assert result["failure"] is None
    assert result["outcomes"] == ["assert_visible", "click"]
    assert "clicked" in result["text"]


async def test_without_the_manifest_the_page_stays_as_broken_as_it_would_in_a_real_browser():
    browser = DockerBrowserActions(IMAGE, SECCOMP)
    result = await browser.run(PAGE, STEPS)
    assert result["failure"] is not None and result["failure"]["index"] == 0


async def test_only_the_listed_files_are_served():
    page = PAGE.replace(b"/app.js", b"/other.js")
    browser = DockerBrowserActions(IMAGE, SECCOMP)
    result = await browser.run(page, STEPS, resources=[CSS, JS])  # /other.js is not in the manifest
    assert result["failure"] is None  # the button still shows: the stylesheet is listed
    assert "clicked" not in result["text"]  # but the unlisted script never ran


WIDE = b'<!doctype html><title>t</title><div style="width:900px;height:20px">wide</div>'
FLUID = b'<!doctype html><title>t</title><div style="max-width:100%;height:20px">fluid</div>'
FIT = BrowserAction(action="assert_fits")


async def test_a_fixed_width_page_fails_on_a_phone_but_a_fluid_page_fits():
    browser = DockerBrowserActions(IMAGE, SECCOMP)
    phone = BrowserAction(action="viewport", value="mobile")
    wide = await browser.run(WIDE, [phone, FIT])
    assert wide["outcomes"] == ["viewport"]
    assert wide["failure"]["reason"] == "overflow"
    fluid = await browser.run(FLUID, [phone, FIT])
    assert fluid["failure"] is None and fluid["outcomes"] == ["viewport", "assert_fits"]


async def test_the_same_fixed_width_page_fits_on_a_desktop_screen():
    browser = DockerBrowserActions(IMAGE, SECCOMP)
    desktop = BrowserAction(action="viewport", value="desktop")
    result = await browser.run(WIDE, [desktop, FIT])
    assert result["failure"] is None


async def test_a_capture_step_returns_one_real_picture_of_the_page_at_that_size():
    import base64

    browser = DockerBrowserActions(IMAGE, SECCOMP)
    steps = [BrowserAction(action="viewport", value="mobile"), BrowserAction(action="capture")]
    result = await browser.run(FLUID, steps)
    review = result["review"]
    assert (review["width"], review["height"]) == (375, 812)
    image = base64.b64decode(review["jpeg"])
    assert image[:3] == b"\xff\xd8\xff" and len(image) <= 150_000
    assert (await browser.run(FLUID, [BrowserAction(action="observe")])).get("review") is None
