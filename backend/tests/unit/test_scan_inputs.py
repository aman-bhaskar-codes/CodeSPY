"""Scan inputs come from one file the image produced; the worker re-proves them at startup."""

from pathlib import Path

import pytest
from app import worker_main
from app.scanners.advisories import AdvisoryBundle
from app.scanners.inputs import (
    MetadataScanCapabilities,
    ScanInputsError,
    ScanInputsV1,
    load_bundle,
    load_inputs,
    scan_defaults,
)
from app.scanners.runtime import RuntimeManifest, ToolRuntime
from app.settings import ServiceSettings, SettingsError
from app.worker_main import SCANNER_ENTRYPOINT, build_worker
from sqlalchemy.ext.asyncio import async_sessionmaker

IMAGE = "sha256:" + "a" * 64


def manifest() -> RuntimeManifest:
    return RuntimeManifest(
        tools=(
            ToolRuntime(
                tool="semgrep",
                version="1.190.0",
                executable=Path("/usr/local/bin/semgrep"),
                artifact=Path("/opt/semgrep-core"),
                rules=Path("/opt/rules/source.yml"),
                artifact_sha256="1" * 64,
                rules_sha256="2" * 64,
                rule_ids=("python.shell-true",),
            ),
        )
    )


def inputs_file(tmp_path: Path) -> Path:
    path = tmp_path / "scan-inputs.json"
    path.write_text(ScanInputsV1(image=IMAGE, manifest=manifest()).model_dump_json())
    return path


def test_inputs_round_trip_and_reject_bad_files(tmp_path):
    path = inputs_file(tmp_path)
    assert load_inputs(path).manifest == manifest()
    bad = tmp_path / "bad.json"
    bad.write_text(ScanInputsV1(image="latest", manifest=manifest()).model_dump_json())
    with pytest.raises(ScanInputsError, match="image ID"):
        load_inputs(bad)
    bad.write_text("{not json")
    with pytest.raises(ScanInputsError, match="invalid"):
        load_inputs(bad)
    link = tmp_path / "link.json"
    link.symlink_to(path)
    with pytest.raises(ScanInputsError):
        load_inputs(link)
    with pytest.raises(ScanInputsError, match="cannot be read"):
        load_inputs(tmp_path / "missing.json")
    big = tmp_path / "big.json"
    big.write_bytes(b" " * 200_000)
    with pytest.raises(ScanInputsError, match="size bound"):
        load_inputs(big)


def test_defaults_are_native_only_without_a_bundle_and_validate(tmp_path):
    inputs = load_inputs(inputs_file(tmp_path))
    defaults = scan_defaults(inputs, None)
    assert defaults.dependency_selection is None
    assert defaults.runtime_digest == "a" * 64
    assert defaults.catalog_digest == inputs.catalog().semantic_hash()
    caps = MetadataScanCapabilities(inputs, None)
    caps.validate(defaults)
    with pytest.raises(ValueError, match="catalog"):
        caps.validate(defaults.model_copy(update={"catalog_digest": "f" * 64}))
    with pytest.raises(ValueError, match="runtime"):
        caps.validate(defaults.model_copy(update={"runtime_digest": "f" * 64}))


def test_a_bundle_adds_the_dependency_selection_and_only_that_bundle_validates(tmp_path):
    inputs = load_inputs(inputs_file(tmp_path))
    bundle = AdvisoryBundle(answers=(), records=())
    path = tmp_path / "bundle.json"
    path.write_text(bundle.model_dump_json())
    loaded = load_bundle(path)
    defaults = scan_defaults(inputs, loaded)
    assert defaults.dependency_selection.bundle_digest == bundle.digest()
    caps = MetadataScanCapabilities(inputs, loaded)
    caps.validate(defaults)
    with pytest.raises(ValueError, match="bundle"):
        MetadataScanCapabilities(inputs, None).validate(defaults)
    path.write_text("[]")
    with pytest.raises(ScanInputsError, match="invalid"):
        load_bundle(path)


def test_the_api_side_never_runs_a_scanner(tmp_path):
    caps = MetadataScanCapabilities(load_inputs(inputs_file(tmp_path)), None)
    with pytest.raises(ScanInputsError):
        caps.native(None, None)  # type: ignore[arg-type]


# --- worker ----------------------------------------------------------------------------------


def settings(tmp_path, **kw):
    return ServiceSettings(
        _env_file=None,
        worker_operations="scan",
        scan_inputs_file=inputs_file(tmp_path),
        sandbox_root=tmp_path / "sandbox",
        **kw,
    )


def parts(cfg, controller):
    return build_worker(
        cfg, async_sessionmaker(), store=object(), queue=object(), scan_controller=controller
    )


class Controller:
    def __init__(self, entrypoint=SCANNER_ENTRYPOINT):
        self.entrypoint = entrypoint

    async def image_entrypoint(self, image):
        return self.entrypoint


def test_scan_needs_its_inputs_file():
    with pytest.raises(SettingsError, match="CODESPY_SCAN_INPUTS_FILE"):
        ServiceSettings(_env_file=None, worker_operations="scan").operations()


async def test_scan_composes_and_proves_entrypoint_and_manifest_before_use(tmp_path, monkeypatch):
    async def same(controller, owner):
        return manifest()

    monkeypatch.setattr(worker_main, "read_image_manifest", same)
    p = parts(settings(tmp_path), Controller())
    assert p.runtime.consumer.scan_operation is not None
    assert p.runtime.consumer.structural_operation is None
    await p.startup()


async def test_another_entrypoint_or_manifest_refuses_to_start(tmp_path, monkeypatch):
    async def other(controller, owner):
        return RuntimeManifest(tools=(manifest().tools[0].model_copy(update={"version": "9.9.9"}),))

    with pytest.raises(ScanInputsError, match="entrypoint"):
        await parts(settings(tmp_path), Controller(("sh",))).startup()
    monkeypatch.setattr(worker_main, "read_image_manifest", other)
    with pytest.raises(ScanInputsError, match="differs"):
        await parts(settings(tmp_path), Controller()).startup()


def test_a_restart_restores_scan_directories_a_crash_left(tmp_path):
    from app.scanners.ownership import ScannerOwnership

    cfg = settings(tmp_path)
    ScannerOwnership.create(tmp_path / "sandbox" / "scan" / "crashed", IMAGE)
    p = parts(cfg, Controller())
    assert p.runtime.consumer.scan_operation.capabilities._pending  # recovered owner is queued


# --- API ---------------------------------------------------------------------------------------


def test_the_api_loads_scan_inputs_at_startup_and_refuses_a_bad_file(tmp_path):
    from app.core.database_config import DatabaseSettings
    from app.main import build_app

    db = DatabaseSettings(DATABASE_URL="postgresql://u:p@127.0.0.1:1/none")  # type: ignore[arg-type]
    good = ServiceSettings(
        _env_file=None, object_root=tmp_path / "o", scan_inputs_file=inputs_file(tmp_path)
    )
    assert build_app(good, db) is not None
    bad = tmp_path / "bad.json"
    bad.write_text("{}")
    with pytest.raises(ScanInputsError):
        build_app(
            ServiceSettings(_env_file=None, object_root=tmp_path / "o2", scan_inputs_file=bad), db
        )
