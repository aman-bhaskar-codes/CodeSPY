"""A binary archive goes over HTTP end to end: reserve, upload, admit under V5, analyse, read."""

import os

import httpx
import pytest
from app.adapters.queue.memory import MemoryQueue
from app.adapters.storage.local import LocalObjectStore
from app.admission.zip_inventory import inspect_zip_bytes
from app.api.application import ApiSettings, ApplicationPorts, create_app
from app.contracts.ingestion import AdmissionPolicyV1, AdmissionPolicyV5
from app.models.phase2_tables import PHASE2_TABLES
from app.settings import ServiceSettings
from app.source_read.extract import read_admitted_entry
from app.worker_main import build_worker
from app.workers.dispatcher import OutboxDispatcher
from scripts.phase1_fixture import scenario
from sqlalchemy import insert

from tests.ast_facts.test_binary_facts_publication import BACKEND, FixtureRunner, archive
from tests.phase3.fixtures import binaries

pytestmark = pytest.mark.skipif(
    os.environ.get("CODESPY_TEST_SCHEMA_TARGET") != "head",
    reason="requires the current schema head",
)

IMAGE = "sha256:" + "a" * 64
TOOLCHAIN = "a" * 64


class FixtureAdmission:
    """Stands in for the admission container: the same inventory code, run in process."""

    async def inspect_stream(self, stream, selected, policy, **_):
        data = b""
        async for chunk in stream:
            data += chunk
        return inspect_zip_bytes(data, policy)


class StoreReader:
    """Reads a file out of the admitted archive in the object store (no isolation, test only)."""

    def __init__(self, store):
        self.store = store

    async def read(self, request):
        data = b""
        async for chunk in self.store.open_verified(request.archive):
            data += chunk
        return read_admitted_entry(
            data,
            path=request.path,
            sha256=request.sha256,
            size_bytes=request.size_bytes,
            strip_root=request.strip_root,
        )


async def api(factory, tmp_path, policy):
    _, ctx, snap, _, _ = await scenario(factory)
    async with factory() as s, s.begin():
        await s.execute(
            insert(PHASE2_TABLES["repository_grants"]).values(
                org_id=ctx.org_id,
                repository_id=snap.repository_id,
                principal_id=ctx.principal_id,
                permission="write",
            )
        )
        await s.execute(insert(PHASE2_TABLES["org_work_limits"]).values(org_id=ctx.org_id))

    async def ready():
        return True

    store = LocalObjectStore(tmp_path / "objects")
    app = create_app(
        ApiSettings(
            environment="test",
            auth_mode="local_fixture",
            origin="http://testserver",
            structural_enabled=True,
            structural_toolchain_hash=TOOLCHAIN,
        ),
        ApplicationPorts(
            factory=factory,
            store=store,
            fixture_context=ctx,
            readiness=ready,
            admission_policy=policy,
            source_reader=StoreReader(store),
        ),
    )
    return app, snap.repository_id, store


async def drain(factory, parts, queue):
    assert await OutboxDispatcher(factory, queue).dispatch_once() >= 1
    while deliveries := await queue.receive(1, wait_seconds=0):
        await parts.runtime.handle(deliveries[0])


async def test_a_binary_archive_uploaded_over_http_is_admitted_analysed_and_readable(
    factory, tmp_path, monkeypatch
):
    monkeypatch.setenv("PYTHONPATH", BACKEND)
    app, repo, store = await api(factory, tmp_path, AdmissionPolicyV5())
    queue = MemoryQueue()
    parts = build_worker(
        ServiceSettings(
            _env_file=None,
            worker_operations="admission,analysis",
            admission_image=IMAGE,
            analysis_image=IMAGE,
            analysis_toolchain_hash=TOOLCHAIN,
        ),
        factory,
        store=store,
        queue=queue,
        runner=FixtureAdmission(),
        analysis_runner=FixtureRunner(),
    )
    body = archive()
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://testserver"
    ) as client:
        token = (await client.get("/api/v1/session")).json()["csrf_token"]

        def headers(key):
            return {"Origin": "http://testserver", "X-CSRF-Token": token, "Idempotency-Key": key}

        reserved = await client.post(
            f"/api/v1/repositories/{repo}/uploads",
            json={"repository_id": str(repo), "filename": "tool.zip", "declared_size": len(body)},
            headers=headers("bin-upload"),
        )
        assert reserved.status_code == 201, reserved.text
        sid = reserved.json()["id"]
        uploaded = await client.put(
            f"/api/v1/submissions/{sid}/content",
            content=body,
            headers={**headers("bin-upload"), "Content-Type": "application/zip"},
        )
        assert uploaded.status_code == 202, uploaded.text
        await drain(factory, parts, queue)
        record = (await client.get(f"/api/v1/submissions/{sid}")).json()
        assert record["state"] == "admitted" and record["snapshot_id"], record
        snapshot = record["snapshot_id"]

        accepted = await client.post(
            f"/api/v1/repositories/{repo}/binary-facts",
            json={"snapshot_id": snapshot},
            headers=headers("bin-analyse"),
        )
        assert accepted.status_code == 202, accepted.text
        await drain(factory, parts, queue)
        job = (await client.get(accepted.json()["status_url"])).json()
        assert job["state"] == "succeeded", job

        base = f"/api/v1/repositories/{repo}/snapshots/{snapshot}/binary-facts"
        summary = (await client.get(base)).json()
        assert summary["files"] == 2 and summary["formats"] == {"elf": 1, "pe": 1}
        files = (await client.get(base + "/files")).json()
        assert [i["path"] for i in files["items"]] == ["bin/tool", "bin/tool.exe"]

        elf = files["items"][0]["file_id"]
        facts = (await client.get(f"{base}/files/{elf}/strings")).json()
        assert facts["total"] >= 1
        view = await client.get(f"{base}/files/{elf}/bytes?offset=0&length=4096")
        assert view.status_code == 200, view.text
        window = view.json()
        kinds = {s["kind"] for s in window["segments"]}
        assert "header" in kinds and "code" in kinds
        assert window["total_size"] == len(binaries.elf64())
        # No byte of a masked segment is sent, and no extracted string's bytes are in a segment.
        assert all(s["hex"] is None for s in window["segments"] if s["kind"] == "masked")
        shown = "".join(s["hex"] or "" for s in window["segments"])
        assert shown and bytes.fromhex(shown) in binaries.elf64()
        masked = [s for s in window["segments"] if s["kind"] == "masked"]
        for string in facts["items"]:
            start = string["region"]["file_offset"]
            end = start + string["region"]["length"]
            assert any(m["offset"] <= start and end <= m["offset"] + m["length"] for m in masked)
        assert (await client.get(f"{base}/files/{elf}/bytes?length=0")).status_code == 422
        other = "00000000-0000-4000-8000-000000000000"
        assert (await client.get(f"{base}/files/{other}/bytes")).status_code == 404


async def test_the_default_policy_does_not_admit_the_binaries_in_the_same_archive():
    body = archive()
    v1 = inspect_zip_bytes(body, AdmissionPolicyV1())
    v5 = inspect_zip_bytes(body, AdmissionPolicyV5())
    eligible = lambda m: {f.path for f in m.entries if f.eligible}  # noqa: E731
    assert not {"bin/tool", "bin/tool.exe"} & eligible(v1)
    assert {"bin/tool", "bin/tool.exe"} <= eligible(v5)
