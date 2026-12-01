# ruff: noqa: E501
"""The knowledge graph over a really published analysis run (current schema head, owned database)."""

import io
import os
import zipfile
from uuid import uuid4

import httpx
import pytest
from app.api.application import ApiSettings, ApplicationPorts, create_app
from app.contracts.knowledge_graph import (
    KgImpactQueryV1,
    KgNeighborsQueryV1,
    KgOutlineQueryV1,
    KgOverviewQueryV1,
    KgSearchQueryV1,
    KgSymbolQueryV1,
)
from app.domain.errors import ScopeViolation
from app.domain.scope import OrgRole, TenantContext
from app.security.sessions import SessionService
from app.services.knowledge_graph.ids import symbol_id
from app.services.knowledge_graph.service import KnowledgeGraphService, NoPublishedGraphError
from app.services.structural_finalization import StructuralFinalizer
from app.workers.operations.analyze_structure import StructuralAnalysisOperation
from sqlalchemy import text

from tests.phase3.integration.test_structural_publication import FixtureRunner, structural

pytestmark = pytest.mark.skipif(
    os.environ.get("CODESPY_TEST_SCHEMA_TARGET") != "head",
    reason="requires the current schema head",
)

SOURCES = {
    "pkg/__init__.py": b"",
    "pkg/b.py": b"def g():\n    return 1\n\n\ndef h():\n    return 2\n",
    "pkg/a.py": b"from pkg.b import g, h\n\n\nclass C:\n    def m(self):\n        return g()\n\n\ndef f():\n    return g() + h()\n",
    "tests/test_a.py": b"from pkg.a import f\n\n\ndef test_f():\n    assert f() == 3\n",
}


def archive() -> bytes:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as z:
        for name, data in SOURCES.items():
            z.writestr(name, data)
    return buffer.getvalue()


async def published(factory, tmp_path, monkeypatch):
    import tests.phase2.integration.test_submission_ingestion as ingestion

    monkeypatch.setattr(ingestion, "zip_bytes", archive)
    ctx, spec, _job, lease, store = await structural(factory, tmp_path)
    finalizer = StructuralFinalizer(factory, store)
    await StructuralAnalysisOperation(factory, store, finalizer, FixtureRunner()).execute(lease)
    return ctx, spec


async def test_a_published_run_answers_every_operation(factory, tmp_path, monkeypatch):
    ctx, spec = await published(factory, tmp_path, monkeypatch)
    kg = KnowledgeGraphService(factory)
    repo, snap = spec.repository_id, spec.snapshot_id

    overview = await kg.query(ctx, repo, snap, KgOverviewQueryV1())
    assert overview.summary["nodes_module"] >= 3 and overview.summary["call_sites"] >= 3
    assert not overview.truncated

    found = await kg.query(ctx, repo, snap, KgSearchQueryV1(text="g"))
    assert found.nodes and found.nodes[0].name == "g"  # an exact name ranks first
    prefix = await kg.query(ctx, repo, snap, KgSearchQueryV1(text="tes", kinds=["function"]))
    assert [n.name for n in prefix.nodes] == ["test_f"]
    by_path = await kg.query(ctx, repo, snap, KgSearchQueryV1(text="pkg/b"))
    assert any(n.file_path == "pkg/b.py" for n in by_path.nodes)

    g = next(n for n in found.nodes if n.name == "g")
    assert g.id == symbol_id(g.qualified_name, "pkg/b.py")
    symbol = await kg.query(ctx, repo, snap, KgSymbolQueryV1(id=g.id))
    assert symbol.nodes[0].id == g.id and symbol.nodes[0].evidence.range

    callers = await kg.query(
        ctx, repo, snap, KgNeighborsQueryV1(id=g.id, edge_kinds=["calls"], direction="in")
    )
    assert {n.name for n in callers.nodes} >= {"g", "f", "m"}
    assert all(
        e.evidence.evidence_id for e in callers.edges
    )  # each cites its stored evidence record

    impact = await kg.query(ctx, repo, snap, KgImpactQueryV1(id=g.id))
    assert {"f", "m"} <= {n.name for n in impact.nodes}
    assert impact.summary["tests"] >= 1  # test_f reaches g through f

    outline = await kg.query(ctx, repo, snap, KgOutlineQueryV1(path="pkg/a.py"))
    assert [n.name for n in outline.nodes][:2] == ["a", "C"]


