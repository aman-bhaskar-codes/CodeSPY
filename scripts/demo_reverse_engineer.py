"""The reverse-engineering demo: a published Blueprint reaches an Improve session in Plan mode, offline.

    PYTHONPATH=backend:. UV_OFFLINE=1 python scripts/demo_reverse_engineer.py

On a throwaway stack (own PostgreSQL on port 56433, local API, workbench dev server) a small repository is
admitted and its Blueprint published without a model. Chrome (``blueprint-improve.spec.ts``) opens the
Structure view, selects the cited claim "pyproject.toml declares ...", starts Improve in Plan mode, approves
the plan and then reviews and applies the edit, which a scripted model checks against the claim's source
digest. Nothing is sent to a model provider. Needs Docker, ``codespy-dev-universal:dev``, a built workbench
server in ``work/reh-built-dir`` and Chrome. Not covered: the Reverse engineer button itself (the Blueprint
is published by the script), and a live model's reading of the repository.
"""

import hashlib
import os
import subprocess
import sys
import tempfile
import time
import types
from pathlib import Path

from app.db import phase2_guard

from scripts import phase2_db

root = Path.cwd()
project = "codespy-full-workbench"


def isolate(source, module):
    code = (
        source.read_text()
        .replace("55433", "56433")
        .replace("codespy-phase2-tests", project)
    )
    exec(compile(code, str(source), "exec"), module.__dict__)  # noqa: S102 - our own two repository files, with the port and project renamed


guard = types.ModuleType("isolated_guard")
isolate(root / "backend/app/db/phase2_guard.py", guard)
phase2_guard.validate_target = guard.validate_target
isolate(root / "scripts/phase2_db.py", phase2_db)

if len(sys.argv) > 1:
    import io
    import zipfile

    from app.adapters.sandbox.devcontainer import (
        DevContainerSandbox,
        DevContainerTargets,
    )
    from app.ports.agent_model import Finished, TextDelta
    from app.services.agent.local_runtime import DemoAgentModel, _call
    from app.services.agent.snapshot_files import AdmittedSnapshotFiles

    from scripts import agent_local, phase2_local

    image = "codespy-dev-universal:dev"
    from dataclasses import replace

    from app.adapters.storage.local import LocalObjectStore
    from app.admission.zip_inventory import inspect_zip_bytes
    from app.contracts.ingestion import AdmissionPolicyV1, UploadReservationV1
    from app.services.architecture_reports import ArchitectureReportService
    from app.services.jobs import JobService
    from app.services.structural_analysis import StructuralAnalysisService
    from app.services.submissions import SubmissionService
    from tests.ast_facts.test_architecture_report_service import (
        config_for,
        publish_shards,
    )

    sandbox = None
    original_app = agent_local.create_app
    artifact = b'[project]\nname = "blueprint-demo"\nversion = "0.1.0"\n'
    digest = hashlib.sha256(artifact).hexdigest()

    async def seed(factory, ctx, repository):
        global store
        store = LocalObjectStore(
            Path(os.environ["CODESPY_ROUTING_FIXTURE_ROOT"]) / "published"
        )
        archive = io.BytesIO()
        with zipfile.ZipFile(archive, "w") as body:
            body.writestr("pyproject.toml", artifact)
            body.writestr("app.py", 'print("fixture")\n')
        data = archive.getvalue()

        async def payload():
            yield data

        submissions = SubmissionService(factory, store)
        upload = await submissions.reserve(
            ctx,
            UploadReservationV1(
                repository_id=repository,
                filename="blueprint.zip",
                declared_size=len(data),
            ),
            "blueprint-upload",
        )
        queued = await submissions.write_content(ctx, upload.id, payload())
        lease = await JobService(factory).claim(ctx.org_id, queued.job_id, 1, "fixture")
        finalizer = phase2_local.JobFinalizer(factory, store)
        prepared = await finalizer.prepare_admission(
            lease, inspect_zip_bytes(data, AdmissionPolicyV1())
        )
        snapshot = (await finalizer.finish_admission(lease, prepared)).snapshot_id
        reports = ArchitectureReportService(factory, StructuralAnalysisService(factory))
        shards = await reports.prepare(ctx, repository, snapshot, config_for)
        await publish_shards(factory, ctx, shards, store)
        await reports.build(ctx, repository, snapshot)
        return repository, snapshot

    agent_local.seed_demo_snapshot = seed

    class FixtureReader:
        async def read(self, request):
            data = b"".join(
                [part async for part in store.open_verified(request.archive)]
            )
            with zipfile.ZipFile(io.BytesIO(data)) as archive:
                content = archive.read(request.path)
            assert hashlib.sha256(content).hexdigest() == request.sha256
            return content

    class BuildModel(DemoAgentModel):
        async def _stream(self, request):
            assert any(
                "pyproject.toml" in item.text and digest in item.text
                for item in request.messages
                if item.role == "user"
            )
            names = {tool.name for tool in request.tools}
            if "propose_plan" in names:
                assert "create_file" not in names and "apply_patch" not in names
                yield _call(
                    "blueprint-plan",
                    "propose_plan",
                    steps=[{"title": "Create a short module guide"}],
                    summary="Use the verified manifest.",
                )
                yield Finished("tool_use", model_id="offline-blueprint")
            elif not any(
                call.id == "blueprint-edit"
                for item in request.messages
                for call in item.tool_calls
            ):
                yield _call(
                    "blueprint-edit",
                    "create_file",
                    path="GUIDE.md",
                    content="# Module guide\n",
                )
                yield Finished("tool_use", model_id="offline-blueprint")
            else:
                yield TextDelta("Guide created.")
                yield Finished("end_turn", model_id="offline-blueprint")

    build = agent_local.build_local_agent

    def build_with_docker(factory, model=None, **kwargs):
        global sandbox, worker_factory
        worker_factory = factory
        snapshots = AdmittedSnapshotFiles(factory, FixtureReader())
        sandbox = DevContainerSandbox(
            Path(os.environ["CODESPY_ROUTING_FIXTURE_ROOT"]) / "sandbox",
            snapshots,
            image=image,
            marker=os.environ["CODESPY_ROUTING_FIXTURE_MARKER"],
            server_dir=root / "work/reh-built-dir",
            server_command=(
                "/opt/vscode-server/bin/code-server-oss",
                "--server-data-dir",
                "/tmp/codespy-day2-server",
            ),
        )
        return build(
            factory,
            model=BuildModel(),
            snapshots=snapshots,
            sandbox=sandbox,
            image=image,
            **kwargs,
        )

    def create_app(settings, ports):
        return original_app(
            settings, replace(ports, store=store, source_reader=FixtureReader())
        )

    agent_local.build_local_agent = build_with_docker
    agent_local.create_app = create_app
    agent_local.remote_targets = lambda args, *_: DevContainerTargets(sandbox)
    run = agent_local.run

    async def run_and_clean(args):
        try:
            await run(args)
        finally:
            if sandbox is not None:
                await sandbox.reap()

    agent_local.run = run_and_clean
    sys.argv = [sys.argv[0], *sys.argv[1:]]
    agent_local.main()
    sys.exit()

