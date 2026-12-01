from functools import lru_cache

from openai import APITimeoutError, OpenAI, OpenAIError, RateLimitError

from app.core.config import get_settings


class AIConfigurationError(RuntimeError):
    """Raised when the AI provider is not configured for this environment."""


class AIProviderError(RuntimeError):
    """Raised when the AI provider cannot return a usable response."""


class AIProviderTimeoutError(AIProviderError):
    """Raised when the provider does not respond before the configured timeout."""


class AIProviderRateLimitError(AIProviderError):
    """Raised when the provider rejects the request because of its own rate limit."""


@lru_cache(maxsize=1)
def get_openai_client() -> OpenAI:
    settings = get_settings()
    if not settings.openai_api_key:
        raise AIConfigurationError("OPENAI_API_KEY is not configured.")
    return OpenAI(
        api_key=settings.openai_api_key,
        timeout=settings.openai_timeout_seconds,
        max_retries=0,
    )


def generate_reply(history: list[dict[str, str]]) -> str:
    settings = get_settings()
    client = get_openai_client()

    try:
        response = client.responses.create(
            model=settings.openai_model,
            input=history,
            max_output_tokens=settings.openai_max_output_tokens,
        )
    except APITimeoutError as exc:
        raise AIProviderTimeoutError("The AI provider request timed out.") from exc
    except RateLimitError as exc:
        raise AIProviderRateLimitError("The AI provider is temporarily rate limited.") from exc
    except OpenAIError as exc:
        raise AIProviderError("The AI provider request failed.") from exc

    reply = response.output_text.strip()
    if not reply:
        raise AIProviderError("The AI provider returned an empty response.")
    return reply
