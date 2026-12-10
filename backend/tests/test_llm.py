import base64
import io
import json
from types import SimpleNamespace

import pytest
from pydantic import BaseModel

from app import llm
from app.config import Settings
from app.llm import LLMError, structured

MODEL = "google_genai:gemini-test"


class Candidate(BaseModel):
    name: str
    years: int


class FakeClient:
    """Scripted stand-in for a LangChain chat model; replays one reply per invoke."""

    def __init__(self, *responses):
        self.responses = list(responses)
        self.calls = []
        self.tools = None
        self.tool_choice = None

    def bind_tools(self, tools, tool_choice=None):
        self.tools = tools
        self.tool_choice = tool_choice
        return self

    def invoke(self, messages):
        self.calls.append(dict(messages))
        return self.responses.pop(0)


def tool_use(payload, model="gemini-test-model"):
    call = {"name": "Candidate", "args": payload, "id": "call_1"}
    metadata = {"model_name": model} if model else {}
    return SimpleNamespace(tool_calls=[call], response_metadata=metadata)


def text_only(model="gemini-test-model"):
    return SimpleNamespace(
        content="I cannot call the tool.",
        tool_calls=[],
        response_metadata={"model_name": model},
    )


def run(client, model=MODEL):
    return structured(
        "Extract the candidate.", "You extract CVs.", Candidate, model, client=client
    )


def test_valid_tool_output_is_parsed_and_returns_model_version():
    client = FakeClient(tool_use({"name": "Jane", "years": 6}))

    parsed, model_version = run(client)

    assert parsed == Candidate(name="Jane", years=6)
    assert model_version == "gemini-test-model"


def test_model_version_falls_back_to_the_bare_name_without_metadata():
    client = FakeClient(tool_use({"name": "Jane", "years": 6}, model=None))

    _, model_version = run(client)

    assert model_version == "gemini-test"


def test_request_forces_a_tool_call_whose_schema_is_the_pydantic_model():
    client = FakeClient(tool_use({"name": "Jane", "years": 6}))

    run(client)

    (call,) = client.calls
    assert call == {"system": "You extract CVs.", "human": "Extract the candidate."}
    assert client.tools == [Candidate]
    assert client.tool_choice == "Candidate"


def test_invalid_output_is_retried_once_then_succeeds():
    client = FakeClient(
        tool_use({"name": "Jane", "years": "many"}),
        tool_use({"name": "Jane", "years": 6}),
    )

    parsed, _ = run(client)

    assert parsed == Candidate(name="Jane", years=6)
    assert len(client.calls) == 2


def test_invalid_output_twice_raises_llm_error():
    client = FakeClient(
        tool_use({"name": "Jane"}), tool_use({"name": "Jane", "years": "many"})
    )

    with pytest.raises(LLMError, match="Candidate"):
        run(client)
    assert len(client.calls) == 2


def test_missing_tool_call_twice_raises_llm_error():
    client = FakeClient(text_only(), text_only())

    with pytest.raises(LLMError, match="Candidate"):
        run(client)
    assert len(client.calls) == 2


def test_model_defaults_to_llm_model_setting(monkeypatch):
    monkeypatch.setenv("LLM_MODEL", "google_genai:env-model")
    client = FakeClient(tool_use({"name": "Jane", "years": 6}, model=None))

    _, model_version = structured("Extract.", "System.", Candidate, client=client)

    assert len(client.calls) == 1
    assert model_version == "env-model"


def test_default_llm_model_is_gemini(monkeypatch):
    monkeypatch.delenv("LLM_MODEL", raising=False)
    client = FakeClient(tool_use({"name": "Jane", "years": 6}, model=None))

    _, model_version = structured("Extract.", "System.", Candidate, client=client)

    assert model_version == "gemini-flash-lite-latest"


@pytest.mark.parametrize(
    "value", ["", "gemini-flash-lite-latest", "google_genai:", "nope:x"]
)
def test_malformed_or_unknown_env_model_raises_llm_error_before_any_call(
    monkeypatch, value
):
    monkeypatch.setenv("LLM_MODEL", value)
    client = FakeClient(tool_use({"name": "Jane", "years": 6}))

    with pytest.raises(LLMError, match="LLM_MODEL"):
        structured("Extract.", "System.", Candidate, client=client)

    assert client.calls == []


