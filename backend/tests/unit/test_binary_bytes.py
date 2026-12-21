"""The structure-only rule: headers and code are shown, every other byte is masked."""

from uuid import uuid4

import pytest
from app.contracts.binary_facts import BinaryFileFactsV1, SectionFactV1
from app.contracts.byte_region import ByteRegionV1
from app.services.binary_bytes import visible_ranges, window

SECRET = b"AKIAIOSFODNN7EXAMPLE"


def section(name, start, length, *flags):
    return SectionFactV1(
        name=name,
        region=ByteRegionV1(file_offset=start, length=length),
        flags=flags,
        virtual_size=length,
    )


def facts(size, sections):
    return BinaryFileFactsV1(
        file_id=uuid4(),
        path="bin/tool",
        sha256="a" * 64,
        size=size,
        format="elf",
        architecture="x86_64",
        bits=64,
        little_endian=True,
        toolchain="t",
        status="parsed",
        sections=tuple(sections),
    )


# 0..64 headers, 64..96 code, 96..160 data with a secret, 160..200 trailing table
RAW = bytes(range(64)) + b"\x90" * 32 + SECRET.ljust(64, b"\x00") + b"T" * 40
F = facts(
    len(RAW),
    [
        section(".text", 64, 32, "read", "execute", "code"),
        section(".data", 96, 64, "read", "write"),
    ],
)


def test_only_the_headers_and_the_code_section_are_visible():
    assert visible_ranges(F) == [(0, 64, "header", None), (64, 96, "code", ".text")]


def test_data_and_trailing_bytes_are_masked_and_the_secret_never_appears():
    w = window(F, RAW, 0, 4096)
    kinds = [(s.offset, s.length, s.kind) for s in w.segments]
    assert kinds == [(0, 64, "header"), (64, 32, "code"), (96, 104, "masked")]
    assert SECRET.hex() not in w.model_dump_json()
    assert all(s.hex is None for s in w.segments if s.kind == "masked")
    assert w.next_offset is None and w.total_size == len(RAW)


def test_windows_clip_split_and_page():
    w = window(F, RAW, 60, 40)  # straddles header, code and the start of data
    assert [(s.offset, s.length, s.kind) for s in w.segments] == [
        (60, 4, "header"),
        (64, 32, "code"),
        (96, 4, "masked"),
    ]
    assert w.segments[0].hex == RAW[60:64].hex() and w.next_offset == 100
    assert window(F, RAW, 150, 4096).segments[0].kind == "masked"
    assert window(F, RAW, 10_000, 10).length == 0  # past the end


def test_overlapping_sections_and_bss_do_not_widen_the_visible_set():
    overlap = facts(
        len(RAW),
        [
            section(".text", 64, 32, "execute"),
            section(".text2", 80, 32, "execute"),  # overlaps .text, spills into data
            section(".bss", 160, 40, "write", "bss"),
        ],
    )
    ranges = visible_ranges(overlap)
    assert ranges == [
        (0, 64, "header", None),
        (64, 96, "code", ".text"),
        (96, 112, "code", ".text2"),
    ]


def test_a_size_mismatch_is_refused():
    with pytest.raises(ValueError):
        window(F, RAW[:-1], 0, 10)


def test_no_sections_means_nothing_is_visible():
    assert visible_ranges(facts(len(RAW), [])) == []
    w = window(facts(len(RAW), []), RAW, 0, 100)
    assert [s.kind for s in w.segments] == ["masked"]
