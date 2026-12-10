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
        ({"worker_operations": "scan", "admission_image": IMAGE}, "CODESPY_SCAN_INPUTS_FILE"),
        ({"worker_operations": "embed", "admission_image": IMAGE}, "CODESPY_WORKER_OPERATIONS"),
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


KEY = __import__("base64").b64encode(bytes(range(32))).decode()


class Registry:
    def __init__(self, enabled=True):
        profile = type("P", (), {"enabled": enabled})()
        self.config = type("C", (), {"profiles": (profile,)})()


class ModelRuntime:
    continuations = type("K", (), {"cipher": object()})()
    source_reader = None
    scan_capabilities = None
    memory_context = None
    accounting_factory = None

    async def maintenance_tick(self):
        return 0

    def __init__(self, enabled=True):
        self.registry = Registry(enabled)


def investigation(**kw):
    return settings(
        worker_operations="investigation",
        model_config_file="model.json",
        continuation_key=KEY,
        **kw,
    )


@pytest.mark.parametrize(
    ("kw", "name"),
    [
        ({"continuation_key": KEY}, "CODESPY_MODEL_CONFIG_FILE"),
        ({"model_config_file": "m.json"}, "CODESPY_CONTINUATION_KEY"),
        ({"model_config_file": "m.json", "continuation_key": "!!"}, "must be base64"),
        (
            {
                "model_config_file": "m.json",
                "continuation_key": __import__("base64").b64encode(b"x" * 16).decode(),
            },
            "exactly 32 bytes",
        ),
    ],
)
def test_investigation_needs_its_model_settings(kw, name):
    with pytest.raises(SettingsError, match=name):
        settings(worker_operations="investigation", **kw).operations()


def test_investigation_needs_an_opened_runtime_with_an_enabled_profile():
    with pytest.raises(SettingsError, match="opened model runtime"):
        parts(investigation())
    with pytest.raises(SettingsError, match="no model profile"):
        parts(investigation(), model_runtime=ModelRuntime(enabled=False))


def test_investigation_composes_the_operation_and_other_operations_do_not():
    p = parts(investigation(), model_runtime=ModelRuntime())
    assert p.runtime.consumer.investigation_operation is not None
    plain = parts(settings(admission_image=IMAGE), runner=Admission(), model_runtime=ModelRuntime())
    assert plain.runtime.consumer.investigation_operation is None


# --- index -----------------------------------------------------------------------------------

SOURCE_HASH = "d" * 64


class Builder:
    def __init__(self, runtime=SOURCE_HASH):
        self.runtime, self.calls = runtime, []

    async def recover_owned(self):
        self.calls.append("builder-recover")

    async def capabilities(self):
        self.calls.append("capabilities")
        return type("Cap", (), {"runtime_source_sha256": self.runtime})()


class Reader:
    def __init__(self):
        self.calls: list[str] = []

    async def recover_owned(self):
        self.calls.append("reader-recover")


def indexing(tmp_path, **kw):
    return settings(
        worker_operations="index",
        index_image=IMAGE,
        source_reader_image="sha256:" + "e" * 64,
        index_runtime_source_sha256=SOURCE_HASH,
        sandbox_root=tmp_path,
        **kw,
    )


@pytest.mark.parametrize(
    ("kw", "name"),
    [
        ({}, "CODESPY_INDEX_IMAGE"),
        ({"index_image": IMAGE}, "CODESPY_SOURCE_READER_IMAGE"),
        ({"index_image": IMAGE, "source_reader_image": "latest"}, "CODESPY_SOURCE_READER_IMAGE"),
        (
            {"index_image": IMAGE, "source_reader_image": IMAGE},
            "CODESPY_INDEX_RUNTIME_SOURCE_SHA256",
        ),
        (
            {
                "index_image": IMAGE,
                "source_reader_image": IMAGE,
                "index_runtime_source_sha256": "0" * 64,
            },
            "CODESPY_INDEX_RUNTIME_SOURCE_SHA256",
        ),
    ],
)
def test_index_needs_its_images_and_runtime_hash(kw, name):
    with pytest.raises(SettingsError, match=name):
        settings(worker_operations="index", **kw).operations()


async def test_index_composes_the_operation_and_checks_the_runtime_before_use(tmp_path):
    builder, reader = Builder(), Reader()
    p = parts(indexing(tmp_path), index_builder=builder, source_reader=reader)
    assert p.runtime.consumer.index_operation is not None
    assert p.runtime.consumer.structural_operation is None
    await p.startup()
    assert builder.calls == ["builder-recover", "capabilities"]
    assert reader.calls == ["reader-recover"]


async def test_an_indexer_with_another_runtime_hash_refuses_to_start(tmp_path):
    p = parts(indexing(tmp_path), index_builder=Builder(runtime="f" * 64), source_reader=Reader())
    with pytest.raises(SettingsError, match="runtime source hash"):
        await p.startup()


def test_the_docker_index_parts_restart_over_their_own_directories(tmp_path):
    for _ in range(2):  # a restart restores the ownership and clears the Docker CLI scratch
        p = parts(indexing(tmp_path))
        assert p.runtime.consumer.index_operation is not None
    assert (tmp_path / "index" / "ownership.json").is_file()
    assert (tmp_path / "source-reader" / "ownership.json").is_file()
    assert (tmp_path / "index-inputs").is_dir()