@pytest.mark.parametrize("value", ["gemini-flash-lite-latest", "nope:x"])
def test_explicit_malformed_model_argument_is_rejected_too(value):
    client = FakeClient(tool_use({"name": "Jane", "years": 6}))

    with pytest.raises(LLMError, match="LLM_MODEL"):
        run(client, model=value)

    assert client.calls == []


def test_provider_rate_limit_is_raised_as_llm_error_after_one_call():
    class RateLimitError(Exception):
        pass

    class Failing(FakeClient):
        def invoke(self, messages):
            self.calls.append(dict(messages))
            raise RateLimitError("429 RESOURCE_EXHAUSTED")

    client = Failing()

    with pytest.raises(LLMError):
        run(client)

    assert len(client.calls) == 1, "provider client retries already; none here"


@pytest.fixture
def built(monkeypatch):
    """Registry entries replaced by recording fakes; yields the constructor calls."""
    builds = []

    def make(name):
        def cls(**kwargs):
            builds.append((name, kwargs))
            return FakeClient(tool_use({"name": "Jane", "years": 6}, model=None))

        return cls

    monkeypatch.setitem(
        llm.CHAT_MODELS, "google_genai", (make("google"), "GOOGLE_API_KEY")
    )
    monkeypatch.setitem(
        llm.CHAT_MODELS, "anthropic", (make("anthropic"), "ANTHROPIC_API_KEY")
    )
    return builds


def test_default_model_builds_the_google_class_with_its_key(monkeypatch, built):
    monkeypatch.delenv("LLM_MODEL", raising=False)
    monkeypatch.setenv("GOOGLE_API_KEY", "g-key")
    monkeypatch.setenv("ANTHROPIC_API_KEY", "a-key")

    structured("Extract.", "System.", Candidate)

    assert built == [
        (
            "google",
            {
                "model": "gemini-flash-lite-latest",
                "api_key": "g-key",
                "max_tokens": 4096,
            },
        )
    ]


def test_anthropic_model_builds_the_anthropic_class_with_its_key(monkeypatch, built):
    monkeypatch.setenv("GOOGLE_API_KEY", "g-key")
    monkeypatch.setenv("ANTHROPIC_API_KEY", "a-key")

    structured("Extract.", "System.", Candidate, model="anthropic:claude-x")

    assert built == [
        ("anthropic", {"model": "claude-x", "api_key": "a-key", "max_tokens": 4096})
    ]


def test_client_construction_failure_is_raised_as_llm_error(monkeypatch):
    def broken(**kwargs):
        raise ValueError("missing API key")

    monkeypatch.setitem(llm.CHAT_MODELS, "google_genai", (broken, "GOOGLE_API_KEY"))
    monkeypatch.delenv("LLM_MODEL", raising=False)

    with pytest.raises(LLMError):
        structured("Extract.", "System.", Candidate)


def test_construction_failure_does_not_leak_the_secret_and_names_the_model(monkeypatch):
    original = ValueError("bad key s3cr3t-key-value")

    def broken(**kwargs):
        raise original

    monkeypatch.setitem(llm.CHAT_MODELS, "google_genai", (broken, "GOOGLE_API_KEY"))
    monkeypatch.delenv("LLM_MODEL", raising=False)

    with pytest.raises(LLMError) as err:
        structured("Extract.", "System.", Candidate)

    assert "s3cr3t-key-value" not in str(err.value)
    assert "gemini-flash-lite-latest" in str(err.value)
    assert err.value.__cause__ is original


def test_invoke_failure_keeps_the_original_exception_as_cause():
    original = RuntimeError("boom")

    class Failing(FakeClient):
        def invoke(self, messages):
            raise original

    with pytest.raises(LLMError) as err:
        run(Failing())

    assert err.value.__cause__ is original


def test_first_tool_call_is_the_one_used():
    reply = tool_use({"name": "Jane", "years": 6})
    other = {"name": "Candidate", "args": {"name": "Bob", "years": 1}, "id": "2"}
    reply.tool_calls.append(other)

    parsed, _ = run(FakeClient(reply))

    assert parsed == Candidate(name="Jane", years=6)


# ---------------------------------------------------------------------------
# Banner images: Cloudflare Workers AI
# ---------------------------------------------------------------------------

FLUX = "@cf/black-forest-labs/flux-2-klein-4b"
TOKEN = "tok-secret"  # secret-scan: ignore


