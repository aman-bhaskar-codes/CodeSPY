"""Build both web entries and merge them into one directory the host's web server serves.

The classic shell (``frontend/dist``, entry ``index.html``) and the VS Code workbench
(``frontend/dist-vscode``, entry ``vscode.html``) are separate Vite builds that both write into an
``assets/`` and a ``fonts/`` directory. Their file names carry content hashes, so the two can share
one root as long as no same-named file differs; this script merges them and refuses if one does.

    python scripts/build_host_web.py --out work/host-web [--skip-build]
"""

import argparse
import filecmp
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
FRONTEND = ROOT / "frontend"
ENTRIES = {"dist": "index.html", "dist-vscode": "vscode.html"}


def merge(sources: list[Path], out: Path) -> int:
    """Copy every source tree into ``out``; return the file count. Differing same-named files fail."""
    if out.exists():
        shutil.rmtree(out)
    out.mkdir(parents=True)
    count = 0
    for source in sources:
        for path in sorted(p for p in source.rglob("*") if p.is_file()):
            if path.name in {".DS_Store", ".gitkeep"}:
                continue
            target = out / path.relative_to(source)
            if target.exists():
                if not filecmp.cmp(path, target, shallow=False):
                    raise SystemExit(
                        f"two builds write different {target.relative_to(out)}"
                    )
                continue
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(path, target)
            count += 1
    return count


def build() -> None:
    subprocess.run(["npm", "run", "build"], cwd=FRONTEND, check=True)
    subprocess.run(
        ["npx", "vite", "build", "--config", "vite.config.vscode.ts"],
        cwd=FRONTEND,
        check=True,
    )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument(
        "--skip-build", action="store_true", help="merge what is already built"
    )
    args = parser.parse_args(argv)
    if not args.skip_build:
        build()
    sources = [FRONTEND / name for name in ENTRIES]
    for source, entry in zip(sources, ENTRIES.values(), strict=True):
        if not (source / entry).is_file():
            raise SystemExit(f"{source} has no {entry}; build first")
    print(f"merged {merge(sources, args.out)} files into {args.out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
