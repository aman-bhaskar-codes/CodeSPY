"""The image bundle refuses a wrong architecture, a changed tar and a changed image."""

import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))
from scripts import host_images

A, B = "sha256:" + "a" * 64, "sha256:" + "b" * 64


def fake(table):
    def run(args):
        assert args[0] == "image" and args[1] == "inspect"
        return table[args[2]]

    return run


def test_pack_then_load_round_trips_and_names_images_correctly(tmp_path):
    run = fake({"adm": f"{A} arm64", "dev:1": f"{B} arm64", A: f"{A} arm64", B: f"{B} arm64"})
    images = host_images.parse_images(["CODESPY_ADMISSION_IMAGE=adm", "AGENT_SANDBOX_IMAGE=dev:1"])
    manifest = host_images.pack(images, tmp_path, run)
    assert manifest["architecture"] == "arm64"
    lines = host_images.load(tmp_path, run)
    assert lines == ["AGENT_SANDBOX_IMAGE=dev:1", f"CODESPY_ADMISSION_IMAGE={A}"]


def test_a_wrong_architecture_is_refused(tmp_path):
    run = fake({"x": f"{A} amd64"})
    with pytest.raises(SystemExit, match="amd64"):
        host_images.pack({"CODESPY_ADMISSION_IMAGE": "x"}, tmp_path, run)


def test_a_changed_tar_or_image_is_refused(tmp_path):
    run = fake({"adm": f"{A} arm64", A: f"{A} arm64"})
    host_images.pack({"CODESPY_ADMISSION_IMAGE": "adm"}, tmp_path, run)
    other = fake({A: f"{B} arm64"})
    with pytest.raises(SystemExit, match="differs"):
        host_images.load(tmp_path, other)
    (tmp_path / "images.tar").write_bytes(b"tampered")
    with pytest.raises(SystemExit, match="does not match"):
        host_images.load(tmp_path, run)


@pytest.mark.parametrize("item", ["NOPE=x", "AGENT_SANDBOX_IMAGE=", "AGENT_SANDBOX_IMAGE"])
def test_unknown_or_empty_image_arguments_are_refused(item):
    with pytest.raises(SystemExit):
        host_images.parse_images([item])
    json.dumps({})
