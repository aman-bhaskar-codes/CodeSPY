"""Run preview interactions in an isolated Chromium container."""

import asyncio
import base64
import contextlib
import json
from collections.abc import Sequence
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit
from uuid import uuid4

import httpx
from app.services.agent.tools.browser_actions import BrowserAction
from app.services.agent.tools.preview import MAX_HTML, PreviewUnavailableError
from app.services.agent.tools.preview_assets import Resource


class DockerBrowserActions:
    def __init__(self, image: str, seccomp: Path) -> None:
        self.image, self.seccomp = image, seccomp

    async def run(
        self,
        html: bytes,
        actions: list[BrowserAction],
        *,
        uds: str | None = None,
        resources: Sequence[Resource] = (),
    ) -> dict[str, Any]:
        if len(html) > MAX_HTML:
            raise PreviewUnavailableError
        name = f"codespy-browser-actions-{uuid4().hex}"
        payload = build_payload(html, actions, live=uds is not None, resources=resources)
        try:
            process = await asyncio.create_subprocess_exec(
                "docker",
                "run",
                "--rm",
                "--pull=never",
                "--interactive",
                "--name",
                name,
                "--label",
                "codespy.preview.actions=1",
                "--network=none",
                "--read-only",
                "--cap-drop=ALL",
                "--security-opt=no-new-privileges",
                f"--security-opt=seccomp={self.seccomp}",
                "--user=65532:65532",
                "--tmpfs=/tmp:rw,nosuid,nodev,size=128m,mode=1777",
                "--memory=768m",
                "--pids-limit=128",
                "--cpus=1",
                "--env=HOME=/tmp",
                "--",
                self.image,
                limit=1024 * 1024,
                stdin=asyncio.subprocess.PIPE,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.DEVNULL,
            )
        except OSError:
            raise PreviewUnavailableError from None
        try:
            async with asyncio.timeout(38):
                if uds is None:
                    output, _ = await process.communicate(payload)
                else:
                    output = await self._live(process, payload, uds)
                await process.wait()
            if process.returncode or len(output) > 1024 * 1024:
                raise PreviewUnavailableError
            result = json.loads(output)
            expected = [action.action for action in actions]
            if not isinstance(result, dict):
                raise PreviewUnavailableError
            outcomes, failure = result.get("outcomes"), result.get("failure")
            if (
                not isinstance(result.get("text"), str)
                or not isinstance(outcomes, list)
                or outcomes != expected[: len(outcomes)]
                or (failure is None and outcomes != expected)
                or (
                    failure is not None
                    and (
                        not isinstance(failure, dict)
                        or len(outcomes) >= len(expected)
                        or failure.get("index") != len(outcomes)
                    )
                )
                or any(type(result.get(key)) is not int for key in ("blocked", "errors"))
            ):
                raise PreviewUnavailableError
            result["frames"] = _clean_frames(result.get("frames"), len(expected))
            return result
        except (TimeoutError, ValueError, OSError, httpx.HTTPError):
            raise PreviewUnavailableError from None
        finally:
            if process.returncode is None:
                with contextlib.suppress(ProcessLookupError):
                    process.kill()
                await process.communicate()
            with contextlib.suppress(OSError, TimeoutError):
                cleanup = await asyncio.create_subprocess_exec(
                    "docker",
                    "container",
                    "rm",
                    "--force",
                    name,
                    stdout=asyncio.subprocess.DEVNULL,
                    stderr=asyncio.subprocess.DEVNULL,
                )
                try:
                    async with asyncio.timeout(4):
                        await cleanup.wait()
                except TimeoutError:
                    with contextlib.suppress(ProcessLookupError):
                        cleanup.kill()
                    await cleanup.wait()

    @staticmethod
    async def _live(process: asyncio.subprocess.Process, payload: bytes, uds: str) -> bytes:
        assert process.stdin is not None and process.stdout is not None
        process.stdin.write(payload)
        await process.stdin.drain()
        async with httpx.AsyncClient(
            transport=httpx.AsyncHTTPTransport(uds=uds),
            trust_env=False,
            follow_redirects=False,
            timeout=5,
        ) as client:
            for _ in range(33):
                line = await process.stdout.readline()
                data = json.loads(line)
                if "outcomes" in data:
                    process.stdin.close()
                    return line
                method, raw_path = data.get("method"), data.get("path")
                body = base64.b64decode(data.get("body", ""), validate=True)
                if not isinstance(raw_path, str) or len(raw_path) > 2048:
                    raise PreviewUnavailableError
                path = urlsplit(raw_path)
                if (
                    method not in ("GET", "POST")
                    or path.scheme
                    or path.netloc
                    or not path.path.startswith("/api/")
                    or len(body) > 65_536
                    or "\\" in raw_path
                    or any(ord(char) < 32 for char in raw_path)
                ):
                    raise PreviewUnavailableError
                async with client.stream(
                    method,
                    f"http://preview{raw_path}",
                    content=body,
                    headers={"Content-Type": "application/json", "Accept-Encoding": "identity"},
                ) as response:
                    output = bytearray()
                    async for chunk in response.aiter_raw(chunk_size=8192):
                        output.extend(chunk)
                        if len(output) > 65_536:
                            raise PreviewUnavailableError
                    reply = {
                        "status": response.status_code,
                        "body": base64.b64encode(output).decode(),
                    }
                process.stdin.write(json.dumps(reply).encode() + b"\n")
                await process.stdin.drain()
        raise PreviewUnavailableError


MAX_FRAMES = 12
MAX_FRAME_BYTES = 30_000


def build_payload(
    html: bytes, actions: list[BrowserAction], *, live: bool, resources: Sequence[Resource]
) -> bytes:
    """One bounded first line (page, steps, manifest), then one line per file.

    The first line stays small whatever the page links to: the files travel on their own lines, so
    the existing 150,000-character limit on the first line still holds.
    """
    first = {
        "html": base64.b64encode(html).decode(),
        "actions": [action.model_dump(exclude_none=True) for action in actions],
        "live": live,
        "resources": [
            {"path": item.path, "type": item.content_type, "size": len(item.data)}
            for item in resources
        ],
    }
    lines = [json.dumps(first).encode()]
    lines += [base64.b64encode(item.data) for item in resources]
    return b"\n".join(lines) + b"\n"


def _clean_frames(raw: Any, actions: int) -> list[dict[str, Any]]:
    """Keep well-formed small JPEGs tied to a real action; a bad picture is dropped."""
    if not isinstance(raw, list):
        return []
    kept: list[dict[str, Any]] = []
    for item in raw[:MAX_FRAMES]:
        if not isinstance(item, dict):
            continue
        index, data = item.get("index"), item.get("jpeg")
        if type(index) is not int or not 0 <= index < actions or not isinstance(data, str):
            continue
        try:
            image = base64.b64decode(data, validate=True)
        except ValueError:
            continue
        if len(image) > MAX_FRAME_BYTES or image[:3] != b"\xff\xd8\xff":
            continue
        kept.append({"index": index, "jpeg": data})
    return kept
