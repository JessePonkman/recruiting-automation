from types import SimpleNamespace

import anthropic
import httpx
import pytest
from pydantic import BaseModel

from app.llm import LLMError, structured


class Candidate(BaseModel):
    name: str
    years: int


class FakeMessages:
    """Scripted stand-in for client.messages; replays one response per call."""

    def __init__(self, responses):
        self.responses = list(responses)
        self.calls = []

    def create(self, **kwargs):
        self.calls.append(kwargs)
        return self.responses.pop(0)


class FakeClient:
    def __init__(self, *responses):
        self.messages = FakeMessages(responses)


def tool_use(payload, model="claude-test-model"):
    block = SimpleNamespace(type="tool_use", name="record", input=payload)
    return SimpleNamespace(model=model, content=[block])


def text_only(model="claude-test-model"):
    block = SimpleNamespace(type="text", text="I cannot call the tool.")
    return SimpleNamespace(model=model, content=[block])


def run(client, model="claude-test-model"):
    return structured(
        "Extract the candidate.", "You extract CVs.", Candidate, model, client=client
    )


def test_valid_tool_output_is_parsed_and_returns_model_version():
    client = FakeClient(tool_use({"name": "Jane", "years": 6}))

    parsed, model_version = run(client)

    assert parsed == Candidate(name="Jane", years=6)
    assert model_version == "claude-test-model"


def test_request_forces_a_tool_call_whose_schema_is_the_pydantic_model():
    client = FakeClient(tool_use({"name": "Jane", "years": 6}))

    run(client)

    (call,) = client.messages.calls
    assert call["model"] == "claude-test-model"
    assert call["system"] == "You extract CVs."
    assert call["messages"][-1]["content"] == "Extract the candidate."
    assert call["tool_choice"] == {"type": "tool", "name": call["tools"][0]["name"]}
    assert call["tools"][0]["input_schema"] == Candidate.model_json_schema()


def test_invalid_output_is_retried_once_then_succeeds():
    client = FakeClient(
        tool_use({"name": "Jane", "years": "many"}),
        tool_use({"name": "Jane", "years": 6}),
    )

    parsed, _ = run(client)

    assert parsed == Candidate(name="Jane", years=6)
    assert len(client.messages.calls) == 2


def test_invalid_output_twice_raises_llm_error():
    client = FakeClient(
        tool_use({"name": "Jane"}), tool_use({"name": "Jane", "years": "many"})
    )

    with pytest.raises(LLMError):
        run(client)
    assert len(client.messages.calls) == 2


def test_missing_tool_call_twice_raises_llm_error():
    client = FakeClient(text_only(), text_only())

    with pytest.raises(LLMError):
        run(client)
    assert len(client.messages.calls) == 2


def test_model_defaults_to_llm_model_setting(monkeypatch):
    monkeypatch.setenv("LLM_MODEL", "env-model")
    client = FakeClient(tool_use({"name": "Jane", "years": 6}, model="env-model"))

    _, model_version = structured("Extract.", "System.", Candidate, client=client)

    assert client.messages.calls[0]["model"] == "env-model"
    assert model_version == "env-model"


def test_model_defaults_to_claude_sonnet_when_env_is_unset(monkeypatch):
    monkeypatch.delenv("LLM_MODEL", raising=False)
    client = FakeClient(tool_use({"name": "Jane", "years": 6}))

    structured("Extract.", "System.", Candidate, client=client)

    assert client.messages.calls[0]["model"] == "claude-sonnet-5-5"


def test_empty_model_raises_llm_error_before_any_call(monkeypatch):
    monkeypatch.setenv("LLM_MODEL", "")
    client = FakeClient(tool_use({"name": "Jane", "years": 6}))

    with pytest.raises(LLMError, match="LLM_MODEL"):
        structured("Extract.", "System.", Candidate, client=client)

    assert client.messages.calls == []


def test_sdk_connection_error_is_raised_as_llm_error():
    request = httpx.Request("POST", "https://api.anthropic.com/v1/messages")

    class Failing:
        def __init__(self):
            self.calls = 0
            self.messages = self

        def create(self, **kwargs):
            self.calls += 1
            raise anthropic.APIConnectionError(request=request)

    client = Failing()

    with pytest.raises(LLMError):
        run(client)

    assert client.calls == 1, "SDK already retries; no extra retry here"
