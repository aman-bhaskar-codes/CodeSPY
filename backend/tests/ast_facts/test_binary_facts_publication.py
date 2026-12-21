"""Real current-head transactions for binary facts; only the container transport is substituted."""

import io
import os
import zipfile
from pathlib import Path
from uuid import UUID

import pytest
from app.admission.zip_inventory import inspect_zip_bytes
from app.analyzers.binary_pipeline import analyze_binaries
from app.contracts.ingestion import AdmissionPolicyV5
from app.contracts.jobs import AttemptLeaseV2
from app.contracts.structure import AnalysisConfigV1
from app.domain.errors import DuplicateConflict, ScopeViolation
from app.models.phase3_tables import binary_file_facts, bundle_file_facts
from app.services import binary_reads
from app.services.binary_finalization import BinaryFactsFinalizer
from app.services.job_finalization import JobFinalizer
from app.services.jobs import JobService
from app.services.structural_analysis import StructuralAnalysisService
from app.services.submissions import SubmissionService
from app.workers.operations.ast_facts import ProfileDispatchOperation
from app.workers.operations.binary_facts import BinaryFactsOperation
from sqlalchemy import func, select, text
from sqlalchemy.exc import DBAPIError

from tests.phase2.integration import test_submission_ingestion as submission
from tests.phase3.fixtures import binaries

BACKEND = str(Path(__file__).resolve().parents[2])

pytestmark = pytest.mark.skipif(
    os.environ.get("CODESPY_TEST_SCHEMA_TARGET") != "head",
    reason="requires the current schema head",
)


BUNDLE = (
    b"(()=>{var __webpack_require__={};fetch('https://api.example.com/v1');eval(x);})();\n"
    b"//# sourceMappingURL=app.js.map\n"
)


def archive() -> bytes:
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as z:
        z.writestr("bin/tool", binaries.elf64())
        z.writestr("bin/tool.exe", binaries.pe64())
        z.writestr("README.md", b"# hi\n")
        z.writestr("dist/app.js", BUNDLE)
    return out.getvalue()


class FixtureRunner:
    async def analyze_binaries(self, source, root):
        return analyze_binaries(source, root)


async def admitted_v5(factory, tmp_path, monkeypatch):
    monkeypatch.setattr(submission, "zip_bytes", archive)
    monkeypatch.setattr(
        submission,
        "SubmissionService",
        lambda f, st: SubmissionService(f, st, policy=AdmissionPolicyV5()),
    )
    svc, ctx, _, sub, body, store = await submission.submission_scenario(factory, tmp_path)
    uploaded = await svc.write_content(ctx, sub.id, submission.chunks(body))
    lease = await JobService(factory).claim(ctx.org_id, uploaded.job_id, 1, "admission")
    assert isinstance(lease, AttemptLeaseV2)
    finalizer = JobFinalizer(factory, store)
    prepared = await finalizer.prepare_admission(
        lease, inspect_zip_bytes(body, AdmissionPolicyV5())
    )
    result = await finalizer.finish_admission(lease, prepared)
    return ctx, result.snapshot_id, sub.repository_id, store


async def binary_job(factory, tmp_path, monkeypatch, key="binary"):
    monkeypatch.setenv("PYTHONPATH", BACKEND)
    ctx, snapshot, repo, store = await admitted_v5(factory, tmp_path, monkeypatch)
    config = AnalysisConfigV1(toolchain_hash="a" * 64, adapters=("binary_facts",))
    spec, job = await StructuralAnalysisService(factory).create_analysis_spec(
        ctx, repo, snapshot, config, key
    )
    lease = await JobService(factory).claim(ctx.org_id, job.id, 1, "binary-worker")
    assert lease.run_ref is not None
    return ctx, spec, job, lease, store


def operation(factory, store):
    return BinaryFactsOperation(
        factory, store, BinaryFactsFinalizer(factory, store), FixtureRunner()
    )


