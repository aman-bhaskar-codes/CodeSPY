"""The same slice against real containers: approve a patch, then run a command on the result."""

import asyncio
import json
import os

import httpx
import pytest
from app.adapters.model.gemini_agent import GeminiAgentModel
from app.adapters.model.scripted import ScriptedTurn
from app.api.application import ApiSettings, ApplicationPorts, create_app
from app.contracts.workspace import ExecRequestV1
from app.services.agent.policy import PolicyV1
from app.workers.agent_worker import AgentWorker
from pydantic import SecretStr

from tests.agent.journey.support import LOG, build_world, call, patch_call
from tests.agent.model.test_gemini_agent import sse
from tests.agent.sandbox.docker_support import IMAGE, Harness, requires_docker

pytestmark = [
    pytest.mark.sandbox,
    requires_docker,
    pytest.mark.skipif(
        os.environ.get("CODESPY_TEST_SCHEMA_TARGET") != "head", reason="requires schema head"
    ),
]


async def test_the_slice_runs_a_real_command_on_the_patched_workspace(factory, tmp_path):
    harness: list[Harness] = []

    def make(snapshot, files):
        h = Harness({snapshot: files})
        harness.append(h)
        return h.sandbox

    turns = [
        ScriptedTurn(text="Fixing.", tool_calls=[patch_call("c1")]),
        ScriptedTurn(
            text="Checking.",
            tool_calls=[
                call(
                    "c2",
                    "run_command",
                    argv=["python3", "-c", "import src.app as a; print(a.main())"],
                )
            ],
        ),
        ScriptedTurn(text="It returns 2 now."),
    ]
    try:
        world = await build_world(
            factory, tmp_path, turns, mode="act", make_sandbox=make, image=IMAGE
        )
        await world.say("Fix app.py and check it")
        await world.answer("appr-c1")
        assert [o.kind for o in await world.scheduler.drain()] == ["parked"]
        await world.answer("appr-c2")
        assert [o.kind for o in await world.scheduler.drain()] == ["finished"]
        events = await world.events()
        outputs = [e.payload for e in events if e.type == "tool.call.output"]
        output = "".join(p["text"] for p in outputs if p["stream"] == "stdout")
        # On failure, show every chunk and the event order: this test has flaked under load.
        assert output.strip() == "2", f"outputs={outputs!r} types={[e.type for e in events]!r}"
        [done] = [
            e
            for e in events
            if e.type == "tool.call.completed" and e.payload["tool_call_id"] == "c2"
        ]
        assert done.payload["status"] == "ok", done.payload
        [revision] = [e for e in events if e.type == "workspace.revision"]
        assert revision.payload["changed_paths"] == ["src/app.py"]
        assert await world.status() == "idle"
    finally:
        for h in harness:
            await h.close()


async def test_git_clone_fetch_and_approved_push(factory, tmp_path):
    harnesses = []

    def make(snapshot, files):
        harness = Harness({snapshot: files})
        harnesses.append(harness)
        return harness.sandbox

    proposal = ScriptedTurn()
    try:
        world = await build_world(
            factory,
            tmp_path,
            [proposal, ScriptedTurn(text="Pushed.")],
            mode="act",
            make_sandbox=make,
            image=IMAGE,
        )
        row = await world.control.load(world.ctx.org_id, world.session.id)
        workspace = await world.deps.workspaces.open(
            world.ctx, row.id, row.repository_id, row.snapshot_id
        )

        async def git(*args):
            request = ExecRequestV1(argv=("git", *args), timeout_s=20)
            chunks = [chunk async for chunk in world.sandbox.exec(workspace.handle, request)]
            assert chunks[-1].exit_code == 0, chunks
            return "".join(chunk.text or "" for chunk in chunks if chunk.kind == "stdout").strip()

        async def commit(repo, message):
            await git(
                "-C",
                repo,
                "-c",
                "user.name=Fixture",
                "-c",
                "user.email=fixture@example.invalid",
                "commit",
                "--allow-empty",
                "-m",
                message,
            )
            return await git("-C", repo, "rev-parse", "HEAD")

        remote = "file:///workspace/stand-in.git"
        await git("init", "--bare", "--initial-branch=main", "stand-in.git")
        await git("init", "--initial-branch=main", "producer")
        initial = await commit("producer", "Initial")
        await git("-C", "producer", "push", remote, "main")
        await git("clone", remote, "checkout")
        assert await git("-C", "checkout", "rev-parse", "HEAD") == initial

        updated = await commit("producer", "Upstream change")
        await git("-C", "producer", "push", remote, "main")
        await git("-C", "checkout", "fetch", "origin")
        assert await git("-C", "checkout", "rev-parse", "origin/main") == updated
        assert await git("-C", "checkout", "rev-parse", "HEAD") == initial

        await git("-C", "checkout", "merge", "--ff-only", "origin/main")
        tip = await commit("checkout", "Review change")
        review_ref = "refs/heads/review"
        proposal.tool_calls.append(
            call(
                "git-push",
                "run_command",
                argv=[
                    "git",
                    "-C",
                    "checkout",
                    "push",
                    "origin",
                    f"{tip}:{review_ref}",
                ],
            )
        )
        await world.say("Push the verified review commit to the local Git remote")
        assert await world.status() == "waiting_approval"
        assert not await git("--git-dir=stand-in.git", "for-each-ref", review_ref)

        await world.answer("appr-git-push")
        assert [outcome.kind for outcome in await world.scheduler.drain()] == ["finished"]
        assert await git("--git-dir=stand-in.git", "rev-parse", review_ref) == tip
        assert await git("--git-dir=stand-in.git", "rev-parse", "refs/heads/main") == updated
        [done] = [
            event
            for event in await world.events()
            if event.type == "tool.call.completed" and event.payload["tool_call_id"] == "git-push"
        ]
        assert done.payload["status"] == "ok"
    finally:
        for harness in harnesses:
            await harness.close()


