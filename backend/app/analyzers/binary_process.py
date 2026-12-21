"""Per-file external deadline for binary extraction, mirroring facts_process (ADR 0017).

The child reads the sample from a path the broker materialised instead of taking it through JSON, so
a 50 MB binary costs no encoding. The child has no network and the parent kills it at the deadline.
"""

import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path
from uuid import UUID

from app.contracts.binary_facts import BinaryFileFactsV1

MAX_OUTPUT = 32 * 1024 * 1024


def extract_binary_isolated(
    file_id: UUID, path: str, sample: Path, expected_sha256: str, seconds: int
) -> BinaryFileFactsV1:
    request = json.dumps({"file_id": str(file_id), "path": path, "sample": str(sample)})
    with tempfile.TemporaryFile() as output, tempfile.TemporaryFile() as errors:
        result = subprocess.run(
            [sys.executable, "-m", "app.analyzers.binary_process"],
            input=request.encode(),
            stdout=output,
            stderr=errors,
            timeout=seconds,
            check=False,
            env={
                "PATH": "/usr/local/bin:/usr/bin:/bin",
                "PYTHONPATH": os.environ.get("PYTHONPATH", ""),
            },
        )
        if result.returncode:
            raise ValueError("analyzer_output_invalid")
        output.seek(0)
        raw = output.read(MAX_OUTPUT + 1)
        if len(raw) > MAX_OUTPUT:
            raise ValueError("analyzer_output_invalid")
    facts = BinaryFileFactsV1.model_validate_json(raw)
    if facts.file_id != file_id or facts.sha256 != expected_sha256:
        raise ValueError("source_integrity_error")
    return facts


def main() -> None:
    from app.analyzers.binary.extract import extract_binary_facts

    request = json.loads(sys.stdin.buffer.read(65536))
    data = Path(request["sample"]).read_bytes()
    facts = extract_binary_facts(UUID(request["file_id"]), request["path"], data)
    sys.stdout.write(facts.model_dump_json())


if __name__ == "__main__":
    main()
