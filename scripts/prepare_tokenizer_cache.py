"""Build the offline tokenizer cache the index tests and indexer need, from a local file.

Usage: ``python scripts/prepare_tokenizer_cache.py SOURCE [--out work/tokenizer-cache]``.
SOURCE is a ``cl100k_base.tiktoken`` file already on this machine. Nothing is downloaded:
the file must hash to the pinned digest, or the script refuses.
"""

import argparse
import hashlib
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))
from app.contracts.indexing import TOKENIZER_SHA256
from app.indexing.entrypoint import VOCAB_FILE


def prepare(source: Path, out: Path) -> Path:
    data = source.read_bytes()
    if hashlib.sha256(data).hexdigest() != TOKENIZER_SHA256:
        raise SystemExit("refused: the file does not match the pinned tokenizer digest")
    out.mkdir(parents=True, exist_ok=True)
    (out / VOCAB_FILE).write_bytes(data)
    return out


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    parser.add_argument("--out", type=Path, default=ROOT / "work" / "tokenizer-cache")
    args = parser.parse_args()
    print(prepare(args.source, args.out))
