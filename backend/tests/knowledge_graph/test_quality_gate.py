# ruff: noqa: E501
"""The graph quality gate (labelled fixtures, metrics, a two-point tolerance) stays wired and honest."""

import importlib.util
import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
SCRIPT = ROOT / "scripts" / "kg_eval.py"


def load():
    spec = importlib.util.spec_from_file_location("kg_eval", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    sys.modules["kg_eval"] = module
    spec.loader.exec_module(module)
    return module


def test_the_fixtures_meet_the_stored_baseline():
    result = subprocess.run(  # noqa: S603
        [sys.executable, str(SCRIPT), "--check"], capture_output=True, text=True, check=False
    )
    assert result.returncode == 0, result.stderr


def test_every_labelled_fixture_has_every_call_labelled_and_every_symbol_found():
    kg = load()
    metrics = kg.run_fixtures()
    assert set(metrics) == {
        "go",
        "java",
        "rust",
        "javascript",
        "typescript",
        "python",
        "go_service",
        "java_service",
        "js_service",
        "python_app",
        "rust_cli",
    }
    for lang, m in metrics.items():
        assert m["unlabelled_calls"] == 0, (lang, m["_unlabelled"])
        assert m["symbol_recall"] in (1.0, None), (lang, m["_missing_symbols"])


def test_a_drop_of_more_than_two_points_fails_and_a_small_one_does_not():
    kg = load()
    baseline = json.loads(kg.BASELINE.read_text())
    metrics = {
        lang: {**m, "unlabelled_calls": 0, "_unlabelled": [], "_issues": []}
        for lang, m in baseline.items()
    }
    assert kg.check(metrics) == []
    metrics["go"] = {
        **metrics["go"],
        "precision_resolved": baseline["go"]["precision_resolved"] - 0.019,
    }
    assert kg.check(metrics) == []
    metrics["go"] = {
        **metrics["go"],
        "precision_resolved": baseline["go"]["precision_resolved"] - 0.03,
    }
    assert any("go: precision_resolved fell" in p for p in kg.check(metrics))
    metrics["go"] = {**metrics["go"], "unlabelled_calls": 2, "_unlabelled": ["x"]}
    assert any("carry no label" in p for p in kg.check(metrics))


def test_the_known_gaps_stay_visible_in_the_fixture_results():
    """Two real misses the labelled fixtures show; fixing either raises the baseline, never lowers it."""
    kg = load()
    metrics = kg.run_fixtures()
    assert any(
        "this.store.get" in i or "lib/cache.js:3 get" in i for i in metrics["javascript"]["_issues"]
    )  # a library call named like a method of ours
    assert any(
        "src/lib.rs:8 describe" in i for i in metrics["rust"]["_issues"]
    )  # a call inside a macro is not extracted
    assert metrics["python"]["call_site_recall"] is None  # no call facts for Python yet
    # an entrypoint registered through a call the rules do not know (Flask add_url_rule) is missed
    assert metrics["python_app"]["_entrypoints_missed"] == ["http_route|GET /legacy"]
    assert metrics["python_app"]["feature_ari"] is None  # no call facts, so no features to compare