@pytest.mark.parametrize("stop", ["lease_loss", "cancel"])
async def test_stops_a_running_docker_command(factory, tmp_path, stop):
    harness: list[Harness] = []

    def make(snapshot, files):
        h = Harness({snapshot: files})
        harness.append(h)
        return h.sandbox

    world = await build_world(
        factory,
        tmp_path,
        [
            ScriptedTurn(
                text="Checking.",
                tool_calls=[
                    call("c1", "run_command", argv=["python3", "-c", "import time; time.sleep(30)"])
                ],
            )
        ],
        mode="act",
        policy=PolicyV1(session_rules=("*",)),
        lease_seconds=9,
        make_sandbox=make,
        image=IMAGE,
    )
    sandbox = harness[0].sandbox
    marker = f"label=codespy.sandbox.marker={harness[0].marker}"

    async def running():
        _, output, _ = await sandbox._run_docker("ps", "-q", "--filter", marker)
        return output.strip()

    try:
        world.commands.schedule = None
        await world.commands.send_message(
            world.ctx, world.session.id, "Check the workspace", request_key="docker-fence"
        )
        task = asyncio.create_task(AgentWorker(factory, world.runner).tick())
        try:
            async with asyncio.timeout(15):
                while not await running():
                    assert not task.done(), "the worker stopped before the container started"
                    await asyncio.sleep(0.1)
            if stop == "cancel":
                await world.commands.cancel(world.ctx, world.session.id)
                assert await asyncio.wait_for(task, timeout=10)
                assert await world.status() == "cancelled"
                assert not await running()
                receipt = await world.journal.get(
                    world.ctx.org_id, world.session.id, "tool:c1", "receipt"
                )
                assert receipt["result"]["status"] == "outcome_unknown"
                return
            await world.sql(
                "UPDATE agent_sessions SET lease_owner = 'new-owner', "
                "lease_until = clock_timestamp() + interval '1 minute' WHERE id = :session",
                session=world.session.id,
            )
            assert not await asyncio.wait_for(task, timeout=10)
            assert not await running()
            assert not await world.journal.get(
                world.ctx.org_id, world.session.id, "tool:c1", "receipt"
            )
            assert await world.sql("SELECT event_seq FROM agent_wakeups WHERE handled_at IS NULL")
        finally:
            if not task.done():
                task.cancel()
                await asyncio.gather(task, return_exceptions=True)
    finally:
        await harness[0].close()