async def test_binary_facts_publish_atomically_and_reads_are_scoped(factory, tmp_path, monkeypatch):
    ctx, spec, job, lease, store = await binary_job(factory, tmp_path, monkeypatch)
    facts = await operation(factory, store).execute(lease)
    assert sorted(f.path for f in facts) == ["bin/tool", "bin/tool.exe"]
    public = await JobService(factory).get(ctx, job.id)
    assert public.state == "succeeded" and public.result_run_id == lease.run_ref.run_id
    async with factory() as s:
        assert await s.scalar(select(func.count()).select_from(binary_file_facts)) == 2
        found = await binary_reads.summary(
            s, ctx.org_id, ctx.principal_id, spec.repository_id, spec.snapshot_id
        )
        assert found and found.files == 2 and found.formats == {"elf": 1, "pe": 1}
        page = await binary_reads.files_page(
            s, ctx.org_id, ctx.principal_id, spec.repository_id, spec.snapshot_id, None, 1
        )
        assert page and [i.path for i in page.items] == ["bin/tool"] and page.next_after
        elf = page.items[0]
        view = await binary_reads.overview(
            s, ctx.org_id, ctx.principal_id, spec.repository_id, spec.snapshot_id, elf.file_id
        )
        assert view and view.counts["sections"] == 3 and view.bits == 64
        strings = await binary_reads.part_page(
            s,
            ctx.org_id,
            ctx.principal_id,
            spec.repository_id,
            spec.snapshot_id,
            elf.file_id,
            "strings",
            0,
            2,
        )
        assert (
            strings and len(strings.items) == 2 and strings.total >= 3 and strings.next_offset == 2
        )


async def test_published_binary_facts_are_immutable(factory, tmp_path, monkeypatch):
    _, _, _, lease, store = await binary_job(factory, tmp_path, monkeypatch)
    await operation(factory, store).execute(lease)
    async with factory() as s:
        with pytest.raises(DBAPIError):
            await s.execute(text("UPDATE binary_file_facts SET status='partial'"))
        await s.rollback()
        with pytest.raises(DBAPIError):
            await s.execute(text("DELETE FROM binary_file_facts"))


async def test_other_tenants_cannot_read_binary_facts(factory, tmp_path, monkeypatch):
    from scripts.phase1_fixture import scenario

    _, spec, _, lease, store = await binary_job(factory, tmp_path, monkeypatch)
    await operation(factory, store).execute(lease)
    _, other, *_ = await scenario(factory)
    async with factory() as s:
        with pytest.raises(ScopeViolation):
            await binary_reads.summary(
                s, other.org_id, other.principal_id, spec.repository_id, spec.snapshot_id
            )


async def test_the_database_refuses_binary_facts_for_a_structural_spec(
    factory, tmp_path, monkeypatch
):
    monkeypatch.setenv("PYTHONPATH", BACKEND)
    ctx, snapshot, repo, store = await admitted_v5(factory, tmp_path, monkeypatch)
    config = AnalysisConfigV1(toolchain_hash="a" * 64)  # no binary_facts adapter
    _, job = await StructuralAnalysisService(factory).create_analysis_spec(
        ctx, repo, snapshot, config, "structural"
    )
    lease = await JobService(factory).claim(ctx.org_id, job.id, 1, "worker")
    with pytest.raises(DuplicateConflict):
        await operation(factory, store).execute(lease)


async def test_dispatch_routes_binary_jobs_and_refuses_when_unconfigured(
    factory, tmp_path, monkeypatch
):
    _, _, _, lease, store = await binary_job(factory, tmp_path, monkeypatch)
    ops = operation(factory, store)
    unconfigured = ProfileDispatchOperation(factory, None, None)
    with pytest.raises(DuplicateConflict):
        await unconfigured.execute(lease)
    configured = ProfileDispatchOperation(factory, None, None, binary=ops)
    assert len(await configured.execute(lease)) == 2


