"""Build the offline scanner image from a disposable whitelisted context, never the checkout.

The image is Linux x86_64 only (hashed requirements and the Gitleaks release are x86_64), so the
build passes ``--platform linux/amd64``; on an ARM host Docker emulates it and is slow. Dependencies
and the Gitleaks archive are downloaded and verified by hash during the build, never at run time.
"""

import argparse
import hashlib
import json
import shutil
import subprocess
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCANNER = ROOT / "infra/scanner"
FILES = (
    "Dockerfile",
    "requirements.txt",
    "install_gitleaks.py",
    "build_manifest.py",
    "runtime-layout.json",
)


def stage(target: Path) -> str:
    """Copy the whitelist into ``target``; the digest covers every staged byte and path."""
    digest = hashlib.sha256()

    def put(source: Path, relative: str) -> None:
        if source.is_symlink() or not source.is_file():
            raise ValueError(f"regular file required: {relative}")
        destination = target / relative
        destination.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(source, destination)
        digest.update(relative.encode() + b"\0" + source.read_bytes())

    for name in FILES:
        put(SCANNER / name, "infra/scanner/" + name)
    for rule in sorted((SCANNER / "rules").iterdir()):
        put(rule, "infra/scanner/rules/" + rule.name)
    for source in sorted((ROOT / "backend/app").rglob("*.py")):
        if "__pycache__" in source.parts:
            continue
        put(
            source, "backend/app/" + source.relative_to(ROOT / "backend/app").as_posix()
        )
    return digest.hexdigest()


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--image-out", type=Path, required=True)
    args = parser.parse_args()
    if args.image_out.exists() or args.image_out.is_symlink():
        raise ValueError("new owned image output required")
    args.image_out.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    (ROOT / "work").mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(
        prefix="scanner-build-", dir=ROOT / "work"
    ) as directory:
        context = Path(directory)
        source_hash = stage(context)
        # The Dockerfile paths are relative to the context root, which mirrors the repository.
        subprocess.run(
            [
                "docker",
                "build",
                "--platform",
                "linux/amd64",
                "--file",
                str(context / "infra/scanner/Dockerfile"),
                "--label",
                "codespy.scanner.source-hash=" + source_hash,
                "--iidfile",
                str(args.image_out.absolute()),
                str(context),
            ],
            check=True,
            cwd=ROOT,
        )
    args.image_out.chmod(0o600)
    print(
        json.dumps(
            {"image_id": args.image_out.read_text().strip(), "source_hash": source_hash}
        )
    )


if __name__ == "__main__":
    main()
