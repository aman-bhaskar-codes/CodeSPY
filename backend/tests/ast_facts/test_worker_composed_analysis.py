"""The worker's own composition consumes a queued binary-analysis job on PostgreSQL."""

import json
import logging
import os

import pytest
from app.adapters.queue.memory import MemoryQueue
from app.contracts.structure import AnalysisConfigV1
from app.models.phase2_tables import PHASE2_TABLES
from app.models.phase3_tables import binary_file_facts
from app.observability import JsonFormatter, request_id_var
from app.services.structural_analysis import StructuralAnalysisService
from app.settings import ServiceSettings
from app.worker_main import build_worker
from app.workers.dispatcher import OutboxDispatcher
from sqlalchemy import func, select

from tests.ast_facts.test_binary_facts_publication import BACKEND, FixtureRunner, admitted_v5

pytestmark = pytest.mark.skipif(
    os.environ.get("CODESPY_TEST_SCHEMA_TARGET") != "head",
    reason="requires the current schema head",
)

IMAGE = "sha256:" + "a" * 64


async def test_a_queued_binary_job_is_consumed_by_the_composed_worker(
    factory, tmp_path, monkeypatch
):
    monkeypatch.setenv("PYTHONPATH", BACKEND)
    ctx, snapshot, repo, store = await admitted_v5(factory, tmp_path, monkeypatch)
    config = AnalysisConfigV1(toolchain_hash="a" * 64, adapters=("binary_facts",))
    lines: list[dict] = []

    class Capture(logging.Handler):
        def emit(self, record):
            lines.append(json.loads(JsonFormatter().format(record)))

    capture = Capture()
    jobs_log = logging.getLogger("codespy.jobs")
    jobs_log.addHandler(capture)
    jobs_log.setLevel(logging.INFO)
    token = request_id_var.set("req-0123456789")
    try:
        _, job = await StructuralAnalysisService(factory).create_analysis_spec(
            ctx, repo, snapshot, config, "composed-binary"
        )
    finally:
        request_id_var.reset(token)
    queue = MemoryQueue()
    settings = ServiceSettings(
        _env_file=None,
        worker_operations="admission,analysis",
        admission_image=IMAGE,
        analysis_image=IMAGE,
        analysis_toolchain_hash="b" * 64,
    )
    parts = build_worker(
        settings,
        factory,
        store=store,
        queue=queue,
        runner=object(),
        analysis_runner=FixtureRunner(),
    )
    assert await OutboxDispatcher(factory, queue).dispatch_once() >= 1
    handled = 0
    while deliveries := await queue.receive(1, wait_seconds=0):
        await parts.runtime.handle(deliveries[0])
        handled += 1
    assert handled >= 1
    async with factory() as s:
        jobs = PHASE2_TABLES["jobs"]
        assert await s.scalar(select(jobs.c.state).where(jobs.c.id == job.id)) == "succeeded"
        assert await s.scalar(select(func.count()).select_from(binary_file_facts)) == 2
    # Request id and job id meet on "job_queued"; the worker lines carry the job id.
    queued = [x for x in lines if x["message"] == "job_queued" and x["job_id"] == str(job.id)]
    assert queued and queued[0]["request_id"] == "req-0123456789"
    received = [x for x in lines if x["message"] == "job_received" and x["job_id"] == str(job.id)]
    assert received and "request_id" not in received[0]
    jobs_log.removeHandler(capture)
