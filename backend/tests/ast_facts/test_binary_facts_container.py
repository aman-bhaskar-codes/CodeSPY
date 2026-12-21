"""Binary and bundle facts through the real analysis container (opt-in: needs Docker).

Run with ``CODESPY_ANALYSIS_IMAGE_FILE`` pointing at the ``--image-out`` file of
``scripts/build_analysis_image.py`` and the schema head target.
"""

import os
from pathlib import Path

import pytest
from app.analyzers.runner import DockerAnalysisRunner
from app.contracts.structure import AnalysisConfigV1
from app.models.phase3_tables import binary_file_facts, bundle_file_facts
from app.services.binary_finalization import BinaryFactsFinalizer
from app.services.jobs import JobService
from app.services.structural_analysis import StructuralAnalysisService
from app.workers.operations.binary_facts import BinaryFactsOperation
from sqlalchemy import func, select

from tests.ast_facts.test_binary_facts_publication import admitted_v5

IMAGE_FILE = os.environ.get("CODESPY_ANALYSIS_IMAGE_FILE")
IMAGE = Path(IMAGE_FILE).read_text().strip() if IMAGE_FILE else ""

pytestmark = pytest.mark.skipif(
    os.environ.get("CODESPY_TEST_SCHEMA_TARGET") != "head" or not IMAGE_FILE,
    reason="needs the schema head and CODESPY_ANALYSIS_IMAGE_FILE (a built analysis image)",
)


async def test_the_container_publishes_the_same_binary_and_bundle_facts(
    factory, tmp_path, monkeypatch
):
    runner = DockerAnalysisRunner(IMAGE, tmp_path / "analysis")
    toolchain = await runner.readiness()
    ctx, snapshot, repo, store = await admitted_v5(factory, tmp_path, monkeypatch)
    config = AnalysisConfigV1(toolchain_hash=toolchain, adapters=("binary_facts",))
    _, job = await StructuralAnalysisService(factory).create_analysis_spec(
        ctx, repo, snapshot, config, "container-binary"
    )
    lease = await JobService(factory).claim(ctx.org_id, job.id, 1, "container-worker")
    facts = await BinaryFactsOperation(
        factory, store, BinaryFactsFinalizer(factory, store), runner
    ).execute(lease)
    assert sorted(f.path for f in facts) == ["bin/tool", "bin/tool.exe"]
    async with factory() as s:
        assert await s.scalar(select(func.count()).select_from(binary_file_facts)) == 2
        assert await s.scalar(select(func.count()).select_from(bundle_file_facts)) == 1
    await runner.cleanup_pending()
