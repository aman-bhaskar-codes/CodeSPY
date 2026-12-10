"""Read verified admitted entries inside isolation, never extract their paths."""

import hashlib
import io
import os
import stat
import zipfile
from pathlib import Path
from typing import Protocol

from app.admission.zip_inventory import inspect_zip_bytes
from app.analyzers.facts.manifests import is_manifest
from app.analyzers.registry import FACT_DIALECTS, STRUCTURAL_DIALECTS
from app.contracts.ingestion import (
    BINARY_LANGUAGES,
    BUNDLE_LANGUAGES,
    AdmissionPolicyV5,
    ArtifactManifestV1,
)
from app.contracts.structure import (
    Language,
    SourceDescriptorV1,
    SourceFileV1,
    SourceInputV1,
    SourcePolicyV1,
    SourceUnitV1,
    UnitLanguage,
)
from app.domain.errors import PersistenceError


class SourceIntegrityError(PersistenceError):
    pass


DIALECTS: dict[str, Language] = STRUCTURAL_DIALECTS


class AdmittedArchive(Protocol):
    @property
    def archive(self) -> SourceDescriptorV1: ...
    @property
    def manifest(self) -> SourceDescriptorV1: ...
    @property
    def files(self) -> tuple[SourceFileV1, ...]: ...
    @property
    def policy(self) -> SourcePolicyV1: ...


def _read_input(root: Path, filename: str, maximum: int) -> bytes:
    if filename not in {"archive.zip", "manifest.json"}:
        raise SourceIntegrityError("source_integrity_error")
    fd = os.open(root / filename, os.O_RDONLY | os.O_NOFOLLOW)
    with os.fdopen(fd, "rb") as stream:
        info = os.fstat(stream.fileno())
        if not stat.S_ISREG(info.st_mode) or info.st_size > maximum:
            raise SourceIntegrityError("source_integrity_error")
        data = stream.read(maximum + 1)
    if len(data) > maximum:
        raise SourceIntegrityError("source_integrity_error")
    return data


def authenticate_archive(expected: AdmittedArchive, root: Path) -> bytes:
    archive = _read_input(root, expected.archive.path, 104857600)
    raw_manifest = _read_input(root, expected.manifest.path, 67108864)
    for raw, descriptor in [(archive, expected.archive), (raw_manifest, expected.manifest)]:
        if (
            len(raw) != descriptor.size_bytes
            or hashlib.sha256(raw).hexdigest() != descriptor.sha256
        ):
            raise SourceIntegrityError("source_integrity_error")
    manifest = ArtifactManifestV1.model_validate_json(raw_manifest)
    actual = inspect_zip_bytes(
        archive,
        expected.policy.admission,
        source_revision=manifest.source_revision,
        github_repository_id=manifest.github_repository_id,
    )
    if actual != manifest or actual.policy_hash != expected.policy.policy_hash:
        raise SourceIntegrityError("source_integrity_error")
    files = {file.path: file for file in expected.files}
    if set(files) != {entry.path for entry in manifest.entries}:
        raise SourceIntegrityError("source_integrity_error")
    for entry in manifest.entries:
        stored = files[entry.path]
        if (
            stored.sha256,
            stored.size_bytes,
            stored.eligible,
            stored.exclusion_reason,
            stored.language,
        ) != (
            entry.sha256,
            entry.size_bytes,
            entry.eligible,
            entry.reason,
            entry.language_hint,
        ):
            raise SourceIntegrityError("source_integrity_error")
    return archive


