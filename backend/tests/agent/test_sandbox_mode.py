import base64

import pytest
from app.services.agent.runtime import AgentRuntimeSettings, SettingsError

BASE = {
    "AGENT_EVENT_KEY": base64.b64encode(bytes(32)).decode(),
    "AGENT_SANDBOX_IMAGE": "img",
    "AGENT_SANDBOX_ROOT": "/tmp/sbx",  # noqa: S108
    "AGENT_MODEL": "scripted",
}


def test_the_sandbox_mode_defaults_to_one_container_per_command():
    assert AgentRuntimeSettings.from_env(BASE).sandbox_mode == "per_command"


def test_a_dev_container_per_session_is_chosen_by_name():
    settings = AgentRuntimeSettings.from_env({**BASE, "AGENT_SANDBOX_MODE": "dev_container"})
    assert settings.sandbox_mode == "dev_container"


def test_an_unknown_sandbox_mode_is_refused():
    with pytest.raises(SettingsError):
        AgentRuntimeSettings.from_env({**BASE, "AGENT_SANDBOX_MODE": "vm"})


def test_a_git_workspace_needs_the_dev_container_mode():
    assert (
        AgentRuntimeSettings.from_env(
            {**BASE, "AGENT_SANDBOX_MODE": "dev_container", "AGENT_SANDBOX_GIT": "1"}
        ).sandbox_git
        is True
    )
    assert (
        AgentRuntimeSettings.from_env({**BASE, "AGENT_SANDBOX_MODE": "dev_container"}).sandbox_git
        is False
    )
    with pytest.raises(SettingsError):
        AgentRuntimeSettings.from_env({**BASE, "AGENT_SANDBOX_GIT": "1"})
