import hashlib
from types import SimpleNamespace
from unittest.mock import AsyncMock
from uuid import uuid4

import pytest
from app.contracts.architecture_report import EvidenceRefV1
from app.contracts.ingestion import AdmissionPolicyV1, ObjectDescriptor
from app.contracts.structure import SourceFileV1
from app.domain.source_ranges import SourceRangeV1
from app.services.analysis_sources import LocatedSource
from app.services.architecture_blueprint import BlueprintEvidenceVerifier


@pytest.mark.parametrize("changed", [False, True])
async def test_evidence_requires_the_admitted_digest_and_matching_coordinates(changed):
    data = b"import pathlib\n"
    digest = hashlib.sha256(data).hexdigest()
    file = SourceFileV1(
        file_id=uuid4(), path="main.py", sha256=digest, size_bytes=len(data), eligible=True
    )
    descriptor = ObjectDescriptor(key="test/object", sha256=digest, size_bytes=len(data))
    source = LocatedSource(descriptor, descriptor, (file,), AdmissionPolicyV1(), None)
    report = SimpleNamespace(org_id=uuid4(), repository_id=uuid4(), snapshot_id=uuid4())
    reader = AsyncMock()
    reader.read.return_value = b"import secrets\n" if changed else data
    verifier = BlueprintEvidenceVerifier(report, source, reader)
    span = SourceRangeV1(
        start_byte=0, end_byte=14, start_line=1, end_line=1, start_col=0, end_col=14
    )
    ref = EvidenceRefV1(file_id=file.file_id, path=file.path, fact="import", range=span)
    citation = await verifier.cite(ref)
    if changed:
        assert citation is None
    else:
        assert citation and digest in citation and "main.py:1" in citation
    assert await verifier.cite(ref.model_copy(update={"path": "elsewhere.py"})) is None
    wrong_coordinates = span.model_copy(update={"end_col": 13})
    assert await verifier.cite(ref.model_copy(update={"range": wrong_coordinates})) is None
    assert await verifier.cite(ref, exact_quote="import secrets") is None
    assert bool(await verifier.cite(ref, exact_quote="import pathlib")) is not changed
    assert reader.read.await_count == 1
