"""Approved, bounded browser interactions with a copied session preview."""

import base64
import hashlib
import json
from collections.abc import Sequence
from typing import Any, Literal, Protocol
from uuid import UUID

import httpx
from pydantic import Field, model_validator

from app.contracts.agent_tools import (
    AgentToolArgs,
    AgentToolResultV1,
    ReviewImageV1,
    ToolFrameV1,
)
from app.domain.scope import TenantContext
from app.services.agent.tools.base import ToolContext, fail, succeed
from app.services.agent.tools.exec_tools import ExecPlan, ExecTool
from app.services.agent.tools.preview import PortTarget, PreviewUnavailableError, fetch_preview
from app.services.agent.tools.preview_assets import Resource, fetch_resources

#: Actions about the whole page, so they take no role or name.
PAGE_ACTIONS = frozenset({"reload", "observe", "viewport", "assert_fits", "capture"})
#: Fixed screen sizes (width x height) the browser can switch to, so layout is checked at each.
VIEWPORTS = {"mobile": (375, 812), "tablet": (768, 1024), "desktop": (1280, 800)}


class BrowserAction(AgentToolArgs):
    action: Literal[
        "observe",
        "click",
        "fill",
        "filter",
        "reload",
        "assert_visible",
        "assert_hidden",
        "viewport",
        "assert_fits",
        "capture",
    ]
    role: Literal["button", "textbox", "combobox", "checkbox", "listitem", "heading"] | None = None
    name: str | None = Field(default=None, min_length=1, max_length=160)
    value: str | None = Field(default=None, max_length=256)

    @model_validator(mode="after")
    def validate_target(self) -> "BrowserAction":
        targeted = self.action not in PAGE_ACTIONS
        if targeted != (self.role is not None and self.name is not None):
            raise ValueError("Targeted actions need an exact accessible role and name")
        if not targeted and (self.role is not None or self.name is not None):
            raise ValueError("Page actions take no target")
        if (self.action in {"fill", "filter", "viewport"}) != (self.value is not None):
            raise ValueError("Only fill, filter and viewport take a value")
        if self.action == "viewport" and self.value not in VIEWPORTS:
            raise ValueError("The viewport is mobile, tablet or desktop")
        return self


def step_label(index: int, action: BrowserAction) -> str:
    """A plain description of one step. The typed value is left out: it may be a secret."""
    where = f"the {action.name} {action.role}" if action.name else ""
    verbs = {
        "click": f"Click {where}",
        "fill": f"Type into {where}",
        "filter": f"Choose an option in {where}",
        "assert_visible": f"Check {where} is visible",
        "assert_hidden": f"Check {where} is hidden",
        "reload": "Reload the page",
        "viewport": f"Switch to a {action.value} screen",
        "assert_fits": "Check nothing spills past the screen width",
        "capture": "Take a picture of the page for review",
        "observe": "Read the page",
    }
    return f"{index + 1}. {verbs[action.action]}"[:160]


#: Why a step failed, in words the agent can act on; always from this fixed set.
FAILURE_REASONS = {
    "left_page": (
        " The page left the preview address (a form submit or link navigated away): "
        "handle submits in JavaScript with preventDefault and fetch, then check again."
    ),
    "api_not_settled": (
        " A request to the app's API never finished: check the server route and its response."
    ),
    "reload_timeout": " The page did not finish loading after a reload.",
    "overflow": (
        " The page is wider than the screen so it scrolls sideways: fix widths, wrapping or "
        "media queries, then check again."
    ),
    "not_found": (
        " No element matched that exact role and name, or it was not ready in time: "
        "check the label text in the page."
    ),
}


class BrowserActionsArgs(AgentToolArgs):
    actions: list[BrowserAction] = Field(min_length=1, max_length=12)


class BrowserActionsRenderer(Protocol):
    async def run(
        self,
        html: bytes,
        actions: list[BrowserAction],
        *,
        uds: str | None = None,
        resources: Sequence[Resource] = (),
    ) -> dict[str, Any]: ...