def test_banner_model_default_is_workers_ai(monkeypatch):
    monkeypatch.delenv("BANNER_MODEL", raising=False)
    settings = Settings()
    assert settings.BANNER_MODEL == FLUX


def test_banner_model_is_separate_from_llm_model(monkeypatch):
    monkeypatch.delenv("BANNER_MODEL", raising=False)
    monkeypatch.delenv("LLM_MODEL", raising=False)
    settings = Settings()
    assert settings.BANNER_MODEL != settings.LLM_MODEL


def test_cloudflare_credentials_default_empty(monkeypatch):
    monkeypatch.delenv("CLOUDFLARE_ACCOUNT_ID", raising=False)
    monkeypatch.delenv("CLOUDFLARE_API_TOKEN", raising=False)
    settings = Settings(_env_file=None)
    assert settings.CLOUDFLARE_ACCOUNT_ID == ""
    assert settings.CLOUDFLARE_API_TOKEN == ""


def test_banner_model_is_overridden_by_env(monkeypatch):
    monkeypatch.setenv("BANNER_MODEL", "@cf/other/model")
    settings = Settings()
    assert settings.BANNER_MODEL == "@cf/other/model"


def _png(w: int = 1, h: int = 1) -> bytes:
    from PIL import Image

    img = Image.new("RGB", (w, h), (0, 0, 0))
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


def _jpeg(w: int = 2, h: int = 3) -> bytes:
    from PIL import Image

    img = Image.new("RGB", (w, h), (255, 128, 0))
    buf = io.BytesIO()
    img.save(buf, format="JPEG")
    return buf.getvalue()


def _workers_json(data: bytes) -> bytes:
    body = {"success": True, "result": {"image": base64.b64encode(data).decode()}}
    return json.dumps(body).encode()


def _capture(monkeypatch, raw: bytes):
    seen = []

    def urlopen(req, *args, **kwargs):
        seen.append(req)

        class Resp:
            def read(self):
                return raw

            def __enter__(self):
                return self

            def __exit__(self, *exc):
                return False

        return Resp()

    monkeypatch.setattr(llm.urllib.request, "urlopen", urlopen)
    monkeypatch.setenv("CLOUDFLARE_ACCOUNT_ID", "acct")
    monkeypatch.setenv("CLOUDFLARE_API_TOKEN", TOKEN)
    return seen


def _parts(req) -> list[tuple[str, bytes]]:
    content_type = req.get_header("Content-type")
    boundary = content_type.split("boundary=", 1)[1].encode()
    parts = []
    for chunk in req.data.split(b"--" + boundary):
        if b"\r\n\r\n" not in chunk:
            continue
        head, data = chunk.split(b"\r\n\r\n", 1)
        parts.append((head.decode(), data.removesuffix(b"\r\n")))
    return parts


def _field(parts, name: str) -> bytes:
    needle = f'name="{name}"'
    matches = [data for head, data in parts if needle in head]
    assert matches, name
    return matches[0]


def test_generate_image_posts_a4_multipart_to_workers(monkeypatch):
    from app.llm import generate_image

    png = _png()
    jpeg = _jpeg()
    seen = _capture(monkeypatch, _workers_json(png))

    result = generate_image(
        "Design a banner",
        [("style reference", jpeg, "image/jpeg"), ("must appear", png, "image/png")],
    )

    assert result == png
    (req,) = seen
    assert req.full_url == (
        "https://api.cloudflare.com/client/v4/accounts/acct/ai/run/"
        "%40cf/black-forest-labs/flux-2-klein-4b"
    )
    assert req.get_header("Authorization") == f"Bearer {TOKEN}"
    assert req.get_method() == "POST"
    parts = _parts(req)
    prompt = _field(parts, "prompt").decode()
    assert prompt.startswith("Design a banner\n")
    assert "image 0: style reference" in prompt
    assert prompt.index("image 0:") < prompt.index("image 1: must appear")
    assert _field(parts, "width") == b"1232"
    assert _field(parts, "height") == b"1744"
    assert _field(parts, "input_image_0") == jpeg
    assert _field(parts, "input_image_1") == png


def test_generate_image_uses_banner_model_from_env(monkeypatch):
    from app.llm import generate_image

    seen = _capture(monkeypatch, _workers_json(_png()))
    monkeypatch.setenv("BANNER_MODEL", "@cf/other/model")

    generate_image("banner", [])

    assert seen[0].full_url.endswith("/ai/run/%40cf/other/model")


