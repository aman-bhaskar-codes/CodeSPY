from uuid import uuid4

import anyio
import pytest
from app.contracts.mcp import GetEvidenceInputV1, McpEvidenceResultV1
from app.domain.scope import OrgRole, TenantContext
from app.services.agent.tools import mcp_evidence
from app.services.agent.tools.mcp_evidence import McpEvidence
from app.services.agent.tools.registry import ToolRegistry

from mcp import types


@pytest.mark.parametrize(
    ("fault", "error"),
    [
        ("missing", "mcp_schema_mismatch"),
        ("changed", "mcp_schema_mismatch"),
        ("malformed", "mcp_invalid_result"),
        ("timeout", "timed_out"),
    ],
)
async def test_evidence_connector_fails_closed(monkeypatch, fault, error):
    call_started = False
    call_exited = False

    class Client:
        def __init__(self, *streams):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *_):
            pass

        async def initialize(self):
            pass

        async def list_tools(self):
            tool = types.Tool(
                name="get_evidence",
                input_schema={} if fault == "changed" else GetEvidenceInputV1.model_json_schema(),
                output_schema=McpEvidenceResultV1.model_json_schema(),
            )
            return types.ListToolsResult(tools=[] if fault == "missing" else [tool])

        async def call_tool(self, name, arguments):
            nonlocal call_started, call_exited
            call_started = True
            try:
                if fault == "timeout":
                    await anyio.sleep_forever()
                return types.CallToolResult(content=[], structured_content={"id": "bad ID"})
            finally:
                call_exited = True

    monkeypatch.setattr(mcp_evidence, "ClientSession", Client)
    monkeypatch.setattr(McpEvidence, "timeout_seconds", 0.1)
    scope = TenantContext(org_id=uuid4(), principal_id=uuid4(), role=OrgRole.MEMBER)
    tool = McpEvidence(None, scope, uuid4(), uuid4())
    result = await ToolRegistry([tool]).execute(None, tool.name, f'{{"evidence_id":"{uuid4()}"}}')
    assert result.error_code == error
    assert call_started == call_exited == (fault in {"malformed", "timeout"})
