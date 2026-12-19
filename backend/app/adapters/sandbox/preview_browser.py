"""Run Chromium in a fresh Docker container with no network and no host mounts."""

import asyncio
import contextlib
from uuid import uuid4

from app.services.agent.tools.preview import MAX_DOM, MAX_HTML, PreviewUnavailableError

_CSP = (
    b'<meta charset="utf-8"><meta http-equiv="Content-Security-Policy" '
    b"content=\"default-src 'none'; base-uri 'none'; form-action 'none'\">"
)
# The HTML arrives on stdin. Only shell-produced base64 is passed to Chromium.
_RENDER = """
encoded=$(base64 -w0)
exec /usr/bin/chromium --headless --no-sandbox --disable-gpu --disable-dev-shm-usage \
    --disable-background-networking --no-first-run --user-data-dir=/tmp/profile \
    --dump-dom "data:text/html;base64,$encoded"
"""


class DockerPreviewRenderer:
    def __init__(self, image: str) -> None:
        self.image = image

    async def render(self, html: bytes) -> bytes:
        if len(html) > MAX_HTML:
            raise PreviewUnavailableError
        name = f"codespy-preview-{uuid4().hex}"
        try:
            process = await asyncio.create_subprocess_exec(
                "docker",
                "run",
                "--pull=never",
                "--rm",
                "--interactive",
                "--name",
                name,
                "--network=none",
                "--read-only",
                "--cap-drop=ALL",
                "--security-opt=no-new-privileges",
                "--user=65532:65532",
                "--tmpfs=/tmp:rw,nosuid,nodev,size=128m,mode=1777",
                "--memory=512m",
                "--pids-limit=128",
                "--cpus=1",
                "--env=HOME=/tmp",
                "--entrypoint=/bin/sh",
                "--",
                self.image,
                "-ec",
                _RENDER,
                stdin=asyncio.subprocess.PIPE,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.DEVNULL,
            )
        except OSError:
            raise PreviewUnavailableError from None

        async def collect() -> bytes:
            assert process.stdin is not None and process.stdout is not None
            process.stdin.write(_CSP + html)
            await process.stdin.drain()
            process.stdin.close()
            output = bytearray()
            while chunk := await process.stdout.read(8192):
                output.extend(chunk)
                if len(output) > MAX_DOM:
                    raise PreviewUnavailableError
            if await process.wait() or not output:
                raise PreviewUnavailableError
            return bytes(output)

        try:
            return await collect()
        except (BrokenPipeError, ConnectionResetError):
            raise PreviewUnavailableError from None
        finally:
            if process.returncode is None:
                with contextlib.suppress(ProcessLookupError):
                    process.kill()
                # Drain the closed process pipes so waiting cannot stall on a full output buffer.
                await process.communicate()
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
                    await asyncio.wait_for(cleanup.wait(), 3)
                except TimeoutError:
                    with contextlib.suppress(ProcessLookupError):
                        cleanup.kill()
                    await cleanup.wait()
