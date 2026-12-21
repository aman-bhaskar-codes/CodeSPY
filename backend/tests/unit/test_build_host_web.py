"""Merging the two web builds shares hashed files and refuses a same-named file that differs."""

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))
from scripts.build_host_web import merge


def tree(root: Path, files: dict[str, str]) -> Path:
    for name, text in files.items():
        (root / name).parent.mkdir(parents=True, exist_ok=True)
        (root / name).write_text(text)
    return root


def test_merge_combines_entries_and_shares_identical_files(tmp_path):
    a = tree(tmp_path / "a", {"index.html": "i", "assets/x-1.js": "x", "fonts/f.woff2": "f"})
    b = tree(tmp_path / "b", {"vscode.html": "v", "assets/y-2.js": "y", "fonts/f.woff2": "f"})
    out = tmp_path / "out"
    assert merge([a, b], out) == 5
    assert (out / "index.html").read_text() == "i" and (out / "vscode.html").read_text() == "v"


def test_merge_refuses_a_collision_and_skips_junk(tmp_path):
    a = tree(tmp_path / "a", {"assets/x.js": "1", ".DS_Store": "junk"})
    b = tree(tmp_path / "b", {"assets/x.js": "2"})
    with pytest.raises(SystemExit, match="different"):
        merge([a, b], tmp_path / "out")
    assert not (tmp_path / "out" / ".DS_Store").exists()
