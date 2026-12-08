import base64
import io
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


@pytest.mark.parametrize("value", ["", "gemini-flash-lite-latest", "google_genai:", "nope:x"])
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
            {"model": "gemini-flash-lite-latest", "api_key": "g-key", "max_tokens": 4096},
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
# Step 1: Settings.BANNER_MODEL
# ---------------------------------------------------------------------------


def test_banner_model_default_is_gemini_image(monkeypatch):
    monkeypatch.delenv("BANNER_MODEL", raising=False)
    settings = Settings()
    assert settings.BANNER_MODEL == "google_genai:gemini-3.1-flash-lite-image"


def test_banner_model_is_separate_from_llm_model(monkeypatch):
    monkeypatch.delenv("BANNER_MODEL", raising=False)
    monkeypatch.delenv("LLM_MODEL", raising=False)
    settings = Settings()
    assert settings.BANNER_MODEL != settings.LLM_MODEL


def test_banner_model_is_overridden_by_env(monkeypatch):
    monkeypatch.setenv("BANNER_MODEL", "google_genai:other-image-model")
    settings = Settings()
    assert settings.BANNER_MODEL == "google_genai:other-image-model"


# ---------------------------------------------------------------------------
# Steps 2-5: generate_image
# (lazy imports so the existing structured() tests still run while this is unimplemented)
# ---------------------------------------------------------------------------


def _png_1x1() -> bytes:
    from PIL import Image

    img = Image.new("RGB", (1, 1), (0, 0, 0))
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


def _jpeg_wh(w: int = 2, h: int = 3) -> bytes:
    from PIL import Image

    img = Image.new("RGB", (w, h), (255, 128, 0))
    buf = io.BytesIO()
    img.save(buf, format="JPEG")
    return buf.getvalue()


class FakeImageClient:
    """Minimal fake for a LangChain image-capable chat model."""

    def __init__(self, reply):
        self._reply = reply
        self.calls = []

    def invoke(self, messages):
        self.calls.append(messages)
        return self._reply


def _img_block(mime: str, data: bytes) -> SimpleNamespace:
    b64 = base64.b64encode(data).decode()
    return SimpleNamespace(type="image_url", image_url={"url": f"data:{mime};base64,{b64}"})


def _txt_block(text: str) -> SimpleNamespace:
    return SimpleNamespace(type="text", text=text)


def _image_reply(mime: str, data: bytes) -> SimpleNamespace:
    return SimpleNamespace(content=[_img_block(mime, data)])


def _run_image(prompt, images=None, client=None, model="google_genai:image-model"):
    from app.llm import generate_image  # fails until implemented

    return generate_image(prompt, images or [], model=model, client=client)


# --- Step 2: basic pass-through and message structure ---


def test_generate_image_returns_png_bytes_unchanged():
    png = _png_1x1()
    client = FakeImageClient(_image_reply("image/png", png))

    result = _run_image("Design a banner", client=client)

    assert result == png


def test_generate_image_sends_text_then_labeled_images_in_order():
    png = _png_1x1()
    jpeg = _jpeg_wh(2, 3)
    client = FakeImageClient(_image_reply("image/png", png))

    _run_image(
        "Design a banner",
        images=[("style ref", jpeg, "image/jpeg"), ("logo", png, "image/png")],
        client=client,
    )

    (messages,) = client.calls
    assert len(messages) == 1
    role, content = messages[0]
    assert role == "human"

    # Collect type and text/url from each block (handle both dict and SimpleNamespace)
    def btype(b):
        return b["type"] if isinstance(b, dict) else b.type

    def btext(b):
        return b["text"] if isinstance(b, dict) else b.text

    def burl(b):
        iu = b["image_url"] if isinstance(b, dict) else b.image_url
        return iu["url"] if isinstance(iu, dict) else iu.url

    types = [btype(b) for b in content]
    # First block must be the prompt text
    assert btype(content[0]) == "text"
    assert btext(content[0]) == "Design a banner"
    # Then interleaved: text label, image_url — once per image
    text_blocks = [(i, btext(b)) for i, b in enumerate(content) if btype(b) == "text"]
    img_blocks = [(i, burl(b)) for i, b in enumerate(content) if btype(b) == "image_url"]
    assert len(img_blocks) == 2
    # "style ref" label must come before "logo" label
    label_positions = {t: i for i, t in text_blocks}
    assert "style ref" in label_positions
    assert "logo" in label_positions
    assert label_positions["style ref"] < label_positions["logo"]
    # Each label must immediately precede an image_url block
    for label_pos, label_text in [(label_positions["style ref"], "style ref"), (label_positions["logo"], "logo")]:
        assert types[label_pos + 1] == "image_url"
    # Image data URIs contain the correct base64
    jpeg_b64 = base64.b64encode(jpeg).decode()
    png_b64 = base64.b64encode(png).decode()
    urls = [u for _, u in img_blocks]
    assert any(jpeg_b64 in u for u in urls)
    assert any(png_b64 in u for u in urls)


