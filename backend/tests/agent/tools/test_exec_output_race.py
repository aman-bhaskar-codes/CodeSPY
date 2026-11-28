# ruff: noqa: E501
"""A quick command's output is not lost when the command ends while the live flush is still writing."""

import asyncio
from dataclasses import replace

from app.contracts.workspace import ExecChunkV1
from app.services.agent.tools.exec_tools import ExecPlan, execute

from tests.agent.tools.support import make_context


def plan() -> ExecPlan:
    return ExecPlan(
        argv=("sh", "-c", "x"),
        cwd=".",
        timeout_s=5,
        env={},
        shell=False,
        risk="low",
        display="x",
        rule_key="x",
    )


async def test_output_that_is_being_written_when_the_command_ends_still_arrives():
    ctx, sandbox = await make_context()
    received: list[str] = []

    async def slow_sink(batch):
        await asyncio.sleep(0.3)  # a database write
        received.append(batch.text)

    async def exec_stream(handle, request):
        await asyncio.sleep(0.12)
        yield ExecChunkV1(kind="stdout", text="2\n")  # arrives, but is too young to flush by itself
        await asyncio.sleep(0.2)  # the live flush becomes due and starts its slow write...
        yield ExecChunkV1(kind="exit", exit_code=0, duration_ms=320)  # ...as the command ends

    sandbox.exec = exec_stream  # type: ignore[method-assign]
    outcome = await execute(replace(ctx, on_output=slow_sink), plan())
    assert outcome.stdout == "2\n"
    assert "".join(received) == "2\n"
