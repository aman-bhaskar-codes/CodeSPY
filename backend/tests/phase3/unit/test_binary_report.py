"""The binary report is deterministic, evidence-first and says what it does not know (ADR 0017)."""

from uuid import UUID

import pytest
from app.analyzers.binary.extract import extract_binary_facts
from app.analyzers.binary.report import TEXT, build_binary_report, render_markdown
from app.contracts.binary_report import BinaryStatementV1

from tests.phase3.fixtures import binaries

IDS = {n: UUID(int=i + 1) for i, n in enumerate(("elf", "pe", "macho"))}


def facts(*names):
    builders = {"elf": binaries.elf64, "pe": binaries.pe64, "macho": binaries.macho64}
    return [extract_binary_facts(IDS[n], f"bin/{n}", builders[n]()) for n in names]


def test_the_same_facts_give_the_same_report_and_markdown():
    one = build_binary_report(facts("elf", "pe", "macho"))
    two = build_binary_report(list(reversed(facts("elf", "pe", "macho"))))
    assert one.digest() == two.digest()
    assert render_markdown(one) == render_markdown(two)


def test_every_observation_cites_a_byte_region_or_file_and_every_code_has_a_template():
    report = build_binary_report(facts("elf", "pe"))
    for section in report.sections:
        for s in section.statements:
            assert s.code in TEXT, s.code
            if s.kind == "observation":
                assert s.evidence
    sections = {s.name: s for s in report.sections}
    layout = sections["layout"].statements[0]
    assert layout.evidence[0].region is not None and layout.evidence[0].region.length > 0


def test_unknowns_are_explicit_and_stripped_files_say_so():
    report = build_binary_report(facts("elf"))
    codes = {s.code for s in {x.name: x for x in report.sections}["unknowns"].statements}
    assert {"unknown.hardening_flags", "unknown.no_symbols", "limitation.static_only"} <= codes


def test_the_report_never_contains_secret_strings_or_raw_text():
    report = build_binary_report(facts("elf"))
    markdown = render_markdown(report)
    assert "AKIAIOSFODNN7EXAMPLE" not in markdown and "hello from the fixture" not in markdown
    assert "AKIAIOSFODNN7EXAMPLE" not in report.model_dump_json()


def test_tables_list_sections_with_offsets():
    report = build_binary_report(facts("pe"))
    table = {s.name: s for s in report.sections}["layout"].tables[0]
    assert table.name == "sections" and table.rows_total == 2
    assert {row[1] for row in table.rows} == {".text", ".rdata"}


def test_an_observation_without_evidence_is_refused():
    with pytest.raises(ValueError):
        BinaryStatementV1(kind="observation", code="overview.file", params={})


def test_an_empty_input_is_a_valid_report_with_zero_coverage():
    report = build_binary_report([])
    assert report.coverage.files == 0
    assert (
        "0 files were analyzed" in render_markdown(report)
        or "coverage" in render_markdown(report).lower()
    )


def test_capability_hints_come_from_imported_names():
    from app.contracts.binary_facts import BinaryImportV1

    base = facts("pe")[0]
    with_imports = base.model_copy(
        update={
            "imports": (
                BinaryImportV1(library="WS2_32.dll", name="socket"),
                BinaryImportV1(library="KERNEL32.dll", name="VirtualAllocEx"),
                BinaryImportV1(library="KERNEL32.dll", name="CreateFileA"),
            )
        }
    )
    imports = {s.name: s for s in build_binary_report([with_imports]).sections}["imports_exports"]
    found = {s.params["capability"] for s in imports.statements if s.code == "imports.capability"}
    assert found == {"network", "memory_and_code", "file_system"}
