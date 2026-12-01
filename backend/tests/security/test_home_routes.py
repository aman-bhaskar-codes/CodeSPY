# ruff: noqa: E501
"""The home routes: only a member with the terminal capability, only their own home, reset refused while in use."""

import io
import os
import zipfile
from uuid import UUID

import pytest
from app.adapters.sandbox.fake import FakeSandbox
from app.adapters.sandbox.homes import HomeStore

from tests.security.test_capabilities import client_as, full_world, principal_with

pytestmark = pytest.mark.skipif(
    os.environ.get("CODESPY_TEST_SCHEMA_TARGET") != "head",
    reason="requires the current schema head",
)


async def test_a_member_sees_resets_and_downloads_only_their_own_home(
    factory, tmp_path, monkeypatch
):
    store = HomeStore(tmp_path / "homes", quota_bytes=1000)
    busy: set[UUID] = set()
    monkeypatch.setattr(FakeSandbox, "homes", store, raising=False)
    monkeypatch.setattr(
        FakeSandbox, "home_in_use", lambda self, org, who: who in busy, raising=False
    )
    world, app = await full_world(factory, tmp_path)
    org = world.ctx.org_id
    mine = await principal_with(world, "member")
    yours = await principal_with(world, "member")
    viewer = await principal_with(world, "viewer")
    my_id = mine
    clients = {
        name: await client_as(app, factory, who)
        for name, who in (("me", mine), ("you", yours), ("viewer", viewer))
    }
    try:
        for name, who in (("me", mine), ("you", yours)):
            home = store.ensure(org, who)
            (home / f"{name}.txt").write_text(f"{name} data")
        url = f"/api/v1/orgs/{org}/me/home"

        client, headers = clients["me"]
        status = (await client.get(url)).json()
        assert status == {"size_bytes": len("me data"), "quota_bytes": 1000, "over_quota": False}

        blob = await client.get(url + "/download")
        assert blob.status_code == 200 and blob.headers["content-type"] == "application/zip"
        assert blob.headers["content-disposition"].startswith("attachment")
        assert zipfile.ZipFile(io.BytesIO(blob.content)).namelist() == ["me.txt"]  # never yours

        busy.add(my_id)
        assert (await client.post(url + "/reset", headers=headers)).status_code == 409
        busy.clear()
        assert (await client.post(url + "/reset", headers=headers)).json() == {"reset": True}
        assert (await client.get(url)).json()["size_bytes"] == 0
        # your home is untouched by my reset
        assert (await clients["you"][0].get(url)).json()["size_bytes"] == len("you data")

        vclient, _ = clients["viewer"]
        assert (await vclient.get(url)).status_code == 404  # no terminal capability
        assert (await vclient.get(url + "/download")).status_code == 404
    finally:
        for client, _ in clients.values():
            await client.aclose()
