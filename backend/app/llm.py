import base64
import json
import urllib.error
import urllib.request
import uuid
from io import BytesIO
from urllib.parse import quote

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


def _build_client(
    provider: str, name: str, model: str, settings: Settings, **extra_kwargs
):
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
        raise LLMError(
            f"cannot bind tools for {schema.__name__}: {type(exc).__name__}"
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


# Portrait A4 at 150 dpi is 1240×1754. This model rounds each side to a multiple of 16,
# so request the nearest legal size (1232×1744).
BANNER_WIDTH = 1232
BANNER_HEIGHT = 1744
# flux-2-klein rejects an input image whose side is 512 or more
_INPUT_MAX = 511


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


def _shrink_input(data: bytes, mime: str) -> tuple[bytes, str]:
    """Workers AI input images must be smaller than 512px on each side."""
    try:
        img = Image.open(BytesIO(data))
        img.load()
    except Exception as exc:
        raise LLMError(f"cannot decode image: {type(exc).__name__}") from exc
    if max(img.size) <= _INPUT_MAX:
        return data, mime
    img.thumbnail((_INPUT_MAX, _INPUT_MAX))
    if img.mode not in ("RGB", "RGBA"):
        img = img.convert("RGBA")
    buf = BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue(), "image/png"


def _multipart(
    fields: list[tuple[str, str]], files: list[tuple[str, bytes, str]]
) -> tuple[bytes, str]:
    boundary = f"----banner{uuid.uuid4().hex}"
    chunks: list[bytes] = []
    for name, value in fields:
        chunks.append(
            f'--{boundary}\r\nContent-Disposition: form-data; name="{name}"\r\n\r\n{value}\r\n'.encode()
        )
    for name, data, mime in files:
        chunks.append(
            (
                f"--{boundary}\r\n"
                f'Content-Disposition: form-data; name="{name}"; filename="{name}.img"\r\n'
                f"Content-Type: {mime}\r\n\r\n"
            ).encode()
            + data
            + b"\r\n"
        )
    chunks.append(f"--{boundary}--\r\n".encode())
    return b"".join(chunks), f"multipart/form-data; boundary={boundary}"


def _post_workers(url: str, token: str, body: bytes, content_type: str) -> bytes:
    req = urllib.request.Request(
        url,
        data=body,
        method="POST",
        headers={"Authorization": f"Bearer {token}", "Content-Type": content_type},
    )
    try:
        with urllib.request.urlopen(req) as resp:
            return resp.read()
    except urllib.error.HTTPError as exc:
        # status only: the provider body and HTTPError text can echo the request
        raise LLMError(f"image generation failed: HTTP {exc.code}") from exc
    except Exception as exc:
        raise LLMError(f"image generation failed: {type(exc).__name__}") from exc


def _image_from_workers(raw: bytes) -> bytes:
    if raw[:8] == b"\x89PNG\r\n\x1a\n":
        return raw
    try:
        payload = json.loads(raw)
    except json.JSONDecodeError as exc:
        raise LLMError("no image in workers AI reply") from exc
    result = payload.get("result") if isinstance(payload, dict) else None
    image = result.get("image") if isinstance(result, dict) else None
    if not isinstance(image, str) or not image.strip():
        raise LLMError("no image in workers AI reply")
    try:
        return base64.b64decode("".join(image.split()), validate=True)
    except Exception as exc:
        raise LLMError("cannot decode image bytes") from exc


def generate_image(
    prompt: str,
    images: list,  # list of (label: str, data: bytes, mime: str)
    model: str | None = None,
) -> bytes:
    """Generate a banner PNG via Cloudflare Workers AI."""
    settings = Settings()
    account = settings.CLOUDFLARE_ACCOUNT_ID
    token = settings.CLOUDFLARE_API_TOKEN
    if not account or not token:
        raise LLMError("CLOUDFLARE_ACCOUNT_ID and CLOUDFLARE_API_TOKEN must be set")
    name = model or settings.BANNER_MODEL
    url = (
        "https://api.cloudflare.com/client/v4/accounts/"
        f"{quote(account, safe='')}/ai/run/{quote(name, safe='/')}"
    )
    lines = [prompt]
    files: list[tuple[str, bytes, str]] = []
    for i, (label, data, mime) in enumerate(images):
        lines.append(f"image {i}: {label}")
        files.append((f"input_image_{i}", *_shrink_input(data, mime)))
    body, content_type = _multipart(
        [
            ("prompt", "\n".join(lines)),
            ("width", str(BANNER_WIDTH)),
            ("height", str(BANNER_HEIGHT)),
        ],
        files,
    )
    return _ensure_png(
        _image_from_workers(_post_workers(url, token, body, content_type))
    )
