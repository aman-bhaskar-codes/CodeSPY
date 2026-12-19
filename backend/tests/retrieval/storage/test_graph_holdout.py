"""Paired PostgreSQL retrieval benchmark on a separate, owned Python repository."""

import io
import json
import zipfile
from statistics import mean, median, quantiles
from time import perf_counter_ns

from app.admission.zip_inventory import inspect_zip_bytes
from app.contracts.ingestion import AdmissionPolicyV1
from app.contracts.search import HybridSearchRequestV1, SearchScopeV1
from app.contracts.structure import AnalysisConfigV1
from app.indexing.receipt import _issue
from app.repositories.index_repository import IndexRepository
from app.services.analysis_sources import locate_source
from app.services.architecture_blueprint import render_blueprint
from app.services.architecture_reports import ArchitectureReportService
from app.services.hybrid_search import HybridSearchService
from app.services.index_publication import IndexFinalizer
from app.services.job_finalization import JobFinalizer
from app.services.jobs import JobService
from app.services.knowledge_graph.service import KnowledgeGraphService
from app.services.structural_analysis import StructuralAnalysisService

from tests.ast_facts.test_architecture_report_service import config_for, publish_shards
from tests.ast_facts.test_ast_facts_publication import operations
from tests.phase2.integration.test_submission_ingestion import chunks, submission_scenario
from tests.retrieval.storage.test_index_jobs import service
from tests.retrieval.unit.test_index_contracts import chunk, config, draft

FILES = {
    "pyproject.toml": '[project]\nname = "delivery"\nversion = "0.1.0"\n',
    "delivery/__init__.py": "",
    "delivery/entry.py": (
        "from delivery.booking import reserve\n\ndef book_delivery():\n    return reserve()\n"
    ),
    "delivery/booking.py": (
        "from delivery.quotes import estimate\n\ndef reserve():\n    return estimate()\n"
    ),
    "delivery/quotes.py": "def estimate():\n    return 25\n",
    "delivery/audit.py": "def record_event():\n    return 'recorded'\n",
    "tests/test_entry.py": (
        "from delivery.entry import book_delivery\n\ndef test_booking():\n"
        "    assert book_delivery() == 25\n"
    ),
    "README.md": "# Delivery\nThe retired workflow used invoice reconciliation.\n",
}
CASES = (
    ("book_delivery", {"delivery/entry.py", "delivery/booking.py", "tests/test_entry.py"}),
    ("reserve", {"delivery/booking.py", "delivery/quotes.py", "delivery/entry.py"}),
    ("estimate", {"delivery/quotes.py", "delivery/booking.py"}),
    ("test_booking", {"tests/test_entry.py", "delivery/entry.py"}),
    ("record_event", {"delivery/audit.py"}),
    ("recorded", {"delivery/audit.py"}),
    ("invoice reconciliation", {"README.md"}),
    ("25", {"delivery/quotes.py", "tests/test_entry.py"}),
    ("generate_packing_slip", set()),
    ("delete_customer_address", set()),
)


async def test_graph_expansion_holdout(api_factory, broker_factory, migration_factory, tmp_path):
    archive = io.BytesIO()
    with zipfile.ZipFile(archive, "w") as target:
        for path, source in FILES.items():
            target.writestr(path, source)
    body = archive.getvalue()
    submissions, ctx, reservation, upload, _, store = await submission_scenario(
        migration_factory, tmp_path, body=body
    )
    queued = await submissions.write_content(ctx, upload.id, chunks(body))
    jobs = JobService(migration_factory)
    lease = await jobs.claim(ctx.org_id, queued.job_id, 1, "holdout-admission")
    finalizer = JobFinalizer(migration_factory, store)
    source = await finalizer.prepare_admission(lease, inspect_zip_bytes(body, AdmissionPolicyV1()))
    snapshot = (await finalizer.finish_admission(lease, source)).snapshot_id
    repo = reservation.repository_id

    analysis = StructuralAnalysisService(migration_factory)
    _, job = await analysis.create_analysis_spec(
        ctx,
        repo,
        snapshot,
        AnalysisConfigV1(toolchain_hash="a" * 64, adapters=("ast_facts",)),
        "holdout-facts",
    )
    lease = await jobs.claim(ctx.org_id, job.id, 1, "holdout-facts")
    _, facts, _ = operations(migration_factory, store)
    await facts.execute(lease)

    created = await service(api_factory).create(ctx, repo, snapshot, config(), "holdout-index")
    worker_lease = await JobService(broker_factory).claim(ctx.org_id, created.job.id, 1, "holdout")
    async with api_factory() as session:
        spec = await IndexRepository(session).get_spec(ctx, repo, created.job.index_spec_id)
    assert spec is not None
    published = tuple(
        chunk(file, FILES[file.path], end_line=len(FILES[file.path].splitlines()))
        for file in spec.files
        if FILES[file.path]
    )
    empty = [file.path for file in spec.files if not FILES[file.path]]
    assert not empty or empty == ["delivery/__init__.py"]
    await IndexFinalizer(broker_factory).finish(
        worker_lease, _issue(spec, draft(spec, chunks=published))
    )

    scope = SearchScopeV1(
        org_id=ctx.org_id, repository_id=repo, snapshot_id=snapshot, principal_id=ctx.principal_id
    )
    metrics = {}
    for expand in (False, True):
        recalls = {5: [], 8: []}
        measured = []
        empty_count = graph_hits = 0
        for query, expected in CASES:
            for repetition in range(4):
                begin = perf_counter_ns()
                graph = None
                if expand:
                    graph = (
                        await KnowledgeGraphService(api_factory).inputs(ctx, repo, snapshot)
                    ).build()
                async with api_factory() as session:
                    result = await HybridSearchService(session).search_hybrid(
                        HybridSearchRequestV1(
                            scope=scope,
                            query=query,
                            limit=8,
                            exact_limit=20,
                            lexical_limit=20,
                            dense_limit=20,
                            expand_graph=expand,
                        ),
                        graph=graph,
                    )
                assert result.chunk_set_id and result.lexical_availability == "available"
                if repetition:
                    measured.append((perf_counter_ns() - begin) / 1e6)
                else:
                    paths = [hit.file_path for hit in result.hits]
                    graph_hits += sum(
                        any(value.startswith("graph:") for value in hit.match_modalities)
                        for hit in result.hits
                    )
                    if expected:
                        for cap, values in recalls.items():
                            values.append(len(expected.intersection(paths[:cap])) / len(expected))
                    else:
                        empty_count += not paths
        metrics[expand] = {
            "recall_at_5": mean(recalls[5]),
            "recall_at_8": mean(recalls[8]),
            "median_ms": median(measured),
            "p95_ms": quantiles(measured, n=20)[18],
            "timed_queries": len(measured),
            "empty_out_of_two": empty_count,
            "graph_hits": graph_hits,
        }
    print("holdout_postgres", json.dumps(metrics, sort_keys=True))
    assert metrics[True]["graph_hits"] > 0
    assert metrics[True]["recall_at_8"] >= metrics[False]["recall_at_8"]
    assert metrics[True]["empty_out_of_two"] == metrics[False]["empty_out_of_two"] == 2

    reports = ArchitectureReportService(migration_factory, analysis)
    shards = await reports.prepare(ctx, repo, snapshot, config_for)
    if not shards.ready:
        await publish_shards(migration_factory, ctx, shards, store)
    ref = await reports.build(ctx, repo, snapshot)
    report = await reports.get(ctx, repo, snapshot, ref.id)
    async with api_factory() as session:
        admitted = await locate_source(session, ctx.org_id, repo, snapshot)

    class FixtureReader:
        async def read(self, request):
            return FILES[request.path].encode()

    blueprint = await render_blueprint(report, admitted, FixtureReader())
    assert f"Snapshot `{snapshot}`" in blueprint
    assert "SHA-256" in blueprint and "delivery/entry.py:1-1" in blueprint
    assert "flowchart LR" in blueprint
    await exercise_blueprint_improve(
        migration_factory, store, ctx, report, ref.id, admitted, FixtureReader()
    )