def test_generate_image_shrinks_input_below_512(monkeypatch):
    from PIL import Image

    from app.llm import generate_image

    big = _png(600, 400)
    seen = _capture(monkeypatch, _workers_json(_png()))

    generate_image("banner", [("style reference", big, "image/png")])

    fitted = Image.open(io.BytesIO(_field(_parts(seen[0]), "input_image_0")))
    assert max(fitted.size) <= 511
    assert fitted.size[0] > fitted.size[1]


def test_generate_image_returns_raw_png_body(monkeypatch):
    from app.llm import generate_image

    png = _png(4, 6)
    _capture(monkeypatch, png)

    assert generate_image("banner", []) == png


def test_generate_image_converts_jpeg_reply_to_png(monkeypatch):
    from PIL import Image

    from app.llm import generate_image

    jpeg = _jpeg(2, 3)
    _capture(monkeypatch, _workers_json(jpeg))

    result = generate_image("banner", [])

    assert result[:8] == b"\x89PNG\r\n\x1a\n"
    assert Image.open(io.BytesIO(result)).size == (2, 3)


@pytest.mark.parametrize(
    "raw",
    [
        b"not-json",
        json.dumps({"success": False, "errors": [{"message": TOKEN}]}).encode(),
        json.dumps({"success": True, "result": {}}).encode(),
        json.dumps({"result": {"image": "!!!!"}}).encode(),
    ],
)
def test_generate_image_rejects_bad_reply(monkeypatch, raw):
    from app.llm import generate_image

    _capture(monkeypatch, raw)

    with pytest.raises(LLMError) as err:
        generate_image("banner", [])

    assert TOKEN not in str(err.value)


def test_generate_image_network_error_names_type_not_token(monkeypatch):
    import urllib.error

    from app.llm import generate_image

    def urlopen(req, *args, **kwargs):
        raise urllib.error.URLError(TOKEN)

    monkeypatch.setattr(llm.urllib.request, "urlopen", urlopen)
    monkeypatch.setenv("CLOUDFLARE_ACCOUNT_ID", "acct")
    monkeypatch.setenv("CLOUDFLARE_API_TOKEN", TOKEN)

    with pytest.raises(LLMError, match="URLError") as err:
        generate_image("banner", [])

    assert TOKEN not in str(err.value)


def test_generate_image_shrinks_palette_input(monkeypatch):
    from PIL import Image

    from app.llm import generate_image

    img = Image.new("P", (600, 20))
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    seen = _capture(monkeypatch, _workers_json(_png()))

    generate_image("banner", [("style reference", buf.getvalue(), "image/png")])

    fitted = Image.open(io.BytesIO(_field(_parts(seen[0]), "input_image_0")))
    assert max(fitted.size) <= 511
    assert fitted.mode == "RGBA"


def test_generate_image_http_error_names_status_not_token(monkeypatch):
    import urllib.error

    from app.llm import generate_image

    def urlopen(req, *args, **kwargs):
        raise urllib.error.HTTPError(req.full_url, 401, TOKEN, None, None)

    monkeypatch.setattr(llm.urllib.request, "urlopen", urlopen)
    monkeypatch.setenv("CLOUDFLARE_ACCOUNT_ID", "acct")
    monkeypatch.setenv("CLOUDFLARE_API_TOKEN", TOKEN)

    with pytest.raises(LLMError, match="HTTP 401") as err:
        generate_image("banner", [])

    assert TOKEN not in str(err.value)


def test_generate_image_missing_credentials_names_settings_not_token(monkeypatch):
    from app.llm import generate_image

    monkeypatch.setenv("CLOUDFLARE_API_TOKEN", TOKEN)
    monkeypatch.setenv("CLOUDFLARE_ACCOUNT_ID", "")

    with pytest.raises(LLMError, match="CLOUDFLARE_ACCOUNT_ID") as err:
        generate_image("banner", [])

    assert TOKEN not in str(err.value)


def test_generate_image_rejects_undecodable_input(monkeypatch):
    from app.llm import generate_image

    _capture(monkeypatch, _workers_json(_png()))
    # PNG magic so a caller might accept it, but Pillow cannot decode it
    broken = b"\x89PNG\r\n\x1a\n" + b"nope"

    with pytest.raises(LLMError, match="decode"):
        generate_image("banner", [("style reference", broken, "image/png")])
