# ruff: noqa: E501
"""The indexer driver: bounds and safety always; a real run when the pinned tool is installed (``npm ci`` in tools/scip-typescript)."""

import hashlib
import shutil
from pathlib import Path
from uuid import uuid4

import pytest
from app.analyzers.scip_import import decode_index, merge_scip
from app.analyzers.scip_index import (
    ScipRunError,
    run_scip_typescript,
)
from app.contracts.structure import SourceUnitV1

from tests.knowledge_graph.test_scip_import import HARD, call_pairs, hard_graph, score

ROOT = Path(__file__).resolve().parents[3]
INDEXER = ROOT / "tools/scip-typescript/node_modules/@sourcegraph/scip-typescript/dist/src/main.js"
NODE = shutil.which("node")


def unit(path: str, data: bytes, language: str = "typescript") -> SourceUnitV1:
    return SourceUnitV1(
        file_id=uuid4(),
        path=path,
        sha256=hashlib.sha256(data).hexdigest(),
        data=data,
        language=language,  # type: ignore[arg-type]
    )


def test_without_typescript_sources_nothing_is_run(tmp_path):
    with pytest.raises(ScipRunError, match="no_typescript_sources"):
        run_scip_typescript([unit("a.py", b"x=1\n", "python")], tmp_path, timeout=5)


@pytest.mark.parametrize("path", ["../escape.ts", "/abs.ts", "node_modules/p/i.ts", "a/../../b.ts"])
def test_unsafe_paths_are_refused_before_anything_is_written(tmp_path, path):
    # SourceUnitV1 normalises paths, so build the unit and then override the path as a hostile reader bug would
    good = unit("ok.ts", b"export const a = 1;\n")
    object.__setattr__(good, "path", path)
    with pytest.raises(ScipRunError, match="unsafe_path"):
        run_scip_typescript([good], tmp_path, timeout=5, indexer=INDEXER)
    assert not any(tmp_path.iterdir())


def test_a_non_empty_workdir_and_a_missing_indexer_are_refused(tmp_path):
    (tmp_path / "x").write_text("x")
    with pytest.raises(ScipRunError, match="workdir_not_empty"):
        run_scip_typescript([unit("a.ts", b"let a = 1;\n")], tmp_path, timeout=5)
    empty = tmp_path / "work"
    empty.mkdir()
    with pytest.raises(ScipRunError, match=r"indexer_(unavailable|failed)"):
        run_scip_typescript(
            [unit("a.ts", b"let a = 1;\n")], empty, timeout=5, node=tmp_path / "no-node"
        )


@pytest.mark.skipif(
    NODE is None or not INDEXER.is_file(), reason="run npm ci in tools/scip-typescript"
)
def test_the_pinned_indexer_produces_the_precision_the_stored_fixture_shows(tmp_path):
    graph, sources = hard_graph()
    units = [unit(path, data) for path, data in sources.items()]
    work = tmp_path / "work"
    work.mkdir()
    raw = run_scip_typescript(units, work, timeout=120, indexer=INDEXER, node=Path(NODE))
    index = decode_index(raw)
    assert index.tool == "scip-typescript" and index.tool_version == "0.6.2"
    merge_scip(graph, index, sources)
    assert score(call_pairs(graph)) == (1.0, 1.0)
    assert HARD.is_dir()
