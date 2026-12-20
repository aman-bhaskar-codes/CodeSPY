from app.adapters.model.gemini_agent import GeminiAgentModel
from app.services.agent.model_states import describe_model_failure

CODES = [
    "model_timeout",
    "model_unreachable",
    "model_rate_limited",
    "model_quota_exhausted",
    "model_unavailable",
    "model_authentication",
    "model_request_rejected",
    "model_response_too_large",
    "model_error",
]


def test_every_code_has_its_own_plain_message_and_quota_is_not_retryable():
    messages = {describe_model_failure(code, True).message for code in CODES}
    assert len(messages) == len(CODES)
    assert not describe_model_failure("model_quota_exhausted", True).retryable
    assert not describe_model_failure("model_authentication", True).retryable
    assert describe_model_failure("model_timeout", False).retryable


def test_an_unknown_code_keeps_the_adapters_flag():
    assert describe_model_failure("throttled", False).retryable is False
    assert (
        describe_model_failure("throttled", True).message
        == "The model could not answer. Try again."
    )


def test_no_message_quotes_a_provider_or_a_key():
    for code in CODES:
        text = describe_model_failure(code, True).message.lower()
        assert "api key" not in text and "http" not in text and "gemini" not in text
    assert GeminiAgentModel is not None