async def test_gemini_adapter_improves_a_repository_through_http_and_docker(factory, tmp_path):
    harness: list[Harness] = []
    requests = []
    command = "from src.app import main; assert main() == 2; print('IMPROVE_OK')"
    steps = [
        call("read", "read_file", path="src/app.py"),
        patch_call(),
        call("check", "run_command", argv=["python3", "-c", command]),
    ]

    def make(snapshot, files):
        h = Harness({snapshot: files})
        harness.append(h)
        return h.sandbox

    def respond(request):
        body = json.loads(request.content)
        step = len(requests)
        requests.append(body)
        if step:
            previous = steps[step - 1][1]
            parts = [part for item in body["contents"] for part in item["parts"]]
            assert parts[-1]["functionResponse"]["name"] == previous
            assert any(part.get("thoughtSignature") == f"signature-{step - 1}" for part in parts)
        if step == len(steps):
            parts = [{"text": "The fix is applied and the check passed."}]
        else:
            _, name, args = steps[step]
            parts = [
                {
                    "functionCall": {"name": name, "args": json.loads(args)},
                    "thoughtSignature": f"signature-{step}",
                }
            ]
        return httpx.Response(
            200,
            content=sse({"candidates": [{"content": {"parts": parts}, "finishReason": "STOP"}]}),
        )

    async with httpx.AsyncClient(transport=httpx.MockTransport(respond)) as provider:
        try:
            world = await build_world(
                factory, tmp_path, [], mode="act", make_sandbox=make, image=IMAGE
            )
            world.deps.local_workflow_routing = True
            world.deps.model = GeminiAgentModel(SecretStr("synthetic-key"), client=provider)
            world.commands.schedule = None
            agent = AgentWorker(factory, world.runner)
            app = create_app(
                ApiSettings(
                    environment="test", auth_mode="local_fixture", origin="http://testserver"
                ),
                ApplicationPorts(
                    factory,
                    world.store,
                    world.ctx,
                    agent_event_cipher=LOG.cipher,
                    agent_commands=world.commands,
                ),
            )
            base = f"/api/v1/agent-sessions/{world.session.id}"
            async with httpx.AsyncClient(
                transport=httpx.ASGITransport(app=app), base_url="http://testserver"
            ) as api:
                session = (await api.get("/api/v1/session")).raise_for_status().json()
                headers = {"Origin": "http://testserver", "X-CSRF-Token": session["csrf_token"]}
                sent = await api.post(
                    f"{base}/messages",
                    json={"text": "Fix main and run the check."},
                    headers={**headers, "Idempotency-Key": "gemini-improve"},
                )
                assert sent.status_code == 202, sent.text
                for kind in ("patch", "tool_call"):
                    assert await agent.tick()
                    [approval] = await world.approvals.pending(world.ctx.org_id, world.session.id)
                    assert approval.subject_kind == kind
                    if kind == "patch":
                        assert "workspace.revision" not in await world.types()
                    else:
                        assert "tool.call.output" not in await world.types()
                    answer = await api.post(
                        f"{base}/approvals/{approval.approval_id}",
                        json={"decision": "approved"},
                        headers=headers,
                    )
                    assert answer.status_code == 200, answer.text

                assert await agent.tick()
                assert not await agent.tick()
                final = await api.get(f"{base}/fs/file", params={"path": "src/app.py"})
                assert final.status_code == 200 and "return 2" in final.text
                assert await world.status() == "idle"
                events = await world.events()
                assert any(
                    event.type == "tool.call.output" and "IMPROVE_OK" in event.payload["text"]
                    for event in events
                )
                assert len(requests) == 4
        finally:
            for h in harness:
                await h.close()


