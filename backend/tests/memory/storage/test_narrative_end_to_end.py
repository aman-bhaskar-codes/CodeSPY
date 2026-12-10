"""A report narrative through the composed worker on PostgreSQL: real encrypted journal, fencing,
database guards and finalizer; only the model's reply is scripted (a stub Bedrock client that quotes
the page it is shown, so every sentence is checkable)."""

import base64
import json
import os
from datetime import UTC, datetime, timedelta

import pytest
from app.adapters.model.bedrock import BedrockModelTransport
from app.contracts.investigation_jobs import InvestigationCreateRequestV2, InvestigationMode
from app.contracts.model import GenerationPriceScheduleV1
from app.contracts.model_configuration import ModelRegistryConfigV1, ModelTaskRouteV1
from app.contracts.provider_budget import DisclosurePolicyV1
from app.models.investigation_execution_tables import architecture_report_narratives
from app.models.investigation_tables import investigations
from app.security.authorization import require_repository
from app.services.investigation_jobs import InvestigationJobService
from app.services.investigation_runtime import build_investigation_operation
from app.services.investigation_tools import InvestigationToolService
from app.services.jobs import JobService
from app.services.model_budget import ModelBudgetService
from app.services.model_call_results import SqlModelResultStore
from app.services.model_continuations import ContinuationCipher, ModelContinuationService
from app.services.model_registry import ModelRegistry
from app.services.model_runtime import ConfiguredModelRuntime
from sqlalchemy import select
from tests.ast_facts.test_report_narrative_schema import a_report
from tests.model_connections.unit.test_registry import profile

pytestmark = pytest.mark.skipif(
    os.environ.get("CODESPY_TEST_SCHEMA_TARGET") != "head",
    reason="requires the current schema head",
)

KEY = bytes(range(32))


class QuotingConverse:
    """Bedrock-shaped client: answers each page with one sentence per statement it was shown."""

    retry_total_attempts = 1

    def __init__(self, mode="quote"):
        self.calls = []
        self.mode = mode

    async def converse(self, **kwargs):
        self.calls.append(kwargs)
        text = "\n".join(
            block["text"]
            for message in kwargs["messages"]
            for block in message["content"]
            if "text" in block
        )
        marker = text.split(" BEGIN")[0].split("\n")[-1]
        page = json.loads(text.split(marker + " BEGIN\n")[1].split("\n" + marker + " END")[0])
        if self.mode == "quote":
            sentences = [
                {"claim_id": f"c{i}", "text": s["text"], "sids": [s["sid"]]}
                for i, s in enumerate(page["statements"])
            ]
        else:  # invented citations
            sentences = [{"claim_id": "x", "text": "Everything is perfect.", "sids": ["f" * 16]}]
        reply = json.dumps({"schema_version": 1, "overview": "", "sentences": sentences})
        return {
            "output": {"message": {"content": [{"text": reply}]}},
            "stopReason": "end_turn",
            "usage": {"inputTokens": 100, "outputTokens": 50, "totalTokens": 150},
        }


