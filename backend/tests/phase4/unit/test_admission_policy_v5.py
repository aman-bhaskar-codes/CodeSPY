"""Policy V5 admits recognised native binaries; V1-V4 digests never change (ADR 0017)."""

import io
import zipfile

import pytest
from app.admission.zip_inventory import inspect_zip_bytes, sniff_binary_format
from app.contracts import ingestion

PINNED_DIGESTS = {
    ingestion.AdmissionPolicyV1: "b7fbabbf51c5a9541517f08c6133b94818d46e67fb211d14e5452bf97f234f8d",
    ingestion.AdmissionPolicyV2: "ea6376329498d5b851986b1bd429cf23051970b7d5b359495baf5fb1a048592e",
    ingestion.AdmissionPolicyV3: "b6dda0ba34cd86d5565ccacb507283b2844d03603144649bcd1761a5d3f72483",
    ingestion.AdmissionPolicyV4: "71912f22abf975f11bb46b125d1bf6c3519c85a774370c5cdaffb7e47380b88d",
}

ELF = b"\x7fELF\x02\x01\x01" + b"\x00" * 9 + b"\x02\x00\x3e\x00" + b"\x00" * 40
PE = (
    b"MZ"
    + b"\x00" * 58
    + (0x80).to_bytes(4, "little")
    + b"\x00" * 64
    + b"PE\x00\x00"
    + b"\x00" * 60
)
MACHO = b"\xcf\xfa\xed\xfe\x07\x00\x00\x01" + b"\x00" * 56
FAT = b"\xca\xfe\xba\xbe\x00\x00\x00\x02" + b"\x00" * 56
JAVA_CLASS = (
    b"\xca\xfe\xba\xbe\x00\x00\x00\x34" + b"\x00" * 56
)  # 52 "architectures": not a fat Mach-O


def archive(files):
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", compression=zipfile.ZIP_STORED) as stream:
        for name, data in files:
            stream.writestr(name, data)
    return out.getvalue()


def entry(policy, name, data):
    manifest = inspect_zip_bytes(archive([(name, data)]), policy)
    (only,) = manifest.entries
    return only


def test_the_older_policies_keep_their_digests():
    for policy, digest in PINNED_DIGESTS.items():
        assert policy().digest() == digest
        assert ingestion.resolve_admission_policy(digest, github_strip_root=False) == policy()
    assert ingestion.AdmissionPolicyV5().digest() not in PINNED_DIGESTS.values()


def test_v5_resolves_from_its_digest_and_names_itself_in_the_manifest():
    v5 = ingestion.AdmissionPolicyV5()
    assert ingestion.resolve_admission_policy(v5.digest(), github_strip_root=False) == v5
    manifest = inspect_zip_bytes(archive([("a.py", b"x = 1\n")]), v5)
    assert manifest.policy_version == "source-zip-v5"


@pytest.mark.parametrize(
    ("name", "data", "language"),
    [
        ("tool", ELF, "elf"),
        ("tool.exe", PE, "pe"),
        ("lib.dylib", MACHO, "macho"),
        ("fat", FAT, "macho"),
    ],
)
def test_v5_admits_recognised_binaries_with_their_format_as_the_hint(name, data, language):
    found = entry(ingestion.AdmissionPolicyV5(), name, data)
    assert found.eligible and found.language_hint == language and found.reason is None


@pytest.mark.parametrize("policy", list(PINNED_DIGESTS))
def test_older_policies_still_call_the_same_bytes_binary(policy):
    found = entry(policy(), "tool", ELF)
    assert not found.eligible and found.reason == "binary"


@pytest.mark.parametrize(
    ("name", "data"),
    [
        ("truncated", ELF[:10]),
        ("bad-class", b"\x7fELF\x09\x01\x01" + b"\x00" * 40),
        ("mz-no-pe", b"MZ" + b"\x00" * 120),
        ("mz-pointer-outside", b"MZ" + b"\x00" * 58 + (4000).to_bytes(4, "little") + b"\x00" * 60),
        ("java.class", JAVA_CLASS),
        ("fake.elf", b"PK\x03\x04" + b"\x00" * 60),
        ("zero.bin", b"\x00" * 64),
    ],
)
def test_doubtful_or_unrecognised_bytes_stay_ineligible(name, data):
    found = entry(ingestion.AdmissionPolicyV5(), name, data)
    assert not found.eligible and found.reason == "binary"


def test_a_binary_named_like_source_is_still_a_binary_not_source():
    found = entry(ingestion.AdmissionPolicyV5(), "run.py", ELF)
    assert found.eligible and found.language_hint == "elf"


def test_v5_keeps_its_other_rules_for_binaries():
    v5 = ingestion.AdmissionPolicyV5()
    assert entry(v5, "dist/tool", ELF).reason == "generated_dependency"
    assert entry(v5, "key.pem", ELF).reason == "sensitive_path"
    assert entry(v5, "app.jar", ELF).reason == "nested_archive"


def test_binary_size_cap_is_the_binary_limit_and_text_keeps_the_text_limit():
    v5 = ingestion.AdmissionPolicyV5(binary_file_bytes=1024)
    assert entry(v5, "big", ELF + b"\x00" * 2000).reason == "oversized"
    assert entry(v5, "small", ELF).eligible
    assert entry(ingestion.AdmissionPolicyV5(), "big.py", b"x = 1\n" * 400000).reason == "oversized"


def test_the_sniffer_needs_enough_bytes_and_never_raises():
    assert sniff_binary_format(b"") is None
    assert sniff_binary_format(b"\x7fELF") is None
    for blob in (ELF, PE, MACHO, FAT):
        assert sniff_binary_format(blob)


def test_v5_admits_javascript_under_dist_as_a_bundle_and_older_policies_do_not():
    js = b"(function(){var a=1;})();\n"
    v5 = ingestion.AdmissionPolicyV5()
    for name in ("dist/app.js", "build/static/main.mjs"):
        got = entry(v5, name, js)
        assert got.eligible and got.language_hint == "js_bundle", name
    old = entry(ingestion.AdmissionPolicyV4(), "dist/app.js", js)
    assert not old.eligible and old.reason == "generated_dependency"
    # ordinary source keeps its language, and dependency trees stay excluded
    assert entry(v5, "src/app.js", js).language_hint == "javascript"
    nested = entry(v5, "dist/node_modules/x/index.js", js)
    assert not nested.eligible and nested.reason == "generated_dependency"
    assert not entry(v5, "dist/app.py", b"x = 1\n").eligible
