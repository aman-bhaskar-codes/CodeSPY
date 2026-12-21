"""Binary facts contracts and the broker validator: valid, boundary and hostile cases (ADR 0017)."""

import hashlib
from uuid import uuid4

import pytest
from app.contracts.binary_facts import (
    BinaryDiagnosticV1,
    BinaryDraftV1,
    BinaryFileFactsV1,
    BinaryStringV1,
    ByteRegionV1,
    DisassemblyWindowV1,
    InstructionV1,
    SectionFactV1,
)
from app.contracts.structure import StructuralCoverageV1
from app.services.binary_results import BinaryFactsError, validate_binary_facts
from pydantic import ValidationError

DATA = bytes(range(256)) * 4  # 1024 bytes


def region(offset: int, length: int, section: int | None = None) -> ByteRegionV1:
    return ByteRegionV1(file_offset=offset, length=length, section=section)


def facts(**over: object) -> BinaryFileFactsV1:
    base: dict[str, object] = {
        "file_id": uuid4(),
        "path": "bin/app",
        "sha256": hashlib.sha256(DATA).hexdigest(),
        "size": len(DATA),
        "format": "elf",
        "architecture": "x86_64",
        "bits": 64,
        "little_endian": True,
        "toolchain": "lief-1.0.0 capstone-5.0.9",
        "status": "parsed",
        "sections": (
            SectionFactV1(name=".text", region=region(64, 256), virtual_size=256, flags=("code",)),
            SectionFactV1(name=".data", region=region(320, 128), virtual_size=512, flags=("data",)),
        ),
    }
    base.update(over)
    return BinaryFileFactsV1.model_validate(base)


def string(text: str, offset: int, length: int, section: int | None = None) -> BinaryStringV1:
    return BinaryStringV1(
        encoding="ascii",
        text=text,
        sha256=hashlib.sha256(text.encode()).hexdigest(),
        region=region(offset, length, section),
    )


def test_a_faithful_description_is_accepted_and_its_digest_is_stable():
    valid = facts(strings=(string("hello", 70, 5, 0),))
    validate_binary_facts(valid, DATA)
    assert valid.facts_sha256() == valid.model_copy().facts_sha256()


def test_a_region_ending_exactly_at_the_end_of_the_file_is_accepted():
    validate_binary_facts(facts(strings=(string("tail", len(DATA) - 4, 4),)), DATA)


@pytest.mark.parametrize(("offset", "length"), [(len(DATA) - 3, 4), (len(DATA), 1), (2**30, 1)])
def test_a_region_past_the_end_of_the_file_is_rejected(offset: int, length: int):
    with pytest.raises(BinaryFactsError, match="past the end"):
        validate_binary_facts(facts(strings=(string("x", offset, length),)), DATA)


def test_a_section_table_entry_past_the_end_is_rejected():
    bad = SectionFactV1(name=".bss2", region=region(1000, 100), virtual_size=100)
    with pytest.raises(BinaryFactsError, match="section 2"):
        validate_binary_facts(facts(sections=(*facts().sections, bad)), DATA)


def test_a_region_that_names_a_section_must_lie_inside_it():
    with pytest.raises(BinaryFactsError, match="not inside the section"):
        validate_binary_facts(facts(strings=(string("x", 400, 4, 0),)), DATA)  # .text is 64..320


def test_a_region_naming_a_section_that_does_not_exist_is_rejected():
    with pytest.raises(BinaryFactsError, match="does not exist"):
        validate_binary_facts(facts(strings=(string("x", 70, 4, 7),)), DATA)


def test_facts_about_a_different_file_are_rejected():
    with pytest.raises(BinaryFactsError, match="different file"):
        validate_binary_facts(facts(), DATA + b"\x00")
    with pytest.raises(BinaryFactsError, match="different file"):
        validate_binary_facts(facts(sha256="0" * 64), DATA)


def test_duplicate_section_names_are_rejected_but_unnamed_ones_may_repeat():
    twin = SectionFactV1(name=".text", region=region(500, 8), virtual_size=8)
    with pytest.raises(BinaryFactsError, match="duplicate section name"):
        validate_binary_facts(facts(sections=(*facts().sections, twin)), DATA)
    blank = tuple(
        SectionFactV1(name="", region=region(500 + i, 1), virtual_size=1) for i in range(2)
    )
    validate_binary_facts(facts(sections=blank), DATA)


def test_a_disassembly_window_cannot_decode_more_bytes_than_its_region():
    window = DisassemblyWindowV1(
        label="entry",
        region=region(64, 3, 0),
        architecture="x86_64",
        instructions=(InstructionV1(address=0x1000, size=2, mnemonic="nop"),) * 2,
    )
    with pytest.raises(BinaryFactsError, match="more bytes"):
        validate_binary_facts(facts(disassembly=(window,)), DATA)


def test_the_contract_refuses_over_long_text_and_unknown_fields():
    with pytest.raises(ValidationError):
        string("x" * 257, 0, 1)
    with pytest.raises(ValidationError):
        facts(surprise=1)
    with pytest.raises(ValidationError):
        ByteRegionV1(file_offset=-1, length=1)


def test_a_file_with_parse_problems_cannot_claim_to_be_parsed():
    problem = BinaryDiagnosticV1(code="truncated_file", message="header cut short")
    with pytest.raises(ValidationError):
        facts(diagnostics=(problem,))
    assert facts(diagnostics=(problem,), status="partial").status == "partial"


def test_a_draft_cannot_carry_two_facts_for_one_file():
    one = facts()
    coverage = StructuralCoverageV1(
        inventoried_files=2, requested_files=2, processed_files=2, eligible_files=2
    )
    with pytest.raises(ValidationError):
        BinaryDraftV1(
            request_nonce="n",
            config_hash="0" * 64,
            toolchain_hash="1" * 64,
            archive_sha256="2" * 64,
            policy_hash="3" * 64,
            files=(one, one),
            coverage=coverage,
        )
