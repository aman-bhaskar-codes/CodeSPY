"""The worker composes from settings, names what is missing, proves its sandboxes, and stops."""

import asyncio

import pytest
from app.analyzers.runner import AnalysisProcessError
from app.settings import ServiceSettings, SettingsError
from app.worker_main import build_worker
from app.workers.operations.ast_facts import ProfileDispatchOperation
from app.workers.runtime import WorkerRuntime
from sqlalchemy.ext.asyncio import async_sessionmaker

IMAGE = "sha256:" + "a" * 64
HASH = "b" * 64


class Admission:
    qualified = 0

    async def qualify(self):
        self.qualified += 1


class Analysis:
    def __init__(self, toolchain=HASH):
        self.toolchain, self.calls = toolchain, []

    async def qualify_analysis(self):
        self.calls.append("qualify")
        return self.toolchain

    async def readiness(self):
        self.calls.append("readiness")
        return self.toolchain

    async def cleanup_pending(self):
        self.calls.append("cleanup")


def settings(**kw):
    return ServiceSettings(_env_file=None, **kw)


def parts(cfg, **ports):
    return build_worker(cfg, async_sessionmaker(), store=object(), queue=object(), **ports)


@pytest.mark.parametrize(
    ("kw", "name"),
    [
        ({}, "CODESPY_ADMISSION_IMAGE"),
        ({"worker_operations": "analysis"}, "CODESPY_ANALYSIS_IMAGE"),
        ({"worker_operations": "analysis", "analysis_image": IMAGE}, "TOOLCHAIN_HASH"),
        (
            {
                "worker_operations": "analysis",
                "analysis_image": IMAGE,
                "analysis_toolchain_hash": "0" * 64,
            },
            "TOOLCHAIN_HASH",
        ),
        ({"worker_operations": "scan", "admission_image": IMAGE}, "not composed"),
        ({"worker_operations": "", "admission_image": IMAGE}, "CODESPY_WORKER_OPERATIONS"),
    ],
)
def test_a_missing_or_unsupported_setting_stops_startup_naming_it(kw, name):
    with pytest.raises(SettingsError, match=name):
        settings(**kw).operations()


async def test_admission_only_is_the_default_and_consumes_no_analysis_jobs():
    admission = Admission()
    p = parts(settings(admission_image=IMAGE), runner=admission)
    assert isinstance(p.runtime, WorkerRuntime)
    assert p.runtime.consumer.structural_operation is None
    await p.startup()
    assert admission.qualified == 1


async def test_analysis_composes_the_dispatcher_and_proves_the_image_before_use():
    analysis = Analysis()
    cfg = settings(
        worker_operations="admission,analysis",
        admission_image=IMAGE,
        analysis_image=IMAGE,
        analysis_toolchain_hash=HASH,
    )
    p = parts(cfg, runner=Admission(), analysis_runner=analysis)
    op = p.runtime.consumer.structural_operation
    assert isinstance(op, ProfileDispatchOperation) and op.binary is not None
    await p.startup()
    assert analysis.calls == ["qualify", "readiness", "cleanup"]


async def test_a_toolchain_mismatch_refuses_to_start():
    cfg = settings(worker_operations="analysis", analysis_image=IMAGE, analysis_toolchain_hash=HASH)
    p = parts(cfg, analysis_runner=Analysis(toolchain="c" * 64))
    with pytest.raises(AnalysisProcessError):
        await p.startup()


async def test_the_runtime_stops_on_the_event():
    p = parts(settings(admission_image=IMAGE), runner=Admission())

    async def quiet() -> int:
        return 0

    stop = asyncio.Event()
    task = asyncio.create_task(p.runtime.run(stop, quiet, quiet, memory_maintenance=quiet))
    await asyncio.sleep(0)
    stop.set()
    await asyncio.wait_for(task, 2)
