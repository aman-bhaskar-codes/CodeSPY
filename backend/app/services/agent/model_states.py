"""What the person is told when the model cannot answer, by the adapter's failure code.

Each state says what happened and what to do next, in plain words, and whether trying again
(sending the message again) can help. Nothing here quotes the provider's answer, which can echo the
request.
"""

from dataclasses import dataclass


@dataclass(frozen=True)
class ModelState:
    message: str
    retryable: bool


_STATES = {
    "model_timeout": ModelState(
        "The model took too long to answer. Send your message again; a shorter request may help.",
        True,
    ),
    "model_unreachable": ModelState(
        "The model service could not be reached. Check the connection and send your message again.",
        True,
    ),
    "model_rate_limited": ModelState(
        "The model is busy and the retries ran out. Wait a minute, then send your message again.",
        True,
    ),
    "model_quota_exhausted": ModelState(
        "The model's quota is used up for now, so waiting a minute will not help. "
        "Try again after the quota resets, or ask the owner to use another key or model.",
        False,
    ),
    "model_unavailable": ModelState(
        "The model service is having trouble. Send your message again in a moment.",
        True,
    ),
    "model_authentication": ModelState(
        "The model service refused this deployment's key. The owner needs to check the key.",
        False,
    ),
    "model_request_rejected": ModelState(
        "The model refused this request. Try rephrasing, or start a new session.",
        False,
    ),
    "model_response_too_large": ModelState(
        "The model's answer was too large to use. Ask for a smaller step.",
        False,
    ),
    "model_error": ModelState("The model reported an error. Send your message again.", True),
}
_DEFAULT = ModelState("The model could not answer. Try again.", True)


def describe_model_failure(code: str, retryable: bool) -> ModelState:
    """The state for a failure code; an unknown code keeps the adapter's own retryable flag."""
    known = _STATES.get(code)
    return known if known is not None else ModelState(_DEFAULT.message, retryable)
