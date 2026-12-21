"""Read published evidence for the session's sealed snapshot through CodeSPY MCP."""

from uuid import UUID

import anyio
from mcp.client.session import ClientSession
from mcp.shared.memory import create_client_server_memory_streams
from pydantic import ValidationError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.contracts.agent_events import EvidenceRef, SourceRangeProvenance
from app.contracts.agent_tools import AgentToolArgs, AgentToolResultV1
from app.contracts.mcp import GetEvidenceInputV1, McpEvidenceResultV1
from app.domain.scope import TenantContext
from app.mcp.runtime import ConnectedMcpServer
from app.mcp.server import create_mcp_server
from app.services.agent.tools.base import Tool, ToolContext, fail, succeed


class EvidenceArgs(AgentToolArgs):
    evidence_id: UUID


class McpEvidence(Tool):
    name = "mcp_get_evidence"
    source = "codespy_mcp"
    description = (
        "Read a published evidence record by ID from this session's sealed source snapshot."
    )
    args_model = EvidenceArgs
    timeout_seconds = 10
    max_argument_bytes = 512

    def __init__(
        self,
        factory: async_sessionmaker[AsyncSession],
        identity: TenantContext,
        repository_id: UUID,
        snapshot_id: UUID,
    ) -> None:
        self.factory = factory
        self.identity = identity
        self.repository_id = repository_id
        self.snapshot_id = snapshot_id

    async def run(self, ctx: ToolContext, args: EvidenceArgs) -> AgentToolResultV1:
        request = GetEvidenceInputV1(
            repository_id=self.repository_id,
            snapshot_id=self.snapshot_id,
            evidence_id=args.evidence_id,
        )
        server = create_mcp_server(
            ConnectedMcpServer(
                factory=self.factory,
                identity=self.identity,
                repository_allowlist=frozenset({self.repository_id}),
            )
        )
        async with (
            create_client_server_memory_streams() as (client_streams, server_streams),
            anyio.create_task_group() as group,
        ):
            group.start_soon(server.run, *server_streams, server.create_initialization_options())
            try:
                async with ClientSession(*client_streams) as client:
                    await client.initialize()
                    tools = (await client.list_tools()).tools
                    spec = next((tool for tool in tools if tool.name == "get_evidence"), None)
                    if (
                        spec is None
                        or spec.input_schema != GetEvidenceInputV1.model_json_schema()
                        or spec.output_schema != McpEvidenceResultV1.model_json_schema()
                    ):
                        return fail(
                            "unavailable", "mcp_schema_mismatch", "Evidence schema unavailable."
                        )
                    reply = await client.call_tool(
                        "get_evidence", request.model_dump(mode="json", exclude_none=True)
                    )
            finally:
                group.cancel_scope.cancel()

        if reply.is_error:
            code = (reply.structured_content or {}).get("code")
            if code == "scope_denied":
                return fail("denied", "mcp_scope_denied", "Evidence is outside current access.")
            if code == "timeout":
                return fail("timed_out", "timed_out", "The evidence request timed out.")
            return fail("unavailable", "mcp_evidence_unavailable", "Evidence could not be read.")

        try:
            evidence = McpEvidenceResultV1.model_validate(reply.structured_content)
            if (evidence.repository_id, evidence.snapshot_id, evidence.id) != (
                self.repository_id,
                self.snapshot_id,
                args.evidence_id,
            ):
                return fail("denied", "mcp_scope_denied", "Evidence is outside current access.")
            provenance = None
            if evidence.file_path and evidence.range:
                provenance = SourceRangeProvenance(
                    path=evidence.file_path,
                    start_line=evidence.range["start_line"],
                    end_line=evidence.range["end_line"],
                )
                if provenance.end_line < provenance.start_line:
                    return fail("unavailable", "mcp_invalid_result", "Invalid evidence range.")
        except (ValidationError, KeyError):
            return fail("unavailable", "mcp_invalid_result", "Invalid evidence result.")
        return succeed(
            evidence.model_dump_json(exclude={"payload"}),
            summary="Read published evidence metadata.",
            evidence=(EvidenceRef(evidence_id=str(evidence.id), provenance=provenance),),
        )
