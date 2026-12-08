import base64
from io import BytesIO

from langchain_anthropic import ChatAnthropic
from langchain_google_genai import ChatGoogleGenerativeAI
from PIL import Image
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


def _build_client(provider: str, name: str, model: str, settings: Settings, **extra_kwargs):
    """Build a chat client from CHAT_MODELS. Raises LLMError on construction failure."""
    try:
        cls, key_setting = CHAT_MODELS[provider]
        return cls(
            model=name,
            api_key=getattr(settings, key_setting),
            max_tokens=MAX_TOKENS,
            **extra_kwargs,
        )
    except Exception as exc:
        # no exc text: a pydantic error can echo the api_key
        raise LLMError(
            f"cannot build LLM client for {model}: check its API key setting ({type(exc).__name__})"
        ) from exc


def _bind(model: str, schema: type[BaseModel], client, settings: Settings):
    provider, _, name = model.partition(":")
    if provider not in CHAT_MODELS or not name:
        raise LLMError(
            f"LLM_MODEL must be 'provider:model' with provider in {sorted(CHAT_MODELS)}, got {model!r}"
        )
    if client is None:
        client = _build_client(provider, name, model, settings)
    try:
        # ponytail: broad except, provider clients raise version-dependent types (they already retry 429s)
        return client.bind_tools([schema], tool_choice=schema.__name__), name
    except Exception as exc:
        raise LLMError(f"cannot bind tools for {schema.__name__}: {type(exc).__name__}") from exc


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


def _extract_image_bytes(reply) -> bytes:
    """Extract and base64-decode the first image_url block from a reply. Raises LLMError if absent or corrupt."""
    blocks = reply.content if isinstance(reply.content, list) else [reply.content]
    for raw in blocks:
        if isinstance(raw, str):
            continue  # text-only content; LangChain mixed lists may contain bare strings
        # LangChain returns dicts; test fakes may use SimpleNamespace — normalise to dict
        block = raw if isinstance(raw, dict) else vars(raw)
        if block.get("type") != "image_url":
            continue
        iu = block.get("image_url") or {}
        _, sep, rest = iu.get("url", "").partition(",")
        if not sep:
            raise LLMError("malformed data URI in image reply")
        try:
            return base64.b64decode(rest)
        except Exception as exc:
            raise LLMError("cannot decode image bytes") from exc
    raise LLMError("no image block in reply")


def _ensure_png(data: bytes) -> bytes:
    """Return PNG bytes, converting from other formats via Pillow if needed."""
    if data[:8] == b"\x89PNG\r\n\x1a\n":
        return data
    try:
        img = Image.open(BytesIO(data))
        buf = BytesIO()
        img.save(buf, format="PNG")
        return buf.getvalue()
    except Exception as exc:
        raise LLMError(f"cannot decode image: {type(exc).__name__}") from exc


def generate_image(
    prompt: str,
    images: list,  # list of (label: str, data: bytes, mime: str)
    model: str | None = None,
    client=None,
) -> bytes:
    """Generate a banner image via a google_genai model. Returns PNG bytes."""
    settings = Settings()
    effective_model = model or settings.BANNER_MODEL
    provider, _, name = effective_model.partition(":")
    if provider != "google_genai":
        raise LLMError(
            f"generate_image requires google_genai provider, got {effective_model!r}"
        )
    if client is None:
        client = _build_client(
            provider,
            name,
            effective_model,
            settings,
            response_modalities=["IMAGE"],
            image_config={"aspect_ratio": "2:3"},
        )
    content: list = [{"type": "text", "text": prompt}]
    for label, data, mime in images:
        b64 = base64.b64encode(data).decode()
        content.append({"type": "text", "text": label})
        content.append({"type": "image_url", "image_url": {"url": f"data:{mime};base64,{b64}"}})
    try:
        reply = client.invoke([("human", content)])
    except Exception as exc:
        raise LLMError(f"image generation failed: {exc}") from exc
    return _ensure_png(_extract_image_bytes(reply))
