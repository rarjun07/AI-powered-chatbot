from openai import OpenAI, OpenAIError

from app.core.config import get_settings


class AIConfigurationError(RuntimeError):
    """Raised when the AI provider is not configured for this environment."""


class AIProviderError(RuntimeError):
    """Raised when the AI provider cannot return a usable response."""


def generate_reply(history: list[dict[str, str]]) -> str:
    settings = get_settings()
    if not settings.openai_api_key:
        raise AIConfigurationError("OPENAI_API_KEY is not configured.")

    try:
        client = OpenAI(
            api_key=settings.openai_api_key,
            timeout=settings.openai_timeout_seconds,
            max_retries=1,
        )
        response = client.responses.create(
            model=settings.openai_model,
            input=history,
            max_output_tokens=settings.openai_max_output_tokens,
        )
    except OpenAIError as exc:
        raise AIProviderError("The AI provider request failed.") from exc

    reply = response.output_text.strip()
    if not reply:
        raise AIProviderError("The AI provider returned an empty response.")
    return reply