async def exercise_blueprint_improve(factory, store, ctx, report, report_id, source, reader):
    import asyncio

    import httpx
    from app.analyzers.graph.render import statement_text
    from app.api.application import ApiSettings, ApplicationPorts, create_app
    from app.ports.agent_model import Finished
    from app.security.sessions import SessionService
    from app.services.agent.local_runtime import build_local_agent
    from app.services.architecture_blueprint import BlueprintEvidenceVerifier

    verifier = BlueprintEvidenceVerifier(report, source, reader)
    selected = None
    for section in report.sections:
        for index, statement in enumerate(section.statements[:8]):
            citations = [await verifier.cite(item) for item in statement.evidence]
            if statement.kind == "observation" and citations and all(citations):
                selected = (section.name, index, statement, citations[0])
                break
        if selected is not None:
            break
    assert selected is not None
    section_name, index, statement, citation = selected

    received = asyncio.Future()

    class CaptureModel:
        async def stream(self, request):
            if not received.done():
                received.set_result(request)
            yield Finished("end_turn")

    agent = build_local_agent(factory, model=CaptureModel())
    issued = await SessionService(factory).issue(ctx.principal_id)
    app = create_app(
        ApiSettings(environment="test", auth_mode="local_fixture", origin="http://testserver"),
        ApplicationPorts(
            factory,
            store,
            ctx,
            agent_event_cipher=agent.cipher,
            agent_commands=agent.commands,
            source_reader=reader,
        ),
    )
    repo, snapshot = report.repository_id, report.snapshot_id
    reports_api = f"/api/v1/repositories/{repo}/snapshots/{snapshot}/architecture-reports"
    try:
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app),
            base_url="http://testserver",
            cookies={"codespy_dev": issued.token},
        ) as client:
            token = (await client.get("/api/v1/session")).json()["csrf_token"]
            headers = {"Origin": "http://testserver", "X-CSRF-Token": token}
            claim_url = f"{reports_api}/{report_id}/blueprint/verify-claim"
            supported = await client.post(
                claim_url, headers=headers, json={"claim": statement_text(statement)}
            )
            assert supported.json()["status"] == "supported", supported.text
            unknown = await client.post(
                claim_url, headers=headers, json={"claim": "All requests are encrypted at rest."}
            )
            assert unknown.json() == {"status": "unknown", "citations": []}, unknown.text
            session = await client.post(
                "/api/v1/agent-sessions",
                headers={**headers, "Idempotency-Key": "blueprint-session"},
                json={"repository_id": str(repo), "snapshot_id": str(snapshot), "mode": "plan"},
            )
            assert session.status_code == 201, session.text
            message = await client.post(
                f"/api/v1/agent-sessions/{session.json()['id']}/messages",
                headers={**headers, "Idempotency-Key": "blueprint-message"},
                json={
                    "text": "Improve the project: clarify the module responsibilities",
                    "blueprint": {
                        "report_id": str(report_id),
                        "section": section_name,
                        "statement_index": index,
                    },
                },
            )
            assert message.status_code == 202, message.text
            request = await asyncio.wait_for(received, timeout=10)
            assert any(citation in item.text for item in request.messages if item.role == "user")
    finally:
        await agent.scheduler.aclose()
