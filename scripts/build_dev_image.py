"""Build and check the dev image (DE-4). Needs Docker and network access (base image, toolchain downloads).

    python scripts/build_dev_image.py                  # build codespy-dev-universal:dev for this machine's architecture, then smoke-test
    python scripts/build_dev_image.py --smoke-only     # only run the smoke checks on an existing image
    python scripts/build_dev_image.py --update-base    # re-resolve ubuntu:24.04 to a digest and store it in infra/dev-image/base.digest

The base image is pinned by digest (base.digest) and each toolchain download by the SHA-256 in pins.toml (refresh with
infra/dev-image/update_pins.py); the Dockerfile refuses a download whose hash differs.
"""

import argparse
import platform
import subprocess
import sys
import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DIR = ROOT / "infra" / "dev-image"
TAG = "codespy-dev-universal:dev"
BASE_TAG = "ubuntu:24.04"
ARGS = {
    "node": ("NODE_URL", "NODE_SHA256"),
    "go": ("GO_URL", "GO_SHA256"),
    "jdk": ("JDK_URL", "JDK_SHA256"),
    "rustup": ("RUSTUP_URL", "RUSTUP_SHA256"),
    "mise": ("MISE_URL", "MISE_SHA256"),
    "uv": ("UV_URL", "UV_SHA256"),
}


def run(*cmd: str, check: bool = True) -> subprocess.CompletedProcess[str]:
    return subprocess.run(cmd, check=check, text=True, capture_output=False)


def arch() -> str:
    machine = platform.machine().lower()
    return {
        "arm64": "aarch64",
        "aarch64": "aarch64",
        "x86_64": "x86_64",
        "amd64": "x86_64",
    }[machine]


def base_digest(update: bool) -> str:
    stored = DIR / "base.digest"
    if stored.is_file() and not update:
        return stored.read_text().strip()
    run("docker", "pull", BASE_TAG)
    out = subprocess.run(
        [
            "docker",
            "image",
            "inspect",
            BASE_TAG,
            "--format",
            "{{index .RepoDigests 0}}",
        ],
        check=True,
        capture_output=True,
        text=True,
    ).stdout.strip()
    digest = out.split("@", 1)[1]
    stored.write_text(f"ubuntu@{digest}\n")
    return f"ubuntu@{digest}"


def build(update_base: bool) -> int:
    pins = tomllib.loads((DIR / "pins.toml").read_text())[arch()]
    command = [
        "docker",
        "build",
        "--tag",
        TAG,
        "--build-arg",
        f"BASE_IMAGE={base_digest(update_base)}",
    ]
    for name, (url_arg, sha_arg) in ARGS.items():
        command += [
            "--build-arg",
            f"{url_arg}={pins[name]['url']}",
            "--build-arg",
            f"{sha_arg}={pins[name]['sha256']}",
        ]
    command.append(str(DIR))
    return run(*command, check=False).returncode


def smoke() -> int:
    command = [
        "docker", "run", "--rm", "--network", "none", "--read-only", "--cap-drop", "ALL",
        "--security-opt", "no-new-privileges", "--memory", "2g", "--pids-limit", "512",
        "--tmpfs", "/tmp:rw,exec,size=512m",
        "--tmpfs", "/home/dev:rw,exec,size=512m,uid=1000,gid=1000",
        "-v", f"{DIR / 'smoke'}:/smoke:ro", "-v", f"{DIR / 'smoke.sh'}:/smoke.sh:ro",
        TAG, "bash", "/smoke.sh",
    ]  # fmt: skip
    return run(*command, check=False).returncode


def main() -> int:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("--smoke-only", action="store_true")
    parser.add_argument("--update-base", action="store_true")
    args = parser.parse_args()
    if not args.smoke_only:
        code = build(args.update_base)
        if code:
            return code
    return smoke()


if __name__ == "__main__":
    sys.exit(main())