class SessionBrowserActions(ExecTool):
    name = "run_session_browser_actions"
    source = "workspace_preview"
    description = (
        "With approval, run a short sequence of accessible browser actions on the preview port "
        "named by the user. Filter selects an option by exact label or value. "
        "Observe returns visible page text. Viewport (value mobile, tablet or desktop) switches "
        "the screen size; assert_fits fails if the page scrolls sideways at the current size. "
        "Capture keeps one picture of the page for you to look at when images are enabled; "
        "it proves nothing by itself."
    )
    args_model = BrowserActionsArgs
    timeout_seconds = 40
    max_argument_bytes = 8192

    def __init__(
        self,
        target: PortTarget,
        renderer: BrowserActionsRenderer,
        identity: TenantContext,
        session_id: UUID,
        port: int,
        *,
        live: bool = False,
    ) -> None:
        self.target, self.renderer, self.identity = target, renderer, identity
        self.session_id, self.port = session_id, port
        self.live = live

    async def prepare(
        self, ctx: ToolContext, args: BrowserActionsArgs
    ) -> ExecPlan | AgentToolResultV1:
        actions = json.dumps([action.model_dump(exclude_none=True) for action in args.actions])
        if len(actions) > 1800:
            return fail("invalid", "browser_actions_too_long", "Shorten the browser action batch.")
        return ExecPlan(
            argv=(actions,),
            cwd=".",
            timeout_s=40,
            env={},
            shell=False,
            risk="medium",
            display=f"Interactive preview on port {self.port}: {actions}",
            rule_key="session_browser_actions",
        )

    async def run_plan(self, ctx: ToolContext, plan: ExecPlan) -> AgentToolResultV1:
        try:
            html = await fetch_preview(self.target, self.identity, self.session_id, self.port)
            if isinstance(html, AgentToolResultV1):
                return html
            args = BrowserActionsArgs.model_validate_json('{"actions":' + plan.argv[0] + "}")
            resources, missing = await fetch_resources(
                self.target, self.identity, self.session_id, self.port, html
            )
            if self.live:
                target = await self.target(self.identity.org_id, self.session_id, self.port)
                if target is None or not target.uds:
                    raise PreviewUnavailableError
                evidence = await self.renderer.run(
                    html, args.actions, uds=target.uds, resources=resources
                )
            else:
                evidence = await self.renderer.run(html, args.actions, resources=resources)
        except (httpx.HTTPError, PreviewUnavailableError):
            return fail(
                "unavailable", "browser_actions_failed", "The isolated browser could not finish."
            )
        review = _review_image(evidence.get("review"), args.actions)
        frames = tuple(
            ToolFrameV1(
                index=frame["index"],
                label=step_label(frame["index"], args.actions[frame["index"]]),
                jpeg_base64=frame["jpeg"],
            )
            for frame in evidence.get("frames", ())
        )
        page_text = evidence["text"]
        if missing:
            page_text += (
                "\nFiles this page links to that could not be loaded (it will look broken): "
                + ", ".join(missing[:20])
            )
        if self.live and evidence.get("apiResponses"):
            requests = "; ".join(
                f"{method} {path} → HTTP {status}"
                for method, path, status in evidence["apiResponses"]
            )
            page_text += "\nAPI responses: " + requests
        if (failure := evidence.get("failure")) is not None:
            action = args.actions[failure["index"]]
            where = f" on {action.role} {action.name!r}" if action.name else ""
            why = FAILURE_REASONS.get(failure.get("reason"), "")
            if isinstance(controls := failure.get("controls"), str) and controls:
                page_text += (
                    "\nControls on the page (use these exact roles and names):\n" + controls[:1200]
                )
            result = succeed(
                page_text,
                summary=f"Browser check failed at step {failure['index'] + 1}: "
                f"{action.action}{where}.{why}",
            )
            return result.model_copy(
                update={
                    "status": "invalid",
                    "error_code": "browser_check_failed",
                    "frames": frames,
                    "review_image": review,
                }
            )
        return succeed(
            page_text,
            summary=(
                f"Completed {len(evidence['outcomes'])} browser actions on port {self.port}. "
                f"Blocked requests: {evidence['blocked']}."
            ),
            data={
                "port": self.port,
                "html_sha256": hashlib.sha256(html).hexdigest(),
                "browser_actions": evidence["outcomes"],
                "blocked_requests": evidence["blocked"],
                "page_errors": evidence["errors"],
                "resources": len(resources),
                "resources_missing": [path[:80] for path in missing[:8]],
                **({"review_image": True} if review is not None else {}),
            },
        ).model_copy(update={"frames": frames, "review_image": review})


MAX_REVIEW_BYTES = 150_000


def _review_image(raw: Any, actions: Sequence[BrowserAction]) -> ReviewImageV1 | None:
    """The one picture a ``capture`` step kept, if it is a small well-formed JPEG; else none."""
    if not isinstance(raw, dict) or "capture" not in {a.action for a in actions}:
        return None
    data, width, height = raw.get("jpeg"), raw.get("width"), raw.get("height")
    if not isinstance(data, str) or type(width) is not int or type(height) is not int:
        return None
    try:
        image = base64.b64decode(data, validate=True)
    except ValueError:
        return None
    if len(image) > MAX_REVIEW_BYTES or image[:3] != b"\xff\xd8\xff":
        return None
    if not 1 <= width <= 2000 or not 1 <= height <= 4000:
        return None
    return ReviewImageV1(
        label=f"the page at {width} by {height} pixels",
        jpeg_base64=data,
        width=width,
        height=height,
    )