async def run_narrative(
    migration_factory, api_factory, broker_factory, tmp_path, converse, via_worker=False
):
    ctx, snapshot, repo, ref = await a_report(migration_factory, tmp_path)
    p = profile(
        "claude_fast",
        allowed_task_types=("synthesizer",),
        max_context_tokens=65536,
        supports_native_schema=False,
    )
    async with migration_factory() as s, s.begin():
        budget = ModelBudgetService(s)
        await budget.ensure_budget(ctx.org_id, repo, 50_000_000)
        now = datetime.now(UTC)
        await budget.set_generation_price_schedule(
            GenerationPriceScheduleV1(
                provider=p.provider.value,
                model_id=p.model_id,
                version=p.price_version,
                input_micros_per_1k=500,
                output_micros_per_1k=1000,
                effective_at=now - timedelta(days=1),
                expires_at=now + timedelta(days=1),
            )
        )
    registry = ModelRegistry(
        ModelRegistryConfigV1(
            profiles=(p,),
            task_routes=(ModelTaskRouteV1(task_type="synthesizer", aliases=(p.alias,)),),
        ),
        registered_providers=frozenset({p.provider}),
        active_prices=frozenset({(p.provider.value, p.model_id, p.price_version)}),
    )
    async with migration_factory() as session:
        auth = await require_repository(session, ctx.org_id, ctx.principal_id, repo, write=True)
    commands = InvestigationJobService(migration_factory)
    created = await commands.create(
        auth,
        InvestigationCreateRequestV2(
            repository_id=repo,
            snapshot_id=snapshot,
            query="Narrate the report.",
            target_type="architecture_report",
            mode=InvestigationMode.REPORT_NARRATIVE,
            architecture_report_id=ref.id,
            max_steps=25,
        ),
        request_key="narrative-create",
    )
    started = await commands.start(auth, created.id, request_key="narrative-start")
    runtime = ConfiguredModelRuntime(
        registry,
        {p.provider.value: BedrockModelTransport(converse)},
        broker_factory,
        admission_factory=api_factory,
        continuations=ModelContinuationService(ContinuationCipher(KEY)),
        disclosure_policies={
            (auth.org_id, repo): DisclosurePolicyV1(
                allow_external_disclosure=True,
                allowed_providers=(p.provider.value,),
                allowed_regions=("approved-zone",),
            )
        },
    )
    if via_worker:
        from app.adapters.queue.memory import MemoryQueue
        from app.adapters.storage.local import LocalObjectStore
        from app.settings import ServiceSettings
        from app.worker_main import build_worker
        from app.workers.dispatcher import OutboxDispatcher

        queue = MemoryQueue()
        settings = ServiceSettings(
            _env_file=None,
            worker_operations="investigation",
            model_config_file=tmp_path / "model.json",
            continuation_key=base64.b64encode(KEY).decode(),
        )
        parts = build_worker(
            settings,
            broker_factory,
            store=LocalObjectStore(tmp_path / "objects"),
            queue=queue,
            model_runtime=runtime,
        )
        assert await OutboxDispatcher(broker_factory, queue).dispatch_once() >= 1
        while deliveries := await queue.receive(1, wait_seconds=0):
            await parts.runtime.handle(deliveries[0])
        outcome = None
    else:
        lease = await JobService(broker_factory).claim(
            auth.org_id, started.job_id, 1, "narrative-worker"
        )
        assert lease is not None
        operation = build_investigation_operation(
            runtime=runtime,
            worker_factory=broker_factory,
            tools=InvestigationToolService(broker_factory),
            result_store=SqlModelResultStore(broker_factory, ContinuationCipher(KEY)),
        )
        outcome = await operation.execute(lease)
    async with broker_factory() as session:
        row = (
            (await session.execute(select(investigations).where(investigations.c.id == created.id)))
            .mappings()
            .one()
        )
        narratives = (
            (await session.execute(select(architecture_report_narratives))).mappings().all()
        )
    return outcome, row, narratives, ref


async def test_a_narrative_runs_to_publication_on_postgres(
    migration_factory, api_factory, broker_factory, tmp_path
):
    converse = QuotingConverse("quote")
    outcome, row, narratives, ref = await run_narrative(
        migration_factory, api_factory, broker_factory, tmp_path, converse
    )
    assert row["status"] == "completed", (outcome.status, outcome.stop_reason, outcome.message)
    assert row["verdict"] == "indeterminate" and row["final_report_id"] is not None
    assert len(converse.calls) >= 1
    assert len(narratives) == 1  # the immutable link row, written by the finalizer under the guard
    link = narratives[0]
    assert link["report_digest"] == ref.report_digest
    assert link["architecture_report_id"] == ref.id
    assert link["investigation_report_id"] == row["final_report_id"]
    body = link["narrative_json"]
    checks = body["verifications"]
    assert checks and all(v["status"] == "confirmed" for v in checks), body
    assert body["confirmed"] == body["total"] == len(checks) == len(body["sentences"])


async def test_invented_citations_publish_nothing_confirmed(
    migration_factory, api_factory, broker_factory, tmp_path
):
    converse = QuotingConverse("invent")
    outcome, row, narratives, _ = await run_narrative(
        migration_factory, api_factory, broker_factory, tmp_path, converse
    )
    assert row["status"] == "completed", (outcome.status, outcome.stop_reason, outcome.message)
    assert row["verdict"] == "indeterminate"
    assert len(narratives) == 1
    body = narratives[0]["narrative_json"]
    assert body["confirmed"] == 0 and body["grounded"] is False, body
    assert all(v["status"] != "confirmed" for v in body["verifications"])


async def test_the_worker_composition_consumes_the_narrative_job_from_the_queue(
    migration_factory, api_factory, broker_factory, tmp_path
):
    converse = QuotingConverse("quote")
    _, row, narratives, _ = await run_narrative(
        migration_factory, api_factory, broker_factory, tmp_path, converse, via_worker=True
    )
    assert row["status"] == "completed" and row["verdict"] == "indeterminate"
    assert len(converse.calls) >= 1 and len(narratives) == 1
