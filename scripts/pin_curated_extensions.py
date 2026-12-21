#!/usr/bin/env python3
"""Pin the curated extension list: for each entry without a pin, fetch the registry's latest version, run the same package checks the
gallery runs, and write the version and the package's SHA-256 into ``backend/app/services/extensions/curated.json``.

    python scripts/pin_curated_extensions.py            pin entries that have no version yet (reaches open-vsx.org)
    python scripts/pin_curated_extensions.py --repin    move every entry to the registry's latest version

Review the diff of curated.json before committing: a pin is a statement that a person looked at that exact package.
"""

import argparse
import asyncio
import hashlib
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

from app.adapters.extensions_openvsx import OpenVsxUpstream
from app.services.extensions.gallery import (
    CuratedExtension,
    GalleryError,
    check_package,
)

LIST = ROOT / "backend" / "app" / "services" / "extensions" / "curated.json"


async def main(repin: bool) -> int:
    rows = json.loads(LIST.read_text("utf-8"))
    upstream = OpenVsxUpstream()
    failed = 0
    for row in rows:
        if row.get("version") and row.get("sha256") and not repin:
            print(f"keep   {row['id']} {row['version']}")
            continue
        ext_id = row["id"].lower()
        latest = await upstream.latest(ext_id)
        if latest is None:
            print(f"MISSING {ext_id}: not found on the registry", file=sys.stderr)
            failed += 1
            continue
        try:
            data = await upstream.fetch(ext_id, latest.version)
            check_package(data, CuratedExtension(ext_id), latest.version)
        except GalleryError as problem:
            print(f"REFUSED {ext_id} {latest.version}: {problem}", file=sys.stderr)
            failed += 1
            continue
        row["version"] = latest.version
        row["sha256"] = hashlib.sha256(data).hexdigest()
        row["note"] = (
            f"pinned {latest.version}; publisher verified on the registry: {latest.verified_publisher}"
        )
        print(
            f"pinned {ext_id} {latest.version} {row['sha256'][:12]} ({len(data) // 1024} KiB)"
        )
    LIST.write_text(json.dumps(rows, indent=2) + "\n", "utf-8")
    return 1 if failed else 0


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--repin", action="store_true")
    sys.exit(asyncio.run(main(parser.parse_args().repin)))
