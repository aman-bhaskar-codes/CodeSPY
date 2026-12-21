"""The scanner inputs a deployment supplies: pinned image, its runtime manifest, advisory bundle.

The manifest is not read from the host: it is what the pinned image reports about itself in its
``identities`` mode. ``export`` runs that once where Docker exists and writes ``ScanInputsV1``; the
API (which starts no containers) and the worker both load that file, and the worker re-checks it
against the image at startup. The finding catalog is derived from the manifest's profiles, never
loaded.
"""

import argparse
import asyncio
import hashlib
import os
import re
import stat
import tempfile
from pathlib import Path
from typing import Literal

from app.contracts.dependencies import DependencyRequestV1
from app.contracts.scan_jobs import DependencySelectionV1, NativeSelectionV1, ScanConfigV1
from app.contracts.scanners import ScannerProfileV1, ScannerRequestV1
from app.domain.scope import Contract
from app.ports.scan_execution import AttestedDependencyPort, AttestedScannerPort
from app.scanners.advisories import AdvisoryBundle
from app.scanners.docker import DockerController, SandboxLaunch
from app.scanners.finding_catalog import FindingCatalogV1, reviewed_catalog
from app.scanners.ownership import ScannerOwnership
from app.scanners.runtime import RuntimeManifest
from app.services.analysis_sources import LocatedSource

INPUTS_LIMIT = 131_072
BUNDLE_LIMIT = 8_388_608 + 65_536


class ScanInputsError(ValueError):
    pass


class ScanInputsV1(Contract):
    schema_version: Literal[1] = 1
    image: str

    manifest: RuntimeManifest

    def profiles(self) -> tuple[ScannerProfileV1, ...]:
        return tuple(t.profile() for t in self.manifest.tools)

    def catalog(self) -> FindingCatalogV1:
        return reviewed_catalog(self.profiles())

    def check(self) -> None:
        if not re.fullmatch(r"sha256:[0-9a-f]{64}", self.image):
            raise ScanInputsError("pinned scanner image ID required")


def _read_regular(path: Path, limit: int) -> bytes:
    try:
        descriptor = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
        with os.fdopen(descriptor, "rb") as stream:
            if not stat.S_ISREG(os.fstat(stream.fileno()).st_mode):
                raise ScanInputsError(f"{path.name} must be a regular file")
            raw = stream.read(limit + 1)
    except OSError:
        raise ScanInputsError(f"{path.name} cannot be read") from None
    if len(raw) > limit:
        raise ScanInputsError(f"{path.name} exceeds its size bound")
    return raw


def load_inputs(path: Path) -> ScanInputsV1:
    try:
        value = ScanInputsV1.model_validate_json(_read_regular(path, INPUTS_LIMIT))
    except ValueError as error:
        if isinstance(error, ScanInputsError):
            raise
        raise ScanInputsError("scan inputs file is invalid") from None
    value.check()
    return value


def load_bundle(path: Path) -> AdvisoryBundle:
    try:
        return AdvisoryBundle.model_validate_json(_read_regular(path, BUNDLE_LIMIT))
    except ValueError as error:
        if isinstance(error, ScanInputsError):
            raise
        raise ScanInputsError("advisory bundle file is invalid") from None


def scan_defaults(inputs: ScanInputsV1, bundle: AdvisoryBundle | None) -> ScanConfigV1:
    """The template the API offers; files are filled in per snapshot."""
    return ScanConfigV1(
        runtime_digest=inputs.image.removeprefix("sha256:"),
        catalog_digest=inputs.catalog().semantic_hash(),
        native_selections=tuple(NativeSelectionV1(profile=p, files=()) for p in inputs.profiles()),
        dependency_selection=(
            DependencySelectionV1(bundle_digest=bundle.digest(), files=())
            if bundle is not None
            else None
        ),
    )


class MetadataScanCapabilities:
    """What the API needs of a scanner: to validate configurations. It never runs one."""

    def __init__(self, inputs: ScanInputsV1, bundle: AdvisoryBundle | None):
        self.inputs, self._bundle = inputs, bundle
        self._catalog = inputs.catalog()

    def validate(self, config: ScanConfigV1) -> None:
        if config.runtime_digest != self.inputs.image.removeprefix("sha256:"):
            raise ValueError("unregistered scanner runtime")
        self.catalog(config.catalog_digest)
        for selection in config.native_selections:
            self.inputs.manifest.select(selection.profile)
        if config.dependency_selection is not None:
            self.bundle(config.dependency_selection.bundle_digest)

    def catalog(self, digest: str) -> FindingCatalogV1:
        if self._catalog.semantic_hash() != digest:
            raise ValueError("unregistered finding catalog")
        return self._catalog

    def bundle(self, digest: str) -> AdvisoryBundle:
        if self._bundle is None or self._bundle.digest() != digest:
            raise ValueError("unregistered advisory bundle")
        return self._bundle

    def native(self, request: ScannerRequestV1, located: LocatedSource) -> AttestedScannerPort:
        raise ScanInputsError("this process does not run scanners")

    def dependencies(
        self, request: DependencyRequestV1, located: LocatedSource
    ) -> AttestedDependencyPort:
        raise ScanInputsError("this process does not run scanners")

    async def recover_owned(self) -> int:
        return 0


async def read_image_manifest(
    controller: DockerController, owner: ScannerOwnership
) -> RuntimeManifest:
    """Ask the pinned image for its own runtime manifest (one offline container run)."""
    name = owner.reserve()
    root = owner.root / (name + ".input")
    root.mkdir(mode=0o700)
    try:
        # The shared envelope mounts three fixed input files; this mode reads none of them.
        for filename in ("archive.zip", "manifest.json", "request.json"):
            (root / filename).write_bytes(b"{}")
        await controller.create(
            SandboxLaunch(name, owner.marker, owner.image, root, mode="identities")
        )
        await controller.verify_controls(name)
        result = await controller.start(name, 65_536)
        return RuntimeManifest.model_validate_json(result.output)
    finally:
        await owner.remove(name, controller)


async def export_inputs(controller: DockerController, image: str, out: Path) -> ScanInputsV1:
    with tempfile.TemporaryDirectory(prefix="codespy-scan-inputs-") as scratch:
        owner = ScannerOwnership.create(Path(scratch) / "owner", image)
        manifest = await read_image_manifest(controller, owner)
        value = ScanInputsV1(image=image, manifest=manifest)
        value.check()
        with out.open("xb") as stream:
            stream.write(value.model_dump_json().encode())
    return value


def main() -> None:
    parser = argparse.ArgumentParser(description="Write the scan inputs file from a pinned image")
    parser.add_argument("--image", required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--docker", type=Path, default=Path("/usr/local/bin/docker"))
    parser.add_argument("--socket", type=Path, default=Path("/var/run/docker.sock"))
    args = parser.parse_args()
    with tempfile.TemporaryDirectory(prefix="codespy-docker-config-") as config:
        controller = DockerController(args.docker, args.socket, Path(config) / "c")
        value = asyncio.run(export_inputs(controller, args.image, args.out))
    digest = hashlib.sha256(value.model_dump_json().encode()).hexdigest()
    print(f"wrote {args.out} ({len(value.manifest.tools)} tools, sha256 {digest})")


if __name__ == "__main__":
    main()