async def test_migration_downgrade_refused_with_history(factory, db_values, tmp_path, monkeypatch):
    from scripts import phase2_db as harness

    from tests.usage_cleanup import clear_usage_ledger

    _, _, _, lease, store = await binary_job(factory, tmp_path, monkeypatch)
    await operation(factory, store).execute(lease)
    await clear_usage_ledger(factory)  # the ledger's own guard would refuse first
    with pytest.raises(Exception, match=r"(bundle|binary) facts history must be preserved"):
        harness.migrate(
            db_values,
            db_values["CODESPY_TEST_DATABASE"],
            "0062_user_preferences",
            downgrade=True,
        )


async def test_the_report_is_built_from_published_facts(factory, tmp_path, monkeypatch):
    from app.analyzers.binary.report import render_markdown

    ctx, spec, _, lease, store = await binary_job(factory, tmp_path, monkeypatch)
    await operation(factory, store).execute(lease)
    async with factory() as s:
        built = await binary_reads.report(
            s, ctx.org_id, ctx.principal_id, spec.repository_id, spec.snapshot_id
        )
    assert built and built.coverage.files == 2
    markdown = render_markdown(built)
    assert "2 binary files were analyzed: 1 ELF, 1 PE, 0 Mach-O" in markdown
    assert "AKIAIOSFODNN7EXAMPLE" not in markdown


async def test_a_session_reads_the_published_facts_through_the_agent_tools(
    factory, tmp_path, monkeypatch
):
    import json
    from uuid import UUID

    from app.services.agent.tools.base import ToolContext
    from app.services.agent.tools.binary_tools import binary_tools
    from app.services.binary_agent_port import BoundBinaryFacts

    ctx, spec, _, lease, store = await binary_job(factory, tmp_path, monkeypatch)
    port = BoundBinaryFacts(factory, ctx, spec.repository_id, spec.snapshot_id)
    assert await port.files() == []  # nothing is published yet
    await operation(factory, store).execute(lease)
    fresh = BoundBinaryFacts(factory, ctx, spec.repository_id, spec.snapshot_id)
    tool = next(t for t in binary_tools() if t.name == "binary_files")
    out = await tool.run(
        ToolContext(sandbox=None, handle=None, binary=fresh),  # type: ignore[arg-type]
        tool.args_model.model_validate_json(json.dumps({})),
    )
    assert out.status == "ok" and "elf/x86_64" in out.content and "pe/x86_64" in out.content
    other = BoundBinaryFacts(factory, ctx, spec.repository_id, UUID(int=99))
    assert await other.files() == []  # another snapshot sees nothing


async def test_js_bundles_publish_with_the_binaries_and_read_back(factory, tmp_path, monkeypatch):
    from app.services import bundle_reads

    ctx, spec, _, lease, store = await binary_job(factory, tmp_path, monkeypatch)
    await operation(factory, store).execute(lease)
    async with factory() as s:
        assert await s.scalar(select(func.count()).select_from(bundle_file_facts)) == 1
        listing = await bundle_reads.bundles(
            s, ctx.org_id, ctx.principal_id, spec.repository_id, spec.snapshot_id
        )
        assert listing and [i.path for i in listing.items] == ["dist/app.js"]
        item = listing.items[0]
        assert item.bundler == "webpack" and item.source_map_kind == "external"
        assert item.hosts == 1 and item.capabilities == 2
        full = await bundle_reads.bundle(
            s, ctx.org_id, ctx.principal_id, spec.repository_id, spec.snapshot_id, item.file_id
        )
        assert full and full.hosts[0].host == "api.example.com"
        assert full.source_map.reference == "app.js.map"
        rep = await binary_reads.report(
            s, ctx.org_id, ctx.principal_id, spec.repository_id, spec.snapshot_id
        )
        assert rep and rep.coverage.bundles == 1
        assert any(sec.name == "bundles" for sec in rep.sections)
        with pytest.raises(DBAPIError):
            await s.execute(text("UPDATE bundle_file_facts SET minified = NOT minified"))
        await s.rollback()
        other = await bundle_reads.bundles(
            s, ctx.org_id, ctx.principal_id, spec.repository_id, UUID(int=9)
        )
        assert other is None
