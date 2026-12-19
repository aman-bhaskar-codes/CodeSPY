"""Index tests need the pinned tokenizer vocabulary; find it or skip with the reason."""

import os
from pathlib import Path

import pytest

DEFAULT = Path(__file__).resolve().parents[3] / "work" / "tokenizer-cache"


@pytest.fixture(autouse=True, scope="session")
def tokenizer_cache() -> None:
    if os.environ.get("TIKTOKEN_CACHE_DIR"):
        return
    from app.indexing.entrypoint import VOCAB_FILE

    if not (DEFAULT / VOCAB_FILE).is_file():
        return  # tests that need it skip below
    os.environ["TIKTOKEN_CACHE_DIR"] = str(DEFAULT)


@pytest.hookimpl(hookwrapper=True)
def pytest_runtest_makereport(item: pytest.Item, call: pytest.CallInfo[None]):  # type: ignore[no-untyped-def]
    outcome = yield
    report = outcome.get_result()
    if (
        call.excinfo is not None
        and not os.environ.get("TIKTOKEN_CACHE_DIR")
        and call.excinfo.errisinstance(KeyError)
        and "TIKTOKEN_CACHE_DIR" in str(call.excinfo.value)
    ):
        report.outcome = "skipped"
        report.longrepr = (
            str(item.fspath),
            0,
            "Skipped: tokenizer vocabulary missing; run scripts/prepare_tokenizer_cache.py "
            "with a local cl100k_base.tiktoken (see docs/SERVICES.md)",
        )
