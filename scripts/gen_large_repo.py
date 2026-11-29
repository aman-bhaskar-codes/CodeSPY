"""Write a synthetic repository of JavaScript files to a directory (local use only; nothing is committed).

    python scripts/gen_large_repo.py OUT_DIR [FILES]       FILES defaults to 10000

The shape is a modest imitation of a real service: packages of about fifty files, each file with a handful of
functions that call each other, require sibling and cross-package modules and call into them, and one file in ten
registering an Express route. The same seed always gives the same repository, so measurements are comparable.
"""

import random
import sys
from pathlib import Path

FILES_PER_PACKAGE = 50
FUNCTIONS = 5


def generate(count: int, seed: int = 7):
    """Yield (relative path, source) for ``count`` files."""
    rng = random.Random(seed)
    packages = max(1, count // FILES_PER_PACKAGE)

    def path(index: int) -> str:
        return (
            f"pkg{index // FILES_PER_PACKAGE:04d}/mod{index % FILES_PER_PACKAGE:03d}.js"
        )

    for index in range(count):
        package = index // FILES_PER_PACKAGE
        targets = {rng.randrange(max(index, 1)) for _ in range(3)} if index else set()
        targets |= {rng.randrange(count) for _ in range(2)}
        targets.discard(index)
        lines = []
        names = []
        for n, target in enumerate(sorted(targets)):
            here, there = path(index).rsplit("/", 1)[0], path(target)
            relative = (
                f"./{there.rsplit('/', 1)[1][:-3]}"
                if there.startswith(here)
                else f"../{there[:-3]}"
            )
            lines.append(f"const m{n} = require('{relative}');")
            names.append(f"m{n}")
        if index % 10 == 0:
            lines.append("const express = require('express');\nconst app = express();")
        for f in range(FUNCTIONS):
            body = [f"  local{(f + 1) % FUNCTIONS}(x);"] if f < FUNCTIONS - 1 else []
            body += [
                f"  {name}.fn{rng.randrange(FUNCTIONS)}(x);"
                for name in names[: 1 + f % 3]
            ]
            lines.append(
                f"function fn{f}(x) {{\n"
                + "\n".join(body).replace("local", "fn")
                + "\n  return x;\n}\n"
            )
        if index % 10 == 0:
            lines.append(f"app.get('/pkg{package}/route{index}', fn0);")
        lines.append(
            "module.exports = { "
            + ", ".join(f"fn{f}" for f in range(FUNCTIONS))
            + " };"
        )
        yield path(index), "\n".join(lines) + "\n"
    _ = packages


def main() -> None:
    out = Path(sys.argv[1])
    count = int(sys.argv[2]) if len(sys.argv) > 2 else 10000
    for rel, source in generate(count):
        target = out / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(source)
    print(f"wrote {count} files under {out}")


if __name__ == "__main__":
    main()
