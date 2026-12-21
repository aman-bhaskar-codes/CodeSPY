"""Pack the images the single-host deployment needs on this machine, and unpack them on the host.

The images are built on the owner's Mac (same arm64 architecture as the Graviton host) by the
existing build scripts; nothing is built or pulled on the host. ``pack`` saves them into one tar with
a manifest of image IDs and the tar's SHA-256, ``load`` verifies both on the host and prints the
``CODESPY_*``/``AGENT_*`` lines that name the images by ID. Docker is run through the plain CLI.

    python scripts/host_images.py pack --out work/host-images \\
        --image CODESPY_ADMISSION_IMAGE=sha256:... --image AGENT_SANDBOX_IMAGE=codespy-dev-universal:dev
    python scripts/host_images.py load --dir /srv/codespy/images        # on the host
"""

import argparse
import hashlib
import json
import re
import subprocess
import sys
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import Any

#: Settings that take an image, and whether the setting needs a ``sha256:`` image ID (else a tag).
KNOWN = {
    "CODESPY_ADMISSION_IMAGE": True,
    "CODESPY_SOURCE_READER_IMAGE": True,
    "CODESPY_ANALYSIS_IMAGE": True,
    "AGENT_SANDBOX_IMAGE": False,
    "AGENT_PREVIEW_BROWSER_IMAGE": False,
    "AGENT_BROWSER_ACTIONS_IMAGE": False,
}
HOST_ARCH = "arm64"
ID = re.compile(r"sha256:[0-9a-f]{64}")
Run = Callable[[Sequence[str]], str]


def docker(args: Sequence[str]) -> str:
    return subprocess.run(
        ["docker", *args], check=True, capture_output=True, text=True
    ).stdout


def inspect(run: Run, ref: str) -> tuple[str, str]:
    """The image ID and architecture of a local image."""
    out = run(
        ["image", "inspect", ref, "--format", "{{.Id}} {{.Architecture}}"]
    ).split()
    if len(out) != 2 or not ID.fullmatch(out[0]):
        raise SystemExit(f"cannot read the image {ref!r}")
    return out[0], out[1]


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def parse_images(items: Sequence[str]) -> dict[str, str]:
    images: dict[str, str] = {}
    for item in items:
        name, _, ref = item.partition("=")
        if name not in KNOWN or not ref:
            raise SystemExit(f"--image takes NAME=REF with NAME one of {sorted(KNOWN)}")
        images[name] = ref
    if not images:
        raise SystemExit("name at least one --image")
    return images


def pack(images: dict[str, str], out: Path, run: Run = docker) -> dict[str, Any]:
    out.mkdir(parents=True, exist_ok=True)
    entries: dict[str, dict[str, str]] = {}
    for name, ref in images.items():
        image_id, arch = inspect(run, ref)
        if arch != HOST_ARCH:
            raise SystemExit(f"{name}: {ref} is {arch}; the host runs {HOST_ARCH}")
        entries[name] = {"ref": ref, "id": image_id}
    tar = out / "images.tar"
    refs = sorted({e["id"] for e in entries.values()})
    if run is docker:
        subprocess.run(["docker", "save", "-o", str(tar), *refs], check=True)
    else:  # a test double: the tar only needs stable content
        tar.write_bytes("".join(refs).encode())
    manifest: dict[str, Any] = {
        "architecture": HOST_ARCH,
        "images": entries,
        "tar_sha256": sha256_file(tar),
    }
    (out / "manifest.json").write_text(
        json.dumps(manifest, indent=2, sort_keys=True) + "\n"
    )
    return manifest


def load(directory: Path, run: Run = docker) -> list[str]:
    """Verify the tar, load it, check every image ID, and return the environment lines."""
    manifest = json.loads((directory / "manifest.json").read_text())
    tar = directory / "images.tar"
    if sha256_file(tar) != manifest["tar_sha256"]:
        raise SystemExit("images.tar does not match its manifest; refusing to load it")
    if run is docker:
        subprocess.run(["docker", "load", "-i", str(tar)], check=True)
    lines = []
    for name, entry in sorted(manifest["images"].items()):
        image_id, arch = inspect(run, entry["id"])
        if image_id != entry["id"] or arch != HOST_ARCH:
            raise SystemExit(f"{name}: the loaded image differs from the manifest")
        lines.append(f"{name}={entry['id'] if KNOWN[name] else entry['ref']}")
    return lines


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = parser.add_subparsers(dest="command", required=True)
    packing = sub.add_parser("pack")
    packing.add_argument("--out", type=Path, required=True)
    packing.add_argument("--image", action="append", default=[])
    loading = sub.add_parser("load")
    loading.add_argument("--dir", type=Path, required=True)
    args = parser.parse_args(argv)
    if args.command == "pack":
        manifest = pack(parse_images(args.image), args.out)
        print(
            f"packed {len(manifest['images'])} images, tar sha256 {manifest['tar_sha256']}"
        )
    else:
        print("\n".join(load(args.dir)))
    return 0


if __name__ == "__main__":
    sys.exit(main())