def test_generate_image_discards_text_blocks_in_reply():
    png = _png_1x1()
    client = FakeImageClient(
        SimpleNamespace(
            content=[
                _txt_block("Here is your banner!"),
                _img_block("image/png", png),
                _txt_block("I hope you like it."),
            ]
        )
    )

    result = _run_image("banner", client=client)

    assert result == png


# --- Step 3: JPEG -> PNG conversion ---


def test_generate_image_converts_jpeg_reply_to_png():
    jpeg = _jpeg_wh(2, 3)
    client = FakeImageClient(_image_reply("image/jpeg", jpeg))

    result = _run_image("banner", client=client)

    assert result[:8] == b"\x89PNG\r\n\x1a\n", "result must start with the PNG signature"


def test_generate_image_jpeg_conversion_preserves_dimensions():
    from PIL import Image

    jpeg = _jpeg_wh(2, 3)
    client = FakeImageClient(_image_reply("image/jpeg", jpeg))

    result = _run_image("banner", client=client)

    img = Image.open(io.BytesIO(result))
    assert img.size == (2, 3)


# --- Step 4: LLMError cases ---


def test_generate_image_raises_on_text_only_reply():
    from app.llm import LLMError, generate_image

    client = FakeImageClient(SimpleNamespace(content=[_txt_block("Here is your banner!")]))

    with pytest.raises(LLMError):
        generate_image("banner", [], model="google_genai:m", client=client)


def test_generate_image_raises_on_undecoded_image_bytes():
    from app.llm import LLMError, generate_image

    # Claims to be a JPEG but the bytes after the header are corrupt
    corrupt = b"\xff\xd8\xff\xe0" + b"\x00" * 4  # truncated, PIL can't decode
    b64 = base64.b64encode(corrupt).decode()
    reply = SimpleNamespace(
        content=[SimpleNamespace(type="image_url", image_url={"url": f"data:image/jpeg;base64,{b64}"})]
    )
    client = FakeImageClient(reply)

    with pytest.raises(LLMError):
        generate_image("banner", [], model="google_genai:m", client=client)


def test_generate_image_raises_on_provider_error():
    from app.llm import LLMError, generate_image

    class FailingClient:
        def invoke(self, messages):
            raise RuntimeError("provider 500")

    with pytest.raises(LLMError):
        generate_image("banner", [], model="google_genai:m", client=FailingClient())


def test_generate_image_raises_for_non_google_provider():
    from app.llm import LLMError, generate_image

    with pytest.raises(LLMError, match="google_genai"):
        generate_image("banner", [], model="anthropic:claude-x")


def test_generate_image_construction_failure_names_error_type_not_key(monkeypatch):
    from app.llm import LLMError, generate_image

    def broken(**kwargs):
        raise ValueError("bad key s3cr3t-value")

    monkeypatch.setitem(llm.CHAT_MODELS, "google_genai", (broken, "GOOGLE_API_KEY"))
    monkeypatch.setenv("GOOGLE_API_KEY", "s3cr3t-value")

    with pytest.raises(LLMError) as err:
        generate_image("banner", [], model="google_genai:image-model")

    assert "s3cr3t-value" not in str(err.value)
    assert "ValueError" in str(err.value)


# --- Step 5: client built from BANNER_MODEL with image-specific params ---


def test_generate_image_builds_google_genai_client_with_image_params(monkeypatch):
    from app.llm import generate_image

    builds = []

    def recording_cls(**kwargs):
        builds.append(kwargs)
        png = _png_1x1()
        return FakeImageClient(_image_reply("image/png", png))

    monkeypatch.setitem(llm.CHAT_MODELS, "google_genai", (recording_cls, "GOOGLE_API_KEY"))
    monkeypatch.setenv("GOOGLE_API_KEY", "g-key")
    monkeypatch.setenv("BANNER_MODEL", "google_genai:gemini-3.1-flash-lite-image")

    generate_image("banner", [])  # model=None -> reads BANNER_MODEL

    assert len(builds) == 1
    kw = builds[0]
    assert kw["model"] == "gemini-3.1-flash-lite-image"
    assert kw["api_key"] == "g-key"
    assert "IMAGE" in kw.get("response_modalities", [])
    assert kw.get("image_config") == {"aspect_ratio": "2:3"}
    assert "output_mime_type" not in kw


# --- string content blocks must not crash with TypeError ---


def test_generate_image_raises_llm_error_when_content_is_a_bare_string():
    from app.llm import LLMError, generate_image

    client = FakeImageClient(SimpleNamespace(content="just text"))

    with pytest.raises(LLMError):
        generate_image("banner", [], model="google_genai:m", client=client)


def test_generate_image_raises_llm_error_when_list_contains_string_parts_only():
    from app.llm import LLMError, generate_image

    client = FakeImageClient(SimpleNamespace(content=["just text", "more text"]))

    with pytest.raises(LLMError):
        generate_image("banner", [], model="google_genai:m", client=client)
