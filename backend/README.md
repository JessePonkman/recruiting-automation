# Backend

FastAPI service. Python 3.11+.

```
pip install -e ".[dev]"
cp .env.example .env              # local settings
docker compose up -d              # from the repo root: Postgres 16 + MinIO
uvicorn app.main:app --reload
python -m pytest
python -m ruff check .
```

Routers: every module in `app/routers/` must expose `router`; `app/main.py`
includes them automatically (a module without `router` makes startup fail).

## LLM provider

`LLM_MODEL` is `provider:model`; the default is `google_genai:gemini-flash-lite-latest` (Gemini free tier). A bare id such as `gemini-flash-lite-latest` is rejected.

- Gemini: create a Developer API key in Google AI Studio and set `GOOGLE_API_KEY` in the environment only, never in code. Once the key exists, `google_genai:gemini-4-hydrogen` is a candidate to try (free, but function-calling support is unconfirmed).
- Claude: `LLM_MODEL=anthropic:claude-sonnet-5-5` plus `ANTHROPIC_API_KEY`.
- Free-tier limits are low. Rows that fail on a rate limit are marked `failed`; re-queue them with the rescore endpoint. Run a single worker.
- Adding a provider: one `CHAT_MODELS` entry in `app/llm.py`, its key setting in `app/config.py`, and its package.

Banner images are separate from `LLM_MODEL`. `generate_image` posts to Cloudflare Workers AI (`BANNER_MODEL`, default `@cf/black-forest-labs/flux-2-klein-4b`) using `CLOUDFLARE_ACCOUNT_ID` and `CLOUDFLARE_API_TOKEN`. Output is a 1232×1744 PNG (portrait A4; this model requires each side to be a multiple of 16). At most four reference images, each scaled below 512px before upload.
