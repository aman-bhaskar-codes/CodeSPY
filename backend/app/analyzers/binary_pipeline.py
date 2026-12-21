"""Static analysis of the admitted native binaries into a deterministic BinaryDraftV1 (ADR 0017)."""

import tempfile
from pathlib import Path

from app.analyzers.source import AdmittedSourceReader
from app.contracts.binary_facts import BinaryDraftV1, BinaryFileFactsV1
from app.contracts.structure import FileOmissionV1, SourceInputV1, StructuralCoverageV1


def analyze_binaries(source_input: SourceInputV1, root: Path) -> BinaryDraftV1:
    from app.analyzers.binary_process import extract_binary_isolated

    limits = source_input.config.limits
    reader = AdmittedSourceReader(source_input, root)
    results: list[BinaryFileFactsV1] = []
    omitted: list[tuple[str, str, object]] = []
    with tempfile.TemporaryDirectory() as scratch:
        for stored, data in reader.read_binaries():
            sample = Path(scratch) / "sample"
            sample.write_bytes(data)
            try:
                results.append(
                    extract_binary_isolated(
                        stored.file_id,
                        stored.path,
                        sample,
                        stored.sha256,
                        limits.operation_seconds,
                    )
                )
            except ValueError as problem:
                if str(problem) == "source_integrity_error":
                    raise
                omitted.append((stored.path, "binary_unparseable", stored.file_id))
            finally:
                sample.unlink(missing_ok=True)
    from app.analyzers.bundle.extract import extract_bundle_facts

    bundles = tuple(
        extract_bundle_facts(stored.file_id, stored.path, data)
        for stored, data in reader.read_bundles()
    )
    omissions = tuple(
        FileOmissionV1(file_id=file_id, path=path, reason=reason)  # type: ignore[arg-type]
        for path, reason, file_id in omitted
    )
    eligible = sum(1 for f in source_input.files if f.eligible)
    coverage = StructuralCoverageV1(
        requested_files=reader.requested,
        processed_files=len(results) + len(bundles),
        omitted_files=len(omissions),
        inventoried_files=len(source_input.files),
        eligible_files=eligible,
        excluded_files=len(source_input.files) - eligible,
        syntax="partial"
        if omissions or any(f.status == "partial" for f in results)
        else "complete",
        resolution="complete",
        framework="complete",
        graph="complete",
        omissions=omissions,
    )
    return BinaryDraftV1(
        request_nonce=source_input.request_nonce,
        config_hash=source_input.config_hash,
        toolchain_hash=source_input.toolchain_hash,
        archive_sha256=source_input.archive.sha256,
        policy_hash=source_input.policy.policy_hash,
        files=tuple(results),
        bundles=bundles,
        coverage=coverage,
    )
