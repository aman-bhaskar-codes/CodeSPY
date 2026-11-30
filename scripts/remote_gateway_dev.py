"""A throwaway gateway for trying the workbench against a VS Code server (DE-2 spike): no login, no database.

    python scripts/remote_gateway_dev.py --port 8000 --server 127.0.0.1:18000 --token-file work/reh-token

It serves only the session gateway routes, for any session id, and answers every request as a signed-in member.
Never run it anywhere but a developer's own machine.
"""

import argparse
from pathlib import Path
from uuid import uuid4

import uvicorn
from app.api.remote_gateway import register_remote_gateway
from app.domain.scope import OrgRole, TenantContext
from app.ports.remote import RemoteTarget
from fastapi import FastAPI


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--port", type=int, default=8000)
    parser.add_argument("--server", required=True, help="host:port of the server")
    parser.add_argument("--token-file", type=Path, required=True)
    parser.add_argument("--origin", default="http://127.0.0.1:5173")
    args = parser.parse_args()
    host, _, port = args.server.partition(":")
    token = args.token_file.read_text().strip()

    class Targets:
        async def resolve(self, ctx: TenantContext, session_id: object) -> RemoteTarget:
            return RemoteTarget(host, int(port), token)

    async def resource_context(request, table, session_id, *, write=False):  # type: ignore[no-untyped-def]
        return TenantContext(org_id=uuid4(), principal_id=uuid4(), role=OrgRole.MEMBER)

    app = FastAPI()
    register_remote_gateway(
        app, Targets(), resource_context=resource_context, origin=args.origin
    )
    uvicorn.run(app, host="127.0.0.1", port=args.port, log_level="warning")


if __name__ == "__main__":
    main()
