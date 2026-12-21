"""The single-host process adds conditions to the ordinary settings and serves the agent routes."""

import base64
from types import SimpleNamespace

import pytest
from app.core.database_config import DatabaseSettings
from app.host_main import check_host_settings
from app.main import build_app
from app.services.agent.local_runtime import build_local_agent
from app.services.agent.runtime import AgentRuntimeSettings
from app.settings import ServiceSettings, SettingsError
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

KEY = base64.b64encode(b"k" * 32).decode()
BASE = {
    "origin": "https://1-2-3-4.sslip.io",
    "auth_mode": "github_app",
    "github_client_id": "client",
    "github_client_secret": "not-a-real-" + "secret",
    "grant_key": "Z2dnZ2dnZ2dnZ2dnZ2dnZ2dnZ2dnZ2dnZ2dnZ2dnZ2c=",
    "github_allowed_ids": "101",
    "source_reader_image": "reader:1",
    "admission_image": "sha256:" + "a" * 64,
}


def agent(**env: str) -> AgentRuntimeSettings:
    return AgentRuntimeSettings.from_env(
        {
            "AGENT_EVENT_KEY": KEY,
            "AGENT_SANDBOX_IMAGE": "dev:1",
            "AGENT_SANDBOX_ROOT": "/srv/codespy/sandbox",
            "AGENT_MODEL": "scripted",
            "AGENT_DURABLE_WAKEUPS": "1",
            **env,
        }
    )


def settings(tmp_path, **over):
    return ServiceSettings(_env_file=None, object_root=tmp_path / "o", **{**BASE, **over})


def test_a_complete_demo_host_is_accepted(tmp_path, monkeypatch):
    monkeypatch.setenv("CODESPY_HOST_ALLOW_SCRIPTED", "1")
    check_host_settings(settings(tmp_path), agent())


@pytest.mark.parametrize(
    ("over", "message"),
    [
        ({"origin": "http://1-2-3-4.sslip.io"}, "https://"),
        ({"github_allowed_ids": ""}, "ALLOWED_IDS|invite|CODESPY_GITHUB"),
        ({"source_reader_image": None}, "SOURCE_READER_IMAGE"),
    ],
)
def test_the_host_refuses_incomplete_settings(tmp_path, monkeypatch, over, message):
    monkeypatch.setenv("CODESPY_HOST_ALLOW_SCRIPTED", "1")
    with pytest.raises(SettingsError, match=message):
        check_host_settings(settings(tmp_path, **over), agent())


def test_the_host_needs_the_worker_beside_it_and_a_real_model(tmp_path, monkeypatch):
    monkeypatch.delenv("CODESPY_HOST_ALLOW_SCRIPTED", raising=False)
    with pytest.raises(SettingsError, match="scripted"):
        check_host_settings(settings(tmp_path), agent())
    monkeypatch.setenv("CODESPY_HOST_ALLOW_SCRIPTED", "1")
    with pytest.raises(SettingsError, match="DURABLE_WAKEUPS"):
        check_host_settings(settings(tmp_path), agent(AGENT_DURABLE_WAKEUPS="0"))


def test_build_app_serves_the_agent_routes_only_with_a_runtime(tmp_path):
    db = DatabaseSettings(DATABASE_URL="postgresql+asyncpg://u:p@127.0.0.1:1/x")
    local = build_local_agent(
        async_sessionmaker(create_async_engine("postgresql+asyncpg://u:p@127.0.0.1:1/x"))
    )
    runtime = SimpleNamespace(
        cipher=local.cipher,
        commands=local.commands,
        deps=SimpleNamespace(journal=local.journal),
        remote_targets=None,
    )
    on = build_app(settings(tmp_path), db, agent=lambda factory: runtime)  # type: ignore[arg-type,return-value]
    off = build_app(settings(tmp_path), db)
    paths = lambda app: {getattr(r, "path", "") for r in app.routes}  # noqa: E731
    assert any("agent-sessions" in p for p in paths(on))
    assert not any("agent-sessions" in p for p in paths(off))
    assert on.state.agent_runtime is runtime and off.state.agent_runtime is None


def test_the_host_does_not_run_bedrock_investigation(tmp_path, monkeypatch):
    monkeypatch.setenv("CODESPY_HOST_ALLOW_SCRIPTED", "1")
    monkeypatch.setenv("CODESPY_WORKER_OPERATIONS", "admission,investigation")
    with pytest.raises(SettingsError, match="Bedrock"):
        check_host_settings(settings(tmp_path), agent())


def test_a_restart_clears_the_workers_stale_workspaces_but_nothing_else(tmp_path):
    from types import SimpleNamespace

    from app.host_main import clear_worker_workspaces
    from app.settings import SettingsError

    root = tmp_path / "sandbox"
    for name in ("admission", "analysis", "agent-source-reader"):
        (root / name).mkdir(parents=True)
        (root / name / "ownership.json").write_text("{}")
    clear_worker_workspaces(SimpleNamespace(sandbox_root=root))
    assert not (root / "admission").exists() and not (root / "analysis").exists()
    assert (root / "agent-source-reader" / "ownership.json").exists()
    clear_worker_workspaces(SimpleNamespace(sandbox_root=root))  # nothing to clear: still fine

    (tmp_path / "elsewhere").mkdir()
    (root / "admission").symlink_to(tmp_path / "elsewhere")
    with pytest.raises(SettingsError):
        clear_worker_workspaces(SimpleNamespace(sandbox_root=root))
    assert (tmp_path / "elsewhere").exists()
