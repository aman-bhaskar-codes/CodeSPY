"""The worker entrypoint composes from settings, refuses to start without its sandbox, and stops."""

import asyncio

import pytest
from app.settings import ServiceSettings, SettingsError
from app.worker_main import build_worker
from app.workers.runtime import WorkerRuntime
from sqlalchemy.ext.asyncio import async_sessionmaker


class Runner:
    pass


def settings(**kw):
    return ServiceSettings(_env_file=None, **kw)


def test_it_refuses_to_start_without_a_pinned_admission_image():
    with pytest.raises(SettingsError, match="CODESPY_ADMISSION_IMAGE"):
        build_worker(settings(), async_sessionmaker(), store=object(), queue=object())


async def test_it_composes_the_runtime_and_the_ticks_and_stops_on_the_event():
    runtime, recovery, cleanup, maintenance = build_worker(
        settings(), async_sessionmaker(), store=object(), queue=object(), runner=Runner()
    )
    assert isinstance(runtime, WorkerRuntime)
    assert all(callable(tick) for tick in (recovery, cleanup, maintenance))

    async def quiet() -> int:
        return 0

    stop = asyncio.Event()
    task = asyncio.create_task(runtime.run(stop, quiet, quiet, memory_maintenance=quiet))
    await asyncio.sleep(0)
    stop.set()
    await asyncio.wait_for(task, 2)
