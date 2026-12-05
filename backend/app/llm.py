import anthropic
from pydantic import BaseModel, ValidationError

from app.config import Settings

TOOL_NAME = "record"
ATTEMPTS = 2  # first call plus one retry on schema failure
# ponytail: fixed output cap, no streaming or token accounting; add when a schema needs more
MAX_TOKENS = 4096


class LLMError(Exception):
    """The LLM step failed: no model configured, an Anthropic API error, or no schema-valid output after retrying."""


def structured(
    prompt: str,
    system: str,
    schema: type[BaseModel],
    model: str | None = None,
    client=None,
) -> tuple[BaseModel, str]:
    settings = Settings()
    model = model or settings.LLM_MODEL
    if not model:
        raise LLMError("LLM_MODEL is not set; configure it in the environment")
    client = client or anthropic.Anthropic(api_key=settings.ANTHROPIC_API_KEY)
    tool = {
        "name": TOOL_NAME,
        "description": f"Record the {schema.__name__} result.",
        "input_schema": schema.model_json_schema(),
    }
    for _ in range(ATTEMPTS):
        try:
            response = client.messages.create(
                model=model,
                max_tokens=MAX_TOKENS,
                system=system,
                tools=[tool],
                tool_choice={"type": "tool", "name": TOOL_NAME},
                messages=[{"role": "user", "content": prompt}],
            )
        except anthropic.APIError as exc:  # the SDK already retried
            raise LLMError(f"Anthropic API error: {exc}") from exc
        block = next((b for b in response.content if b.type == "tool_use"), None)
        if block is None:
            continue
        try:
            return schema.model_validate(block.input), response.model
        except ValidationError:
            continue
    raise LLMError(f"no valid {schema.__name__} after {ATTEMPTS} attempts")