async def test_another_organisation_and_an_unknown_node_get_nothing(factory, tmp_path, monkeypatch):
    ctx, spec = await published(factory, tmp_path, monkeypatch)
    kg = KnowledgeGraphService(factory)
    stranger = TenantContext(org_id=uuid4(), principal_id=uuid4(), role=OrgRole.OWNER)
    with pytest.raises(ScopeViolation):
        await kg.query(stranger, spec.repository_id, spec.snapshot_id, KgOverviewQueryV1())
    with pytest.raises(ScopeViolation):
        await kg.query(
            ctx, spec.repository_id, spec.snapshot_id, KgSymbolQueryV1(id="sym:nope@x.py")
        )


async def test_a_second_organisation_is_refused_on_every_operation_and_source(
    factory, tmp_path, monkeypatch
):
    from app.contracts.knowledge_graph import (
        KgEntrypointsQueryV1,
        KgFeatureQueryV1,
        KgPathQueryV1,
        KgRepoMapQueryV1,
    )

    ctx, spec = await published(factory, tmp_path, monkeypatch)
    kg = KnowledgeGraphService(factory)
    stranger = TenantContext(org_id=uuid4(), principal_id=uuid4(), role=OrgRole.OWNER)
    queries = [
        KgSearchQueryV1(text="g"),
        KgSymbolQueryV1(id="sym:g@pkg/b.py"),
        KgNeighborsQueryV1(id="sym:g@pkg/b.py"),
        KgPathQueryV1(source="sym:f@pkg/a.py", target="sym:g@pkg/b.py"),
        KgImpactQueryV1(id="sym:g@pkg/b.py"),
        KgOverviewQueryV1(),
        KgRepoMapQueryV1(),
        KgFeatureQueryV1(),
        KgEntrypointsQueryV1(),
        KgOutlineQueryV1(path="pkg/b.py"),
    ]
    for source in ("auto", "structural", "facts"):
        for query in queries:
            with pytest.raises(ScopeViolation):
                await kg.query(stranger, spec.repository_id, spec.snapshot_id, query, source=source)
    # the owner of the data still reads it, so the refusal is about the organisation
    assert (await kg.query(ctx, spec.repository_id, spec.snapshot_id, KgOverviewQueryV1())).summary


async def test_a_snapshot_without_a_published_run_has_no_graph(factory, tmp_path):
    ctx, spec, _job, _lease, _store = await structural(
        factory, tmp_path
    )  # specified, never analysed
    with pytest.raises(NoPublishedGraphError):
        await KnowledgeGraphService(factory).query(
            ctx, spec.repository_id, spec.snapshot_id, KgOverviewQueryV1()
        )


async def test_name_search_is_index_scoped_and_the_name_indexes_exist(
    factory, tmp_path, monkeypatch
):
    ctx, spec = await published(factory, tmp_path, monkeypatch)
    async with factory() as s, s.begin():
        defined = {
            r[0]: r[1]
            for r in await s.execute(
                text("select indexname, indexdef from pg_indexes where tablename = 'cpg_nodes'")
            )
        }
        assert "lower(symbol_name) text_pattern_ops" in defined["ix_cpg_nodes_name"]
        assert "lower(qualified_name) text_pattern_ops" in defined["ix_cpg_nodes_qualified"]
        run = await s.scalar(
            text("select run_id from structural_reports where snapshot_id = :s limit 1"),
            {"s": spec.snapshot_id},
        )
        await s.execute(text("set local enable_seqscan = off"))
        plan = "\n".join(
            r[0]
            for r in await s.execute(
                text(
                    "explain select local_id from cpg_nodes where org_id = :o and snapshot_id = :s "
                    "and run_id = :r and lower(symbol_name) like 'te%'"
                ),
                {"o": ctx.org_id, "s": spec.snapshot_id, "r": run},
            )
        )
    assert "Seq Scan" not in plan and "Index Cond" in plan and "run_id" in plan, plan


async def test_the_http_route_answers_and_refuses(factory, tmp_path, monkeypatch):
    from tests.agent.journey.support import LOG, build_world

    ctx, spec = await published(factory, tmp_path, monkeypatch)

    async def ready():
        return True

    app = create_app(
        ApiSettings(environment="test", auth_mode="local_fixture", origin="http://testserver"),
        ApplicationPorts(factory, None, ctx, readiness=ready, agent_event_cipher=LOG.cipher),
    )
    issued = await SessionService(factory).issue(ctx.principal_id)
    base = f"/api/v1/repositories/{spec.repository_id}/snapshots/{spec.snapshot_id}/graph"
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app),
        base_url="http://testserver",
        cookies={"codespy_dev": issued.token},
    ) as client:
        ok = await client.get(f"{base}/overview")
        assert ok.status_code == 200 and ok.json()["operation"] == "overview"
        search = await client.get(f"{base}/search", params={"q": "g", "kind": ["function"]})
        assert search.status_code == 200 and search.json()["nodes"][0]["name"] == "g"
        assert (await client.get(f"{base}/nonsense")).status_code == 422
        assert (await client.get(f"{base}/search")).status_code == 422  # a search needs text
        assert (
            await client.get(f"{base}/symbol", params={"id": "sym:nope@x.py"})
        ).status_code == 404
    assert build_world  # imported so the journey support module is known to be importable here


