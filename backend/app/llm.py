from langchain_anthropic import ChatAnthropic
from langchain_google_genai import ChatGoogleGenerativeAI
from pydantic import BaseModel, ValidationError

from app.config import Settings

ATTEMPTS = 2  # first call plus one retry on schema failure
# ponytail: fixed output cap, no streaming or token accounting; add when a schema needs more
MAX_TOKENS = 4096
# provider -> (chat model class, settings field holding its API key); a new provider is one entry
CHAT_MODELS = {
    "google_genai": (ChatGoogleGenerativeAI, "GOOGLE_API_KEY"),
    "anthropic": (ChatAnthropic, "ANTHROPIC_API_KEY"),
}


class LLMError(Exception):
    """The LLM step failed: bad LLM_MODEL, a provider error, or no schema-valid output after retrying."""


def _bind(model: str, schema: type[BaseModel], client, settings: Settings):
    provider, _, name = model.partition(":")
    if provider not in CHAT_MODELS or not name:
        raise LLMError(
            f"LLM_MODEL must be 'provider:model' with provider in {sorted(CHAT_MODELS)}, got {model!r}"
        )
    try:
        # ponytail: broad except, provider clients raise version-dependent types (they already retry 429s)
        if client is None:
            cls, key_setting = CHAT_MODELS[provider]
            client = cls(
                model=name,
                api_key=getattr(settings, key_setting),
                max_tokens=MAX_TOKENS,
            )
        return client.bind_tools([schema], tool_choice=schema.__name__), name
    except Exception as exc:
        # no exc text: a pydantic error can echo the api_key
        raise LLMError(
            f"cannot build LLM client for {model}: check its API key setting ({type(exc).__name__})"
        ) from exc


def structured(
    prompt: str,
    system: str,
    schema: type[BaseModel],
    model: str | None = None,
    client=None,
) -> tuple[BaseModel, str]:
    settings = Settings()
    bound, name = _bind(model or settings.LLM_MODEL, schema, client, settings)
    for _ in range(ATTEMPTS):
        try:
            reply = bound.invoke([("system", system), ("human", prompt)])
        except Exception as exc:  # ponytail: see _bind
            raise LLMError(f"LLM call failed: {exc}") from exc
        if not reply.tool_calls:
            continue
        try:
            parsed = schema.model_validate(reply.tool_calls[0]["args"])
        except ValidationError:
            continue
        return parsed, reply.response_metadata.get("model_name") or name
    raise LLMError(f"no valid {schema.__name__} after {ATTEMPTS} attempts")
