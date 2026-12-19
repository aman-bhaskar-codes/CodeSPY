"""Looks up a tool, validates the model's arguments, and turns every failure into a result."""

import asyncio
import json
import logging
from collections.abc import Awaitable, Callable, Iterable
from typing import Any

from pydantic import ValidationError

from app.contracts.agent_tools import AgentToolResultV1, AgentToolSpecV1
from app.contracts.model import ToolDefinitionV1
from app.logging_safe import describe
from app.ports.sandbox import (
    ExecRejected,
    NotATextFile,
    PathRejected,
    SandboxGone,
    SandboxLimit,
    SandboxUnavailable,
    WorkspaceFileNotFound,
)
from app.services.agent.lease import AgentLeaseLost
from app.services.agent.tools.base import Tool, ToolContext, fail

logger = logging.getLogger(__name__)

TOOL_SECONDS = 20


async def guarded(
    name: str, work: Callable[[], Awaitable[AgentToolResultV1]], seconds: float = TOOL_SECONDS
) -> AgentToolResultV1:
    """Turn tool failures into results and propagate cancellation or a lost run lease."""
    try:
        async with asyncio.timeout(seconds):
            return await work()
    except TimeoutError:
        return fail("timed_out", "timed_out", f"{name} took too long and was stopped.")
    except PathRejected:
        return fail("denied", "path_rejected", "That path is not allowed in the workspace.")
    except WorkspaceFileNotFound:
        return fail("invalid", "file_not_found", "There is no such file in the workspace.")
    except NotATextFile:
        return fail("invalid", "not_text", "That path is not a readable text file.")
    except (SandboxLimit, ExecRejected):
        return fail("invalid", "limit_exceeded", "The request exceeds a sandbox limit.")
    except (SandboxGone, SandboxUnavailable):
        return fail("unavailable", "sandbox_unavailable", "The sandbox is not available.")
    except AgentLeaseLost:
        raise
    except Exception as error:
        logger.error(
            "tool %s failed: %s", name, describe(error)
        )  # the type and place, never the message
        return fail("unavailable", "tool_failed", f"{name} failed unexpectedly.")


class ToolRegistry:
    def __init__(self, tools: Iterable[Tool]) -> None:
        self._tools = {tool.name: tool for tool in tools}

    def specs(self) -> list[AgentToolSpecV1]:
        return [tool.spec() for tool in self._tools.values()]

    def model_definitions(self) -> list[ToolDefinitionV1]:
        """The tools in the form the model gateway sends to a provider."""
        return [
            ToolDefinitionV1(
                name=s.name, description=s.description, parameters_schema=s.parameters_schema
            )
            for s in self.specs()
        ]

    def tools(self) -> list[Tool]:
        return list(self._tools.values())

    def tool(self, name: str) -> Tool | None:
        return self._tools.get(name)

    def parse(self, name: str, arguments_json: str) -> tuple[Tool, Any] | AgentToolResultV1:
        """The tool and its validated arguments, or the result that refuses them."""
        tool = self._tools.get(name)
        if tool is None:
            return fail("invalid", "unknown_tool", f"There is no tool named {name[:64]!r}.")
        if len(arguments_json.encode()) > tool.max_argument_bytes:
            return fail("invalid", "arguments_too_large", "The arguments are too large.")
        try:
            parsed = json.loads(arguments_json or "{}")
            if not isinstance(parsed, dict):
                raise ValueError("arguments must be an object")
            return tool, tool.args_model.model_validate_json(json.dumps(parsed))
        except ValidationError as error:
            fields = "; ".join(
                f"{'.'.join(map(str, e['loc'])) or 'arguments'}: {e['msg']}"
                for e in error.errors(include_input=False, include_url=False)[:5]
            )
            return fail("invalid", "invalid_arguments", f"Invalid arguments. {fields}")
        except ValueError:
            return fail("invalid", "invalid_arguments", "The arguments must be a JSON object.")

    async def execute(self, ctx: ToolContext, name: str, arguments_json: str) -> AgentToolResultV1:
        """Run a tool for the model. Never raises: every outcome is a result."""
        tool = self._tools.get(name)
        if tool is None:
            return fail("invalid", "unknown_tool", f"There is no tool named {name[:64]!r}.")
        if len(arguments_json.encode()) > tool.max_argument_bytes:
            return fail("invalid", "arguments_too_large", "The arguments are too large.")
        try:
            parsed = json.loads(arguments_json or "{}")
            if not isinstance(parsed, dict):
                raise ValueError("arguments must be an object")
            args = tool.args_model.model_validate_json(json.dumps(parsed))
        except ValidationError as error:
            fields = "; ".join(
                f"{'.'.join(map(str, e['loc'])) or 'arguments'}: {e['msg']}"
                for e in error.errors(include_input=False, include_url=False)[:5]
            )
            return fail("invalid", "invalid_arguments", f"Invalid arguments. {fields}")
        except ValueError:
            return fail("invalid", "invalid_arguments", "The arguments must be a JSON object.")
        return await guarded(name, lambda: tool.run(ctx, args), tool.timeout_seconds)