async def facts_published(factory, tmp_path, monkeypatch, files):
    import tests.phase2.integration.test_submission_ingestion as ingestion
    from tests.ast_facts.test_ast_facts_publication import facts_job, operations

    def go_archive() -> bytes:
        buffer = io.BytesIO()
        with zipfile.ZipFile(buffer, "w") as z:
            for name, data in files.items():
                z.writestr(name, data)
        return buffer.getvalue()

    monkeypatch.setattr(ingestion, "zip_bytes", go_archive)
    ctx, spec, _job, lease, store = await facts_job(factory, tmp_path)
    await operations(factory, store)[2].execute(lease)
    return ctx, spec


JS_FILES = {  # the fixture admits with the first policy, which carries JavaScript
    "lib/db.js": b"function find(id) { return id; }\nmodule.exports = { find };\n",
    "lib/svc.js": b"const db = require('./db');\nfunction load(id) {\n  return db.find(id);\n}\nfunction other() { return load(1) + parseInt('2'); }\nmodule.exports = { load };\n",
}


async def test_a_snapshot_with_only_facts_answers_from_the_facts_graph(
    factory, tmp_path, monkeypatch
):
    ctx, spec = await facts_published(factory, tmp_path, monkeypatch, JS_FILES)
    kg = KnowledgeGraphService(factory)
    repo, snap = spec.repository_id, spec.snapshot_id
    overview = await kg.query(ctx, repo, snap, KgOverviewQueryV1())
    assert overview.source == "facts" and overview.summary["nodes_module"] == 2
    assert overview.summary["call_sites"] == 4
    found = await kg.query(ctx, repo, snap, KgSearchQueryV1(text="find"))
    assert found.source == "facts" and found.nodes[0].name == "find"
    callers = await kg.query(
        ctx,
        repo,
        snap,
        KgNeighborsQueryV1(id=found.nodes[0].id, edge_kinds=["calls"], direction="in"),
    )
    assert {n.name for n in callers.nodes} == {"find", "load"}
    impact = await kg.query(ctx, repo, snap, KgImpactQueryV1(id=found.nodes[0].id))
    assert {n.name for n in impact.nodes} == {"find", "load", "other"}
    with pytest.raises(NoPublishedGraphError):  # there is no structural run to ask for
        await kg.query(ctx, repo, snap, KgOverviewQueryV1(), source="structural")
    stranger = TenantContext(org_id=uuid4(), principal_id=uuid4(), role=OrgRole.OWNER)
    with pytest.raises(ScopeViolation):
        await kg.query(stranger, repo, snap, KgOverviewQueryV1(), source="facts")


async def test_the_route_takes_a_source_and_refuses_a_wrong_one(factory, tmp_path, monkeypatch):
    from tests.agent.journey.support import LOG

    ctx, spec = await facts_published(factory, tmp_path, monkeypatch, JS_FILES)

    async def ready():
        return True

    app = create_app(
        ApiSettings(environment="test", auth_mode="local_fixture", origin="http://testserver"),
        ApplicationPorts(factory, None, ctx, readiness=ready, agent_event_cipher=LOG.cipher),
    )
    issued = await SessionService(factory).issue(ctx.principal_id)
    base = f"/api/v1/repositories/{spec.repository_id}/snapshots/{spec.snapshot_id}/graph"
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app),
        base_url="http://testserver",
        cookies={"codespy_dev": issued.token},
    ) as client:
        auto = await client.get(f"{base}/overview")
        assert auto.status_code == 200 and auto.json()["source"] == "facts"
        assert (
            await client.get(f"{base}/overview", params={"source": "structural"})
        ).status_code == 404
        assert (await client.get(f"{base}/overview", params={"source": "other"})).status_code == 422


