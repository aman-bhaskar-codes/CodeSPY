"""The demo host's example environment file stays loadable: filled in, the process accepts it."""

import base64
import re
from pathlib import Path

import pytest
from app.host_main import check_host_settings
from app.services.agent.runtime import AgentRuntimeSettings
from app.settings import ServiceSettings

HOST = Path(__file__).resolve().parents[3] / "infra" / "hosted-single"
KEY = base64.b64encode(b"k" * 32).decode()
FILLED = {
    "CODESPY_HOST": "203-0-113-10.sslip.io",
    "CODESPY_ORIGIN": "https://203-0-113-10.sslip.io",
    "CODESPY_GITHUB_ALLOWED_IDS": "12345",
    "CODESPY_GRANT_KEY": KEY,
    "CODESPY_CURSOR_KEY": KEY,
    "AGENT_EVENT_KEY": KEY,
    "DOCKER_GID": "999",
    "CODESPY_ADMISSION_IMAGE": "sha256:" + "a" * 64,
    "CODESPY_SOURCE_READER_IMAGE": "sha256:" + "b" * 64,
    "CODESPY_GALLERY_KEY": "g" * 30,
}


def example() -> dict[str, str]:
    values: dict[str, str] = {}
    for line in (HOST / "host.env.example").read_text().splitlines():
        if not line or line.startswith("#"):
            continue
        name, _, raw = line.partition("=")
        value = raw.split("  #")[0].strip()
        if "CHANGE_ME" in value:
            value = FILLED.get(name, value.replace("CHANGE_ME", "filled-in"))
        values[name] = value
    return values


def test_the_example_filled_in_is_accepted_by_the_host_process(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    values = example()
    for name, value in values.items():
        monkeypatch.setenv(name, value)
    check_host_settings(ServiceSettings(), AgentRuntimeSettings.from_env(values))


def test_browser_checks_are_on_in_the_example() -> None:
    settings = AgentRuntimeSettings.from_env(example())
    assert settings.preview_browser_image and settings.browser_actions_image


def test_every_setting_compose_requires_is_in_the_example() -> None:
    required = set(re.findall(r"\$\{(\w+):\?", (HOST / "compose.yaml").read_text()))
    assert required
    assert required <= set(example())
