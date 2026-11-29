"""The security inventory stays reviewed (SEC-0), and the hardening the review made stays."""

import subprocess
import sys
from pathlib import Path

import httpx
from app.api.application import ApiSettings, ApplicationPorts, create_app

ROOT = Path(__file__).resolve().parents[3]


def test_the_inventory_matches_the_reviewed_baseline():
    """A new route, process site, model call, file module or non-fixed SQL fails here."""
    result = subprocess.run(  # noqa: S603
        [sys.executable, str(ROOT / "scripts" / "security_inventory.py"), "--check"],
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 0, result.stderr


async def _ready() -> bool:
    return True


def _app(environment: str):
    origin = "https://app.example.test" if environment == "hosted" else "http://localhost:5173"
    return create_app(
        ApiSettings(environment=environment, auth_mode="disabled", origin=origin),
        ApplicationPorts(factory=None, store=None, readiness=_ready),  # type: ignore[arg-type]
    )


async def test_a_hosted_api_serves_no_description_or_interactive_pages():
    app = _app("hosted")
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="https://app.example.test"
    ) as client:
        for path in ("/docs", "/redoc", "/openapi.json"):
            assert (await client.get(path)).status_code == 404, path


async def test_a_local_api_still_serves_them_for_development():
    app = _app("local")
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://localhost:5173"
    ) as client:
        assert (await client.get("/openapi.json")).status_code == 200