async def test_a_stored_scip_index_makes_the_graph_precise_and_is_tenant_scoped(
    factory, tmp_path, monkeypatch
):
    from tests.knowledge_graph.test_scip_import import FILES, HELPER_ONE, SOURCES, precise

    ctx, spec = await facts_published(
        factory, tmp_path, monkeypatch, {p: s.encode() for p, (_l, s) in FILES.items()}
    )
    kg = KnowledgeGraphService(factory)
    repo, snap = spec.repository_id, spec.snapshot_id
    run = symbol_id("main.run", "main.js")
    before = await kg.query(
        ctx, repo, snap, KgNeighborsQueryV1(id=run, edge_kinds=["calls"], direction="out")
    )
    assert {e.resolution for e in before.edges} == {"ambiguous"}  # two helpers, no way to choose

    stranger = TenantContext(org_id=uuid4(), principal_id=uuid4(), role=OrgRole.OWNER)
    with pytest.raises(ScopeViolation):
        await kg.import_scip(stranger, repo, snap, precise(), SOURCES)

    assert await kg.import_scip(ctx, repo, snap, precise(), SOURCES) == 1
    assert (
        await kg.import_scip(ctx, repo, snap, precise(), SOURCES) == 0
    )  # the same index is stored once
    after = await kg.query(
        ctx, repo, snap, KgNeighborsQueryV1(id=run, edge_kinds=["calls"], direction="out")
    )
    assert [(e.target, e.resolution, e.basis) for e in after.edges] == [
        (symbol_id("a.one.helper", "a/one.js"), "resolved", "observed")
    ]
    assert after.edges[0].properties["provider"] == "scip:scip-typescript" and HELPER_ONE
    async with factory() as s, s.begin():
        with pytest.raises(Exception, match=r"immutable|reject|not allowed|append"):
            await s.execute(text("update precise_edges set tool = 'x'"))


async def test_the_analysis_job_runs_the_precise_lane_after_publication_and_survives_its_failure(
    factory, tmp_path, monkeypatch
):
    from app.analyzers.scip_index import ScipRunError
    from app.services.ast_finalization import AstFactsFinalizer
    from app.services.jobs import JobService
    from app.services.knowledge_graph.scip_lane import ScipLane
    from app.workers.operations.ast_facts import AstFactsOperation

    import tests.phase2.integration.test_submission_ingestion as ingestion
    from tests.ast_facts.test_ast_facts_publication import FixtureRunner, facts_job
    from tests.knowledge_graph.test_scip_import import FILES, precise

    def go_archive() -> bytes:
        buffer = io.BytesIO()
        with zipfile.ZipFile(buffer, "w") as z:
            for name, (_lang, text_) in FILES.items():
                z.writestr(name, text_)
        return buffer.getvalue()

    monkeypatch.setattr(ingestion, "zip_bytes", go_archive)

    class Indexing(FixtureRunner):
        calls = 0
        fail = False

        async def index_scip(self, source, root):
            Indexing.calls += 1
            if Indexing.fail:
                raise ScipRunError("indexer_failed")
            return precise()

    ctx, spec, job, lease, store = await facts_job(factory, tmp_path, key="scip-ok")
    runner = Indexing()
    kg = KnowledgeGraphService(factory)
    operation = AstFactsOperation(
        factory, store, AstFactsFinalizer(factory, store), runner, ScipLane(kg, runner)
    )
    await operation.execute(lease)
    assert (await JobService(factory).get(ctx, job.id)).state == "succeeded" and Indexing.calls == 1
    run = symbol_id("main.run", "main.js")
    result = await kg.query(
        ctx,
        spec.repository_id,
        spec.snapshot_id,
        KgNeighborsQueryV1(id=run, edge_kinds=["calls"], direction="out"),
    )
    assert [(e.resolution, e.basis) for e in result.edges] == [("resolved", "observed")]

    ctx2, spec2, job2, lease2, store2 = await facts_job(
        factory, tmp_path / "second", key="scip-fail"
    )
    Indexing.fail = True
    broken = AstFactsOperation(
        factory, store2, AstFactsFinalizer(factory, store2), runner, ScipLane(kg, runner)
    )
    await broken.execute(lease2)  # the lane fails; the analysis still publishes
    assert (await JobService(factory).get(ctx2, job2.id)).state == "succeeded"
    heuristic = await kg.query(
        ctx2,
        spec2.repository_id,
        spec2.snapshot_id,
        KgNeighborsQueryV1(id=run, edge_kinds=["calls"], direction="out"),
    )
    assert {e.resolution for e in heuristic.edges} == {"ambiguous"}
