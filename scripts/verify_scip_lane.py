"""Run the precise-index lane inside the built analysis image on the stored TypeScript fixture and score it.

    python scripts/verify_scip_lane.py --image-file work/img/analysis-scip.iid

The image must be built with scripts/build_analysis_image.py. The sources are the committed fixture under
evals/kg/scip/scip-typescript-hard; nothing from outside the repository is read, and the container has no network.
"""

import argparse
import asyncio
import hashlib
import io
import sys
import tempfile
import zipfile
from pathlib import Path
from uuid import uuid4

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "backend"), str(ROOT / "backend" / "tests"), str(ROOT)]

from app.admission.zip_inventory import inspect_zip_bytes
from app.analyzers.runner import DockerAnalysisRunner
from app.analyzers.scip_import import decode_index, merge_scip
from app.contracts.ingestion import AdmissionPolicyV1
from app.contracts.structure import (
    AnalysisConfigV1,
    SourceDescriptorV1,
    SourceFileV1,
    SourceInputV1,
    SourcePolicyV1,
)
from tests.knowledge_graph.test_scip_import import (
    HARD,
    call_pairs,
    graph_of,
    score,
)


async def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--image-file", type=Path, required=True)
    args = parser.parse_args()
    names = sorted(str(p.relative_to(HARD)) for p in (HARD / "src").rglob("*.ts"))
    sources = {n: (HARD / n).read_bytes() for n in names}
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        for name, data in sources.items():
            archive.writestr(name, data)
    raw = buffer.getvalue()
    with tempfile.TemporaryDirectory(prefix="scip-lane-") as work:
        runner = DockerAnalysisRunner(
            args.image_file.read_text().strip(), Path(work) / "runner"
        )
        toolchain = await runner.readiness()
        policy = AdmissionPolicyV1()
        manifest = inspect_zip_bytes(raw, policy)
        encoded = manifest.model_dump_json().encode()
        config = AnalysisConfigV1(toolchain_hash=toolchain, adapters=("ast_facts",))
        source = SourceInputV1(
            archive=SourceDescriptorV1(
                path="archive.zip",
                sha256=hashlib.sha256(raw).hexdigest(),
                size_bytes=len(raw),
            ),
            manifest=SourceDescriptorV1(
                path="manifest.json",
                sha256=hashlib.sha256(encoded).hexdigest(),
                size_bytes=len(encoded),
            ),
            policy=SourcePolicyV1(policy_hash=policy.digest(), admission=policy),
            files=tuple(
                SourceFileV1(
                    file_id=uuid4(),
                    path=e.path,
                    sha256=e.sha256,
                    size_bytes=e.size_bytes,
                    language=e.language_hint,
                    eligible=e.eligible,
                    exclusion_reason=e.reason,
                )
                for e in manifest.entries
            ),
            config=config,
            config_hash=config.semantic_hash(),
            toolchain_hash=toolchain,
            request_nonce="verify-scip-lane",
        )
        root = Path(work) / "input"
        root.mkdir()
        (root / "archive.zip").write_bytes(raw)
        (root / "manifest.json").write_bytes(encoded)
        index = decode_index(await runner.index_scip(source, root))
    print(
        f"container index: tool={index.tool} {index.tool_version}, {len(index.documents)} documents"
    )
    graph = graph_of({n: ("typescript", sources[n].decode()) for n in names})
    before = score(call_pairs(graph))
    merge_scip(graph, index, sources)
    after = score(call_pairs(graph))
    print(f"heuristic precision/recall {before}; with the container's index {after}")
    return 0 if after == (1.0, 1.0) else 1


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
