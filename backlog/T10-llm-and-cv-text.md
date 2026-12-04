# T10: CV text extraction and LLM client
Depends on: T04, T05

1. `extract_text(blob_key) -> str` using pypdf (PDF) and python-docx (DOCX). Empty result (e.g. scanned PDF) raises `NoTextError`.
2. `llm.py`: thin wrapper over the Anthropic SDK with one function `structured(prompt, system, schema, model)` that forces a tool call returning JSON matching a pydantic schema, retries once on schema failure, and returns `(parsed, model_version)`. Model id comes from env `LLM_MODEL`.

Acceptance criteria
1. Extraction tested on small fixture PDF and DOCX; scanned/empty fixture raises `NoTextError`.
2. LLM wrapper tested with a mocked SDK client: valid output parsed, invalid output retried once then raises `LLMError`.
3. No network in unit tests.
