# ruff: noqa: E501
"""``cite_claim``: state one finding about the repository with the lines it rests on, and have it checked.

The check is deterministic and runs on the server, not in the model: the cited lines are read from
the workspace and the quoted text must appear in them. A claim whose quote is found is *verified*;
one whose file, lines or quote do not match is *contradicted* (shown to the person as a problem); one
cited without a quote is only *unverified*, because naming a range proves nothing about its content.
"""

import re
from typing import Annotated, Any, ClassVar, Literal
from uuid import uuid4

from pydantic import Field

from app.contracts.agent_events import (
    EvidenceClaim,
    EvidenceRef,
    SourceRangeProvenance,
    ToolClass,
    VerifierState,
)
from app.contracts.agent_tools import AgentToolArgs, AgentToolResultV1
from app.ports.sandbox import NotATextFile, WorkspaceFileNotFound, normalize_workspace_path
from app.services.agent.tools.base import Tool, ToolContext, fail, succeed
from app.services.agent.tools.text import evidence_id, is_sensitive

MAX_CITED_LINES = 200


class CiteClaimArgs(AgentToolArgs):
    text: Annotated[str, Field(min_length=3, max_length=500)]
    kind: Literal["observation", "derivation", "inference"] = "observation"
    path: Annotated[str, Field(min_length=1, max_length=1024)]
    start_line: Annotated[int, Field(ge=1)]
    end_line: Annotated[int, Field(ge=1)]
    quote: Annotated[str, Field(min_length=1, max_length=300)] | None = None


def squash(text: str) -> str:
    """Whitespace-insensitive form, so indentation and line breaks do not decide a match."""
    return re.sub(r"\s+", " ", text).strip()


class CiteClaim(Tool):
    name: ClassVar[str] = "cite_claim"
    description: ClassVar[str] = (
        "Record one finding about the repository together with where it comes from: the file, the "
        "line range, and a short exact quote from those lines. The server reads the lines and "
        "checks the quote, then shows the person the claim as verified, unverified (no quote) or "
        "contradicted (the lines do not say that). Use it for each finding you report, after "
        "reading the code; never cite lines you have not read."
    )
    args_model: ClassVar[type[AgentToolArgs]] = CiteClaimArgs
    tool_class: ClassVar[ToolClass] = "read"

    async def run(self, ctx: ToolContext, args: Any) -> AgentToolResultV1:
        path = normalize_workspace_path(args.path)
        if is_sensitive(path):
            return fail(
                "denied", "sensitive_path", "That file holds credentials; it cannot be cited."
            )
        if args.end_line < args.start_line or args.end_line - args.start_line >= MAX_CITED_LINES:
            return fail(
                "invalid",
                "bad_range",
                f"Cite at most {MAX_CITED_LINES} lines, with the end after the start.",
            )
        verdict: VerifierState
        try:
            piece = await ctx.sandbox.read_file(ctx.handle, path, args.start_line, args.end_line)
        except (WorkspaceFileNotFound, NotATextFile):
            verdict, reason = "contradicted", f"{path} is not a text file of the workspace."
            last = args.end_line
            file_hash = ""
        else:
            last = piece.end_line if piece.end_line else args.start_line
            file_hash = piece.file_hash
            if not piece.content.strip():
                verdict, reason = "contradicted", f"{path} has no lines in that range."
            elif args.quote is None:
                verdict, reason = (
                    "unverified",
                    "No quote was given, so the lines were not compared.",
                )
            elif squash(args.quote) in squash(piece.content):
                verdict, reason = "verified", "The quote appears in the cited lines."
            else:
                verdict, reason = "contradicted", "The quote does not appear in the cited lines."
        claim = EvidenceClaim(
            claim_id="claim-" + uuid4().hex[:12],
            kind=args.kind,
            text=args.text,
            provenance=(
                SourceRangeProvenance(path=path, start_line=args.start_line, end_line=last),
            ),
            verifier=verdict,
        )
        evidence: tuple[EvidenceRef, ...] = ()
        if file_hash and verdict != "contradicted":
            evidence = (
                EvidenceRef(
                    evidence_id=evidence_id(path, args.start_line, last, file_hash),
                    provenance=SourceRangeProvenance(
                        path=path, start_line=args.start_line, end_line=last
                    ),
                ),
            )
        result = succeed(
            f"{verdict}: {reason}",
            summary=f"claim {verdict}: {path}:{args.start_line}-{last}",
            evidence=evidence,
        )
        return result.model_copy(update={"claim": claim})
