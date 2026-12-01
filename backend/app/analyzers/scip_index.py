# ruff: noqa: E501
"""Runs the pinned ``scip-typescript`` indexer over admitted JavaScript and TypeScript units (KG-3).

This runs inside the analysis container: no network, read-only root, a bounded temporary directory. The units come from
``AdmittedSourceReader`` (archive hash checked, paths normalised, eligibility enforced), they are written under a fresh
directory, and the indexer is started with a fixed argument list (no shell, no repository-controlled option, a scrubbed
environment). The indexer type-checks the sources; it does not run them and does not install their dependencies, so
precision is lower where a project depends on packages that are not present. It never reads files outside the directory.
"""

import subprocess
from collections.abc import Sequence
from pathlib import Path, PurePosixPath

from app.contracts.structure import SourceUnitV1

INDEXER = Path(
    "/opt/codespy/tools/scip-typescript/node_modules/@sourcegraph/scip-typescript/dist/src/main.js"
)
NODE = Path("/usr/local/bin/node")
LANGUAGES = frozenset({"javascript", "jsx", "typescript", "tsx"})
MAX_TOTAL_BYTES = 24 * 1024 * 1024  # the container's /tmp is 32 MiB
MAX_UNITS = 5000
MAX_INDEX_BYTES = 16 * 1024 * 1024
TSCONFIG = (
    '{"compilerOptions":{"target":"ES2022","module":"commonjs","allowJs":true,"checkJs":false,'
    '"noEmit":true,"skipLibCheck":true,"strict":false,"esModuleInterop":true,"jsx":"preserve"},'
    '"include":["**/*"],"exclude":["node_modules"]}'
)


class ScipRunError(RuntimeError):
    """The indexer could not produce an index; the message is a short fixed reason, never repository text."""


def selected(units: Sequence[SourceUnitV1]) -> list[SourceUnitV1]:
    return [u for u in units if u.language in LANGUAGES]


def run_scip_typescript(
    units: Sequence[SourceUnitV1],
    workdir: Path,
    *,
    timeout: float,
    indexer: Path = INDEXER,
    node: Path = NODE,
) -> bytes:
    """Index ``units`` and return the raw SCIP index. ``workdir`` must be a new, empty directory."""
    chosen = selected(units)
    if not chosen:
        raise ScipRunError("no_typescript_sources")
    if len(chosen) > MAX_UNITS or sum(len(u.data) for u in chosen) > MAX_TOTAL_BYTES:
        raise ScipRunError("sources_too_large")
    if workdir.is_symlink() or not workdir.is_dir() or any(workdir.iterdir()):
        raise ScipRunError("workdir_not_empty")
    root = workdir.resolve()
    for unit in chosen:
        relative = PurePosixPath(unit.path)
        if relative.is_absolute() or ".." in relative.parts or "node_modules" in relative.parts:
            raise ScipRunError("unsafe_path")
        target = (root / relative).resolve()
        if root not in target.parents:
            raise ScipRunError("unsafe_path")
        target.parent.mkdir(parents=True, exist_ok=True)
        with target.open("xb") as stream:
            stream.write(unit.data)
    (root / "tsconfig.json").write_text(TSCONFIG)
    output = root / ".codespy-index.scip"
    environment = {
        "PATH": "/usr/local/bin:/usr/bin:/bin",
        "HOME": str(root),
        "TMPDIR": str(root),
        "NODE_OPTIONS": "--max-old-space-size=512",
        "NO_COLOR": "1",
    }
    try:
        done = subprocess.run(  # noqa: S603 - fixed argument list, no shell, no repository-controlled value
            [
                str(node),
                str(indexer),
                "index",
                "--output",
                str(output),
                "--no-progress-bar",
                "--no-global-caches",
            ],
            cwd=root,
            env=environment,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            timeout=timeout,
            check=False,
        )
    except subprocess.TimeoutExpired:
        raise ScipRunError("indexer_timeout") from None
    except OSError:
        raise ScipRunError("indexer_unavailable") from None
    if done.returncode != 0 or output.is_symlink() or not output.is_file():
        raise ScipRunError("indexer_failed")
    size = output.stat().st_size
    if size == 0 or size > MAX_INDEX_BYTES:
        raise ScipRunError("index_size")
    return output.read_bytes()