class AdmittedSourceReader:
    def __init__(self, input: SourceInputV1, root: Path):
        self.input = input
        self.root = root
        self.omitted: list[tuple[str, str]] = []
        self.configs: list[dict[str, str]] = []
        self.requested = 0

    def read_binaries(self) -> list[tuple[SourceFileV1, bytes]]:
        """Every eligible native binary of the admitted archive, verified against its manifest hash.

        Binaries are never decoded as text; ``read_selected`` skips them (ADR 0017).
        """
        return self._read_typed(BINARY_LANGUAGES)

    def read_bundles(self) -> list[tuple[SourceFileV1, bytes]]:
        """Every eligible JavaScript bundle (``dist/``, ``build/``), as verified bytes.

        Bundles are analysed as bytes by their own analyzer; ``read_selected`` skips them.
        """
        return self._read_typed(BUNDLE_LANGUAGES)

    def _read_typed(self, languages: frozenset[str]) -> list[tuple[SourceFileV1, bytes]]:
        expected = self.input
        archive = authenticate_archive(expected, self.root)
        files = {file.path: file for file in expected.files}
        found: list[tuple[SourceFileV1, bytes]] = []
        with zipfile.ZipFile(io.BytesIO(archive)) as source:
            for info in source.infolist():
                if info.is_dir():
                    continue
                path = (
                    info.filename.split("/", 1)[1]
                    if expected.policy.strip_single_root
                    else info.filename
                )
                stored = files.get(path)
                if stored is None or not stored.eligible or stored.language not in languages:
                    continue
                self.requested += 1
                admission = expected.policy.admission
                if (
                    not isinstance(admission, AdmissionPolicyV5)
                    or stored.size_bytes > admission.binary_file_bytes
                ):
                    raise SourceIntegrityError("source_integrity_error")
                data = bytearray()
                with source.open(info) as stream:
                    while block := stream.read(65536):
                        if len(data) + len(block) > stored.size_bytes:
                            raise SourceIntegrityError("source_integrity_error")
                        data.extend(block)
                raw = bytes(data)
                if (
                    len(raw) != stored.size_bytes
                    or hashlib.sha256(raw).hexdigest() != stored.sha256
                ):
                    raise SourceIntegrityError("source_integrity_error")
                found.append((stored, raw))
        found.sort(key=lambda item: item[0].path.encode())
        return found

    def read_selected(self) -> tuple[SourceUnitV1, ...]:
        expected = self.input
        archive = authenticate_archive(expected, self.root)
        files = {file.path: file for file in expected.files}
        units: list[SourceUnitV1] = []
        total = config_bytes = 0
        dialects = FACT_DIALECTS if "ast_facts" in expected.config.adapters else DIALECTS
        with zipfile.ZipFile(io.BytesIO(archive)) as source:
            paths = {}
            for info in source.infolist():
                if info.is_dir():
                    continue
                path = (
                    info.filename.split("/", 1)[1]
                    if expected.policy.strip_single_root
                    else info.filename
                )
                paths[path] = info
            for path in sorted(files, key=lambda p: p.encode()):
                stored = files[path]
                in_scope = not expected.config.include_prefixes or any(
                    path == p or path.startswith(p + "/") for p in expected.config.include_prefixes
                )
                if (
                    not stored.eligible
                    or not in_scope
                    or stored.language in BINARY_LANGUAGES | BUNDLE_LANGUAGES
                ):
                    continue  # binaries have their own analyzer (ADR 0017); never read them as text
                language: UnitLanguage | None = dialects.get(Path(path).suffix.casefold())
                if dialects is FACT_DIALECTS and is_manifest(path):
                    language = "manifest"  # a manifest wins over its suffix (Package.swift)
                is_config = (language is None and Path(path).name == "package.json") or (
                    Path(path).name.startswith("tsconfig") and path.endswith((".json", ".jsonc"))
                )
                if language:
                    self.requested += 1
                    if (
                        len(units) >= expected.config.limits.source_files
                        or total + stored.size_bytes > expected.config.limits.source_bytes
                    ):
                        self.omitted.append((path, "source_capacity"))
                        continue
                elif not is_config:
                    continue
                if is_config and (
                    len(self.configs) >= expected.config.limits.config_files
                    or stored.size_bytes > expected.config.limits.config_file_bytes
                    or config_bytes + stored.size_bytes > expected.config.limits.config_bytes
                ):
                    continue
                if stored.size_bytes > expected.config.limits.file_bytes:
                    raise SourceIntegrityError("source_integrity_error")
                data = bytearray()
                with source.open(paths[path]) as stream:
                    while block := stream.read(65536):
                        if len(data) + len(block) > stored.size_bytes:
                            raise SourceIntegrityError("source_integrity_error")
                        data.extend(block)
                raw = bytes(data)
                if (
                    len(raw) != stored.size_bytes
                    or hashlib.sha256(raw).hexdigest() != stored.sha256
                ):
                    raise SourceIntegrityError("source_integrity_error")
                if language:
                    units.append(
                        SourceUnitV1(
                            file_id=stored.file_id,
                            path=path,
                            sha256=stored.sha256,
                            data=raw,
                            language=language,
                        )
                    )
                    total += len(raw)
                else:
                    self.configs.append({"path": path, "text": raw.decode("utf-8")})
                    config_bytes += len(raw)
        return tuple(units)
