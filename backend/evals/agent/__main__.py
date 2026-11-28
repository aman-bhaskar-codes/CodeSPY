"""Run the agent evaluation.

    python -m evals.agent run --offline --env-file <owned env file> [--task ID] [--report out.md]
    CODESPY_LIVE_GEMINI=1 GEMINI_API_KEY=... python -m evals.agent run --live --env-file <env>

``--offline`` replays each task's recorded golden solution (no network): it checks the harness
and the checks, and is what CI runs. ``--live`` asks a real model (Gemini, with the owner's key)
to do each task from its request alone and reports pass rate, cost and latency. The database is
a disposable one created and dropped for the run, like the local agent script.
"""

import argparse
import asyncio
import json
import shutil
import sys
from pathlib import Path
from uuid import uuid4

ROOT = Path(__file__).resolve().parents[3]
sys.path[:0] = [str(ROOT), str(ROOT / "backend")]


async def run(args: argparse.Namespace) -> int:
    from app.contracts.persistence import RepositoryCreate
    from app.models.phase2_tables import PHASE2_TABLES
    from app.repositories.identity_repository import IdentityRepository
    from app.repositories.repository_repository import RepositoryRepository
    from scripts import phase2_db as harness  # type: ignore[import-not-found]
    from scripts.phase2_local import seed_demo_snapshot  # type: ignore[import-not-found]
    from sqlalchemy import insert
    from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

    from evals.agent.runner import golden_model, run_all
    from evals.agent.tasks import all_tasks

    tasks = [t for t in all_tasks() if args.task in (None, t.id)]
    if not tasks:
        print("No such task.")
        return 2
    if args.live:
        from scripts.agent_local import agent_model  # type: ignore[import-not-found]

        shared = agent_model("gemini")
        model_for = lambda _task: shared  # noqa: E731 -- one client for the whole run
    else:
        model_for = golden_model

    values = harness.read_env(args.env_file)
    harness.verify_marker(values, values["CODESPY_TEST_DATABASE"])
    database = harness.create_database(values, "eval")
    engines = []

    def factory(role: str, field: str) -> async_sessionmaker:  # type: ignore[type-arg]
        engine = create_async_engine(
            harness.url(values, database, role, values[field], driver="postgresql+asyncpg"),
            pool_size=5,
            max_overflow=0,
            hide_parameters=True,
            connect_args={"command_timeout": 20, "server_settings": {"timezone": "UTC"}},
        )
        engines.append(engine)
        return async_sessionmaker(engine, expire_on_commit=False)

    try:
        harness.migrate(values, database, "head")
        harness.grant_app(values, database)
        bootstrap = factory("p2_migration", "CODESPY_TEST_MIGRATION_PASSWORD")
        async with bootstrap.begin() as session:
            ctx = await IdentityRepository(session).create_fixture("eval-" + uuid4().hex[:12])
            repo = await RepositoryRepository(session).create(
                ctx,
                RepositoryCreate(
                    repository_key="archive", display_name="Evaluation", source_kind="archive"
                ),
            )
            await session.execute(
                insert(PHASE2_TABLES["org_work_limits"]).values(org_id=ctx.org_id)
            )
            await session.execute(
                insert(PHASE2_TABLES["repository_grants"]).values(
                    org_id=ctx.org_id,
                    repository_id=repo.id,
                    principal_id=ctx.principal_id,
                    permission="write",
                )
            )
        repository_id, snapshot_id = await seed_demo_snapshot(bootstrap, ctx, repo.id)
        broker = factory("p2_broker", "CODESPY_TEST_BROKER_PASSWORD")
        report = await run_all(
            tasks, model_for, broker, ctx, repository_id, snapshot_id, timeout_s=args.timeout
        )
    finally:
        for engine in engines:
            await engine.dispose()
        harness.drop_database(values, database)
        shutil.rmtree(ROOT / "work" / "phase2" / "eval-unused", ignore_errors=True)

    print(report.markdown())
    if args.report:
        args.report.write_text(report.markdown())
        args.report.with_suffix(".json").write_text(
            json.dumps(
                {
                    "summary": report.summary(),
                    "results": [r.__dict__ for r in report.results],
                },
                indent=2,
                default=str,
            )
        )
    return 0 if report.pass_rate == 1.0 or args.live else 1


def main() -> None:
    parser = argparse.ArgumentParser(prog="python -m evals.agent", description=__doc__)
    parser.add_argument("command", choices=("run",))
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--offline", action="store_true")
    mode.add_argument("--live", action="store_true")
    parser.add_argument("--env-file", type=Path, required=True)
    parser.add_argument("--task")
    parser.add_argument("--report", type=Path)
    parser.add_argument("--timeout", type=float, default=300.0)
    sys.exit(asyncio.run(run(parser.parse_args())))


if __name__ == "__main__":
    main()