async def test_routed_workflows_share_the_owned_dev_container(factory, tmp_path):
    from app.adapters.sandbox.devcontainer import DevContainerSandbox
    from app.adapters.sandbox.preview_browser import DockerPreviewRenderer

    from tests.agent.journey.support import FILES

    harnesses = []

    def make(snapshot, files):
        harness = Harness({snapshot: files}, cls=DevContainerSandbox)
        harnesses.append(harness)
        return harness.sandbox

    class FixtureRenderer:
        async def render(self, html):
            return html

    html = b"<h1>Owned preview fixture</h1><script>Never return this script</script>"
    browser_image = os.environ.get("CODESPY_PREVIEW_BROWSER_TEST_IMAGE")
    try:
        world = await build_world(
            factory,
            tmp_path,
            [
                ScriptedTurn(tool_calls=[call("journey-lookup", "read_file", path="src/app.py")]),
                ScriptedTurn(text="Located main in src/app.py."),
                ScriptedTurn(
                    tool_calls=[call("journey-explain", "read_file", path="tests/test_app.py")]
                ),
                ScriptedTurn(text="Explained the source and its test."),
                ScriptedTurn(
                    tool_calls=[
                        call("wrong-port", "inspect_session_preview", port=3001),
                        call("inspect", "inspect_session_preview"),
                    ]
                ),
                ScriptedTurn(text="Inspected."),
                ScriptedTurn(tool_calls=[patch_call("preview-patch")]),
                ScriptedTurn(
                    tool_calls=[
                        call(
                            "preview-check",
                            "run_command",
                            argv=[
                                "python3",
                                "-c",
                                "from src.app import main; assert main() == 2; print('IMPROVE_OK')",
                            ],
                        )
                    ]
                ),
                ScriptedTurn(text="Checked the edited workspace."),
            ],
            mode="act",
            files={**FILES, "index.html": html},
            image=IMAGE,
            make_sandbox=make,
        )
        sandbox = harnesses[0].sandbox
        row = await world.control.load(world.ctx.org_id, world.session.id)
        workspace = await world.deps.workspaces.open(
            world.ctx, row.id, row.repository_id, row.snapshot_id
        )
        start = ExecRequestV1(
            argv=(
                "sh",
                "-c",
                "nohup python3 -m http.server 3000 --bind 127.0.0.1 >/dev/null 2>&1 &",
            ),
            timeout_s=10,
        )
        async for _ in sandbox.exec(workspace.handle, start):
            pass
        await asyncio.sleep(1)
        assert await sandbox.port_target(world.ctx.org_id, row.id, 3000)
        world.deps.local_workflow_routing = True
        world.deps.preview_target = sandbox.port_target
        world.deps.preview_renderer = (
            DockerPreviewRenderer(browser_image) if browser_image else FixtureRenderer()
        )
        world.commands.schedule = None
        worker = AgentWorker(factory, world.runner)
        for prompt, call_id, path in (
            ("Where is main defined?", "journey-lookup", "src/app.py"),
            ("Explain how the test checks main", "journey-explain", "tests/test_app.py"),
        ):
            await world.commands.send_message(world.ctx, row.id, prompt, request_key=call_id)
            request_index = len(world.model.requests)
            assert await worker.tick()
            catalogue = {tool.name for tool in world.model.requests[request_index].tools}
            assert "read_file" in catalogue
            assert not {"apply_patch", "run_command", "run_tests", "propose_plan"} & catalogue
            receipt = await world.journal.get(
                world.ctx.org_id, row.id, f"tool:{call_id}", "receipt"
            )
            assert receipt["result"]["evidence"][0]["provenance"]["path"] == path
            assert not await world.approvals.pending(world.ctx.org_id, row.id)
        await world.commands.send_message(
            world.ctx, row.id, "Check the preview on port 3000", request_key="preview"
        )
        request_index = len(world.model.requests)
        assert await worker.tick()
        assert [tool.name for tool in world.model.requests[request_index].tools] == [
            "inspect_session_preview"
        ]
        [routing] = [
            event
            for event in await world.events()
            if event.type == "workflow.routed" and event.payload["workflow"] == "preview_check"
        ]
        assert routing.payload["tools"] == [
            {"id": "inspect_session_preview", "source": "workspace_preview"}
        ]
        denied = await world.journal.get(world.ctx.org_id, row.id, "tool:wrong-port", "receipt")
        assert denied["result"]["error_code"] == "invalid_arguments"
        result = await world.journal.get(world.ctx.org_id, row.id, "tool:inspect", "receipt")
        assert result["result"]["content"] == "Owned preview fixture"
        assert result["result"]["data"]["port"] == 3000
        assert not await world.approvals.pending(world.ctx.org_id, row.id)
        await world.commands.send_message(
            world.ctx, row.id, "Fix main to return 2", request_key="improve-after-preview"
        )
        assert await worker.tick()
        [patch] = await world.approvals.pending(world.ctx.org_id, row.id)
        assert patch.subject_kind == "patch"
        assert "workspace.revision" not in await world.types()
        await world.answer(patch.approval_id)
        assert await worker.tick()
        [command] = await world.approvals.pending(world.ctx.org_id, row.id)
        assert command.subject_kind == "tool_call"
        await world.answer(command.approval_id)
        assert await worker.tick()
        events = await world.events()
        assert [e.payload["workflow"] for e in events if e.type == "workflow.routed"] == [
            "evidence_lookup",
            "reverse_engineer",
            "preview_check",
            "improve",
        ]
        [trace] = [
            e
            for e in events
            if e.type == "workflow.routed" and e.payload["workflow"] == "reverse_engineer"
        ]
        assert trace.payload["skill"] == "trace-feature"
        assert any(
            e.type == "tool.call.output" and "IMPROVE_OK" in e.payload["text"] for e in events
        )
        assert (
            await world.deps.workspaces.open(world.ctx, row.id, row.repository_id, row.snapshot_id)
        ).handle == workspace.handle
    finally:
        for harness in harnesses:
            await harness.close()
