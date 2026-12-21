"""Static extraction over hand-built ELF, PE, Mach-O fixtures and hostile mutations (ADR 0017)."""

import hashlib
import struct
from pathlib import Path
from uuid import uuid4

import pytest
from app.analyzers.binary.extract import BinaryParseError, entropy, extract_binary_facts
from app.analyzers.binary.strings import redact
from app.analyzers.binary_process import extract_binary_isolated
from app.services.binary_results import validate_binary_facts

from tests.phase3.fixtures import binaries

CASES = [("elf", binaries.elf64), ("pe", binaries.pe64), ("macho", binaries.macho64)]


@pytest.mark.parametrize(("fmt", "build"), CASES)
def test_each_format_yields_facts_the_broker_accepts(fmt, build):
    raw = build()
    facts = extract_binary_facts(uuid4(), f"bin/{fmt}", raw)
    validate_binary_facts(facts, raw)
    assert facts.format == fmt and facts.architecture == "x86_64" and facts.bits == 64
    assert facts.status == "parsed"
    code = next(s for s in facts.sections if "execute" in s.flags)
    assert code.region.length > 0
    assert facts.sha256 == hashlib.sha256(raw).hexdigest()


@pytest.mark.parametrize(("fmt", "build"), CASES)
def test_the_same_bytes_give_the_same_digest(fmt, build):
    raw = build()
    one = extract_binary_facts(uuid4(), "a", raw)
    two = extract_binary_facts(one.file_id, "a", raw)
    assert one.facts_sha256() == two.facts_sha256()


@pytest.mark.parametrize(("fmt", "build"), [c for c in CASES if c[0] != "macho"])
def test_the_entry_point_is_disassembled(fmt, build):
    facts = extract_binary_facts(uuid4(), "a", build())
    (entry,) = facts.entry_points
    assert entry.region is not None
    window = next(w for w in facts.disassembly if w.label == "entry")
    mnemonics = [i.mnemonic for i in window.instructions[:4]]
    assert mnemonics == ["push", "mov", "mov", "pop"]
    assert window.instructions[2].operands == "eax, 0x2a"


def test_strings_are_found_with_regions_and_secrets_are_redacted_but_hashed_from_the_original():
    raw = binaries.elf64()
    facts = extract_binary_facts(uuid4(), "a", raw)
    by_text = {s.text: s for s in facts.strings}
    assert "hello from the fixture" in by_text
    secret = next(s for s in facts.strings if s.redacted)
    assert "AKIAIOSFODNN7EXAMPLE" not in secret.text and "[REDACTED:" in secret.text
    original = raw[secret.region.file_offset : secret.region.file_offset + secret.region.length]
    assert secret.sha256 == hashlib.sha256(original).hexdigest()
    assert secret.region.section is not None


def test_redact_leaves_ordinary_text_alone():
    assert redact("just a string") == ("just a string", False)


def test_utf16_strings_are_found():
    raw = binaries.elf64(data=b"wide!!".decode().encode("utf-16-le") + b"\x00\x00")
    facts = extract_binary_facts(uuid4(), "a", raw)
    assert any(s.encoding == "utf16le" and s.text == "wide!!" for s in facts.strings)


def test_a_stripped_elf_says_so():
    facts = extract_binary_facts(uuid4(), "a", binaries.elf64())
    assert "stripped" in {d.code for d in facts.diagnostics}


def test_a_packer_section_and_high_entropy_are_reported_not_hidden():
    noise = bytes((i * 167 + 13) % 256 for i in range(4096))
    raw = binaries.elf64(data=noise)
    facts = extract_binary_facts(uuid4(), "a", raw)
    assert entropy(noise) > 7.2
    assert any(p.kind == "high_entropy_section" for p in facts.packer_indicators)
    assert "packed" in {d.code for d in facts.diagnostics}


def test_a_section_table_pointing_past_the_end_becomes_a_diagnostic_not_a_fact():
    raw = bytearray(binaries.elf64())
    shoff = struct.unpack_from("<Q", raw, 0x28)[0]
    struct.pack_into("<Q", raw, shoff + 64 + 0x20, 10_000_000)  # .text size
    facts = extract_binary_facts(uuid4(), "a", bytes(raw))
    validate_binary_facts(facts, bytes(raw))
    assert facts.status == "partial"
    assert "malformed_header" in {d.code for d in facts.diagnostics}
    assert ".text" not in [s.name for s in facts.sections]


@pytest.mark.parametrize("cut", [4, 20, 64, 100])
def test_truncated_files_never_escape_as_anything_but_a_clean_error_or_valid_facts(cut):
    raw = binaries.elf64()[:cut]
    try:
        facts = extract_binary_facts(uuid4(), "a", raw)
    except BinaryParseError:
        return
    validate_binary_facts(facts, raw)


def test_garbage_is_a_clean_parse_error():
    with pytest.raises(BinaryParseError):
        extract_binary_facts(uuid4(), "a", b"this is not a binary at all" * 10)


def test_the_isolated_child_returns_the_same_facts(tmp_path, monkeypatch):
    monkeypatch.setenv("PYTHONPATH", str(Path(__file__).resolve().parents[3]))
    raw = binaries.pe64()
    sample = tmp_path / "sample"
    sample.write_bytes(raw)
    file_id = uuid4()
    facts = extract_binary_isolated(file_id, "a.exe", sample, hashlib.sha256(raw).hexdigest(), 60)
    assert facts.facts_sha256() == extract_binary_facts(file_id, "a.exe", raw).facts_sha256()
    with pytest.raises(ValueError, match="source_integrity_error"):
        extract_binary_isolated(file_id, "a.exe", sample, "0" * 64, 60)
