"""The agent runtime composed from settings over a real admitted snapshot."""

import asyncio
import base64
import os
from pathlib import Path

import pytest
from app.adapters.model.scripted import ScriptedAgentModel, ScriptedTurn
from app.adapters.sandbox.fake import FakeSandbox
from app.contracts.agent_session import AgentSessionCreateRequestV1
from app.ports.source_reader import AdmittedSourceReadV1, SourceReaderPort
from app.services.agent.event_log import AgentEventLog
from app.services.agent.runtime import (
    AgentRuntimeSettings,
    SettingsError,
    build_agent_runtime,
)
from app.services.agent.sessions import AgentSessionService
from app.services.agent.snapshot_files import AdmittedSnapshotFiles

from tests.agent.journey.support import call
from tests.phase3.integration.test_structural_publication import admitted

KEY = base64.b64encode(bytes(range(32))).decode()
BASE = {
    "AGENT_EVENT_KEY": KEY,
    "AGENT_SANDBOX_IMAGE": "codespy-sandbox:dev",
    "AGENT_SANDBOX_ROOT": "/var/lib/codespy/sandbox",
    "AGENT_MODEL": "scripted",
}


def settings(**changes):
    return AgentRuntimeSettings.from_env({**BASE, **changes})


def test_a_complete_environment_gives_settings_with_defaults():
    s = settings()
    assert s.model == "scripted" and s.sandbox_root == Path("/var/lib/codespy/sandbox")
    assert s.limits.running_sessions == 3 and s.limits.daily_cost_micros == 50_000_000
    assert s.retention.session_days == 30


def test_limits_and_retention_can_be_set():
    s = settings(AGENT_RUNNING_SESSIONS="5", AGENT_DAILY_COST_USD="12.5", AGENT_RETENTION_DAYS="14")
    assert (s.limits.running_sessions, s.limits.daily_cost_micros, s.retention.session_days) == (
        5,
        12_500_000,
        14,
    )


def test_local_only_uses_ollama_and_refuses_gemini_even_with_opt_in():
    env = {name: value for name, value in BASE.items() if name != "AGENT_MODEL"}
    env.update(AGENT_LOCAL_ONLY="1", OLLAMA_MODEL="qwen3:4b", GEMINI_API_KEY="unused")
    local = AgentRuntimeSettings.from_env(env)
    assert local.model == "ollama" and local.ollama_model == "qwen3:4b"
    assert local.gemini_key is None
    with pytest.raises(SettingsError, match="AGENT_LOCAL_ONLY"):
        AgentRuntimeSettings.from_env({**env, "AGENT_MODEL": "gemini", "CODESPY_LIVE_GEMINI": "1"})
    with pytest.raises(SettingsError, match="OLLAMA_MODEL"):
        AgentRuntimeSettings.from_env({**env, "OLLAMA_MODEL": "model:cloud"})


def test_local_durable_routing_defaults_on_and_can_be_disabled():
    assert not settings().local_workflow_routing
    assert settings(AGENT_DURABLE_WAKEUPS="1").local_workflow_routing
    assert not settings(
        AGENT_DURABLE_WAKEUPS="1", AGENT_WORKFLOW_ROUTING="off"
    ).local_workflow_routing
    assert not settings(
        AGENT_DURABLE_WAKEUPS="1", CODESPY_ENVIRONMENT="hosted"
    ).local_workflow_routing
    with pytest.raises(SettingsError, match="AGENT_WORKFLOW_ROUTING"):
        settings(AGENT_WORKFLOW_ROUTING="unknown")


@pytest.mark.parametrize(
    ("change", "text"),
    [
        ({"AGENT_EVENT_KEY": "not base64!"}, "AGENT_EVENT_KEY"),
        ({"AGENT_EVENT_KEY": base64.b64encode(b"short").decode()}, "32 random bytes"),
        ({"AGENT_SANDBOX_IMAGE": ""}, "AGENT_SANDBOX_IMAGE"),
        ({"AGENT_SANDBOX_ROOT": "relative/path"}, "absolute"),
        ({"AGENT_MODEL": "gpt"}, "AGENT_MODEL"),
        ({"AGENT_RETENTION_DAYS": "1"}, "retention"),
        ({"AGENT_DAILY_COST_USD": "lots"}, "limit"),
    ],
)
def test_unusable_settings_are_refused_without_quoting_secrets(change, text):
    with pytest.raises(SettingsError, match=text) as refused:
        settings(**change)
    assert KEY not in str(refused.value)


def test_gemini_needs_the_key_and_the_opt_in_and_secrets_stay_out_of_reprs():
    with pytest.raises(SettingsError, match="CODESPY_LIVE_GEMINI"):
        settings(AGENT_MODEL="gemini", GEMINI_API_KEY="AIza-secret")
    with pytest.raises(SettingsError, match="GEMINI_API_KEY"):
        settings(AGENT_MODEL="gemini", CODESPY_LIVE_GEMINI="1")
    ok = settings(
        AGENT_MODEL="gemini",
        CODESPY_LIVE_GEMINI="1",
        GEMINI_API_KEY="AIza-secret",
        GEMINI_MODEL_FAST="m-1",
    )
    assert "AIza-secret" not in repr(ok) and KEY not in repr(ok)
    assert ok.gemini_models == {"fast": "m-1"}


class Reader(SourceReaderPort):
    async def read(self, request: AdmittedSourceReadV1) -> bytes:
        return b"print(1)\n"


pytestmark_db = pytest.mark.skipif(
    os.environ.get("CODESPY_TEST_SCHEMA_TARGET") != "head",
    reason="requires the current schema head",
)


@pytestmark_db
async def test_the_composed_runtime_runs_a_session_over_the_admitted_snapshot(factory, tmp_path):
    ctx, snapshot, repo, _ = await admitted(factory, tmp_path)
    reader = Reader()
    model = ScriptedAgentModel(
        [
            ScriptedTurn(tool_calls=[call("c1", "read_file", path="a.py")]),
            ScriptedTurn(text="It prints 1."),
        ]
    )
    runtime = build_agent_runtime(
        settings(),
        api_factory=factory,
        worker_factory=factory,
        reader=reader,
        sandbox=FakeSandbox(AdmittedSnapshotFiles(factory, reader)),
        model=model,
    )
    try:
        log = AgentEventLog(runtime.cipher)
        session = await AgentSessionService(
            factory, log, runtime.deps.audit, runtime.deps.limits
        ).create(
            ctx,
            AgentSessionCreateRequestV1(repository_id=repo, snapshot_id=snapshot, mode="act"),
            "k",
        )
        await runtime.commands.send_message(ctx, session.id, "What does a.py do?", request_key="m1")
        for _ in range(200):
            told = [m.text for r in model.requests for m in r.messages if m.role == "tool"]
            if len(model.requests) == 2 and told:
                break
            await asyncio.sleep(0.05)
        assert told and "print(1)" in told[0]
    finally:
        await runtime.aclose()
    assert runtime.deps.kill is not None and runtime.deps.limits is not None
    assert await runtime.retention.run_once() == 0  # nothing has ended yet
