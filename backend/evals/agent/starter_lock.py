"""Read a starter's npm lockfile: its inventory and the rules it must meet.

``python -m evals.agent.starter_lock <starter dir>`` rewrites ``INVENTORY.txt`` from the lockfile,
so the reviewed list of what the image installs can never drift from what it installs.
"""

import json
import re
import sys
from pathlib import Path
from typing import Any

REGISTRY = "https://registry.npmjs.org/"
#: Packages allowed to have an install script, each reviewed: it must not run in the image build.
REVIEWED_INSTALL_SCRIPTS = {
    "node_modules/fsevents": "macOS-only optional file watcher; skipped on Linux"
}
_RANGE = re.compile(r"^[\^~<>=*]|[xX*]$|\s|\|\||^latest$")


def load(starter: Path) -> tuple[dict[str, Any], dict[str, Any]]:
    manifest = json.loads((starter / "package.json").read_text())
    lock = json.loads((starter / "package-lock.json").read_text())
    return manifest, lock


def inventory(lock: dict[str, Any]) -> str:
    rows = []
    for path, item in lock["packages"].items():
        if not path:
            continue
        name = path.rsplit("node_modules/", 1)[1]
        kind = "dev" if item.get("dev") else "prod"
        optional = " optional" if item.get("optional") else ""
        rows.append(
            f"{name}@{item['version']} {kind}{optional} {item.get('license', '?')} "
            f"{item['integrity'][:19]}"
        )
    header = f"# {len(rows)} packages, from package-lock.json; regenerate, do not edit\n"
    return header + "\n".join(sorted(rows)) + "\n"


def problems(manifest: dict[str, Any], lock: dict[str, Any]) -> list[str]:
    """Everything that would let an install differ from the review."""
    found = []
    for group in ("dependencies", "devDependencies"):
        for name, wanted in manifest.get(group, {}).items():
            if _RANGE.search(wanted):
                found.append(f"{name} is not pinned to one exact version ({wanted})")
    for path, item in lock["packages"].items():
        if not path:
            continue
        if not str(item.get("resolved", "")).startswith(REGISTRY):
            found.append(f"{path} does not come from the npm registry")
        if not item.get("integrity"):
            found.append(f"{path} has no integrity hash")
        if not item.get("license"):
            found.append(f"{path} declares no license")
        if item.get("hasInstallScript") and path not in REVIEWED_INSTALL_SCRIPTS:
            found.append(f"{path} has an install script nobody reviewed")
    return found


if __name__ == "__main__":
    starter = Path(sys.argv[1])
    _, lock_data = load(starter)
    (starter / "INVENTORY.txt").write_text(inventory(lock_data))
