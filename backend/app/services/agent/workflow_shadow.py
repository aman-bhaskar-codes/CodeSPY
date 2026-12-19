"""Classify workflows locally and observe suggestions."""

import asyncio
import logging
import re
from collections.abc import Awaitable, Callable
from dataclasses import dataclass

from app.contracts.agent_events import WorkflowRoute as WorkflowRoute

ROUTES = frozenset({"evidence_lookup", "reverse_engineer", "improve", "preview_check", "clarify"})
logger = logging.getLogger("codespy.agent.routing")


@dataclass(frozen=True)
class WorkflowSuggestion:
    route: WorkflowRoute
    confidence: float | None = None


WorkflowClassifier = Callable[[str], Awaitable[WorkflowSuggestion]]


def local_workflow_route(request: str) -> WorkflowRoute:
    """Classify a request without calling a provider."""
    text = request.strip().lower()
    if text.startswith("improve the project:"):
        return "improve"
    if re.search(r"\bpreview\b", text) and re.search(r"\b(check|see|tell me|look|inspect)\b", text):
        return "preview_check"
    if (
        re.match(r"(where|which|what does|point me|show me where)\b", text)
        or re.match(r"(?:get|read|show)(?: me)? (?:the )?evidence\b", text)
        or "show me where" in text
    ):
        return "evidence_lookup"
    if re.search(r"\b(trace|recover|reconstruct|reverse engineer|map how)\b", text) or re.match(
        r"explain how\b", text
    ):
        return "reverse_engineer"
    if "read-only" not in text and re.match(
        r"(fix|implement|add|update|change|correct|build|go ahead and apply)\b", text
    ):
        return "improve"
    return "clarify"


async def classify_locally(request: str) -> WorkflowSuggestion:
    return WorkflowSuggestion(local_workflow_route(request))


def select_workflow(request: str) -> WorkflowRoute:
    text = request.strip().lower()
    explicitly_read_only = bool(re.search(r"\bread[- ]only\b", text))
    mixed = re.search(
        r"(?:^|[.;!?]\s*|\b(?:and|then|also)\s+)(?:please\s+)?"
        r"(?:fix|implement|add|update|change|correct|edit|apply|run|execute|delete|push)\b",
        text,
    )
    route = local_workflow_route(text)
    if explicitly_read_only:
        return "evidence_lookup" if route == "evidence_lookup" else "reverse_engineer"
    if mixed and route in ("evidence_lookup", "reverse_engineer", "preview_check"):
        return "clarify"
    return route


async def observe_workflow(classifier: WorkflowClassifier, request: str, session_mode: str) -> None:
    try:
        async with asyncio.timeout(0.5):
            result = await classifier(request)
        confidence = result.confidence
        if result.route not in ROUTES or (
            confidence is not None
            and (type(confidence) not in (int, float) or not 0 <= confidence <= 1)
        ):
            raise ValueError("invalid workflow suggestion")
    except Exception:
        logger.info("workflow_shadow_unavailable")
        return
    logger.info(
        "workflow_shadow route=%s confidence=%s session_mode=%s",
        result.route,
        f"{confidence:.3f}" if confidence is not None else "unscored",
        "act" if session_mode == "act" else "plan",
    )
