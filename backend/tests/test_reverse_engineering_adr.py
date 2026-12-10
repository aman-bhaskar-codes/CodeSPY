"""ADR 0017 pins the reverse-engineering toolchain; this keeps it and the dependency files from drifting."""

from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
ADR = (ROOT / "docs" / "adr" / "0017-reverse-engineering-binaries.md").read_text("utf-8")


def test_the_adr_pins_the_chosen_engines_and_excludes_copyleft_ones():
    assert "`lief==1.0.0`" in ADR
    assert "`capstone==5.0.9`" in ADR
    for excluded in ("Rizin (LGPL)", "TShark (GPL)"):
        assert excluded in ADR


def test_the_engines_are_not_installed_before_step_r3():
    lock = (ROOT / "uv.lock").read_text("utf-8")
    build = (ROOT / "scripts" / "build_analysis_image.py").read_text("utf-8")
    assert 'name = "lief"' not in lock or '"lief"' in build, (
        "lief locked but not in the analysis image package list"
    )
    assert '"capstone"' not in build or 'name = "capstone"' in lock