with tempfile.TemporaryDirectory(prefix=project, dir=root / "work") as folder:
    directory = Path(folder)
    marker = "codespy-routing-" + __import__("uuid").uuid4().hex
    compose = directory / "compose.yaml"
    compose.write_text(
        (root / "compose.phase2-tests.yaml")
        .read_text()
        .replace("55433", "56433")
        .replace("codespy-phase2-tests", project)
    )
    phase2_db.COMPOSE = compose
    manifest = directory / "owner.env"
    phase2_db.prepare(manifest, services=("postgres",))
    values = phase2_db.read_env(manifest)
    processes = []
    try:
        env = {
            k: v
            for k, v in os.environ.items()
            if not k.startswith(("AWS_", "GEMINI_", "GOOGLE_API_", "CODESPY_GALLERY_"))
        }
        env.update(
            AGENT_WORKFLOW_ROUTING="local",
            CODESPY_BLUEPRINT_E2E="1",
            CODESPY_ROUTING_FIXTURE_ROOT=str(directory),
            CODESPY_ROUTING_FIXTURE_MARKER=marker,
        )
        ids = directory / "ids.env"
        api_log = root / "work/blueprint-chrome-api.log"
        vite_log = root / "work/blueprint-chrome-vite.log"
        with api_log.open("w") as log:
            processes.append(
                subprocess.Popen(
                    [
                        sys.executable,
                        __file__,
                        "--env-file",
                        str(manifest),
                        "--ids-out",
                        str(ids),
                        "--durable-fixture",
                    ],
                    env=env,
                    stdout=log,
                    stderr=subprocess.STDOUT,
                )
            )
        with vite_log.open("w") as log:
            processes.append(
                subprocess.Popen(
                    [
                        "node",
                        "node_modules/vite/bin/vite.js",
                        "--config",
                        "vite.config.vscode.ts",
                        "--port",
                        "5173",
                    ],
                    cwd=root / "frontend",
                    env=env,
                    stdout=log,
                    stderr=subprocess.STDOUT,
                )
            )
        for _ in range(90):
            if any(p.poll() is not None for p in processes):
                raise RuntimeError("Local service failed")
            if (
                ids.exists()
                and "Application startup complete" in api_log.read_text()
                and "Local:" in vite_log.read_text()
            ):
                break
            time.sleep(1)
        else:
            raise RuntimeError("Local stack unavailable")
        ids_env = dict(pair.split("=", 1) for pair in ids.read_text().split())
        env.update(
            REPOSITORY=ids_env["CODESPY_E2E_REPOSITORY"],
            SNAPSHOT=ids_env["CODESPY_E2E_SNAPSHOT"],
        )
        result = subprocess.run(  # noqa: PLW1510 - the return code is the result
            [
                "node",
                "node_modules/@playwright/test/cli.js",
                "test",
                "--config",
                "playwright.vscode.connected.config.ts",
                "--output",
                str(root / "work/blueprint-chrome-results"),
                "blueprint-improve.spec.ts",
            ],
            cwd=root / "frontend",
            env=env,
        ).returncode
    finally:
        for p in processes:
            p.terminate()
        for p in processes:
            try:
                p.wait(timeout=25)
            except subprocess.TimeoutExpired:
                p.kill()
                p.wait()
        phase2_db.assert_container(values)
        owned = subprocess.check_output(
            [
                "docker",
                "ps",
                "-aq",
                "--filter",
                f"label=codespy.sandbox.marker={marker}",
            ],
            text=True,
        ).split()
        if owned:
            subprocess.run(["docker", "rm", "-f", *owned], check=True)
        phase2_db.compose(values, "down")
    sys.exit(result)
