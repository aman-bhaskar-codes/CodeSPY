"""The local stack's demo snapshot: enough of a snapshot for an agent session to start on it."""

import os

import pytest
from app.contracts.agent_session import AgentSessionCreateRequestV1
from app.contracts.persistence import RepositoryCreate
from app.models.phase2_tables import PHASE2_TABLES
from app.repositories.identity_repository import IdentityRepository
from app.repositories.repository_repository import RepositoryRepository
from app.services.agent.local_runtime import DEMO_FILES
from app.services.agent.sessions import AgentSessionService
from scripts.phase2_local import seed_demo_snapshot
from sqlalchemy import insert, text

from tests.agent.journey.support import LOG

pytestmark = pytest.mark.skipif(
    os.environ.get("CODESPY_TEST_SCHEMA_TARGET") != "head",
    reason="requires the current schema head",
)


async def test_a_session_starts_on_the_seeded_snapshot(factory):
    async with factory.begin() as session:
        ctx = await IdentityRepository(session).create_fixture("seed-test")
        repo = await RepositoryRepository(session).create(
            ctx,
            RepositoryCreate(repository_key="archive", display_name="Local", source_kind="archive"),
        )
        await session.execute(insert(PHASE2_TABLES["org_work_limits"]).values(org_id=ctx.org_id))
        await session.execute(
            insert(PHASE2_TABLES["repository_grants"]).values(
                org_id=ctx.org_id,
                repository_id=repo.id,
                principal_id=ctx.principal_id,
                permission="write",
            )
        )
    repository_id, snapshot_id = await seed_demo_snapshot(factory, ctx, repo.id)
    assert repository_id == repo.id
    created = await AgentSessionService(factory, LOG).create(
        ctx,
        AgentSessionCreateRequestV1(
            repository_id=repository_id, snapshot_id=snapshot_id, mode="act"
        ),
        "seed-key",
    )
    assert created.snapshot_id == snapshot_id and created.repository_id == repository_id
    async with factory() as s:
        files = await s.scalar(text("SELECT count(*) FROM source_files"))
    assert files == len(DEMO_FILES)
