from types import SimpleNamespace

import pytest
from pydantic import BaseModel

from app import llm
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
