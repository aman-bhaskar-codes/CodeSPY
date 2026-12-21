from app.contracts.agent_tools import AgentToolArgs
from app.contracts.workspace import ExecRequestV1
from app.services.agent.tools.start_preview import StartFullStackPreview


async def test_full_stack_launch_uses_valid_sandbox_arguments():
    plan = await StartFullStackPreview().prepare(None, AgentToolArgs())
    request = ExecRequestV1(argv=plan.argv, cwd=plan.cwd, timeout_s=plan.timeout_s)
    assert request.argv[:3] == ("python3", "-I", "-c")
    compile(request.argv[3], "<full-stack launcher>", "exec")
    compile(request.argv[4], "<full-stack frontend>", "exec")
    compile(request.argv[5], "<full-stack backend supervisor>", "exec")
