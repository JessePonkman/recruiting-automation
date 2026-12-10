from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    DATABASE_URL: str = "postgresql://recruiting:recruiting@localhost:5432/recruiting"
    S3_ENDPOINT_URL: str = "http://localhost:9000"
    S3_ACCESS_KEY: str = "minioadmin"
    S3_SECRET_KEY: str = "minioadmin"
    S3_BUCKET: str = "recruiting"
    S3_REGION: str = "us-east-1"
    # dev only: create S3_BUCKET if missing (BlobStorage.ensure_bucket)
    S3_CREATE_BUCKET: bool = False
    ANTHROPIC_API_KEY: str = ""
    GOOGLE_API_KEY: str = ""
    LLM_MODEL: str = "google_genai:gemini-flash-lite-latest"
    CLOUDFLARE_ACCOUNT_ID: str = ""
    CLOUDFLARE_API_TOKEN: str = ""
    BANNER_MODEL: str = "@cf/black-forest-labs/flux-2-klein-4b"
    JWT_SECRET: str = ""
    JWT_EXPIRE_MINUTES: int = 60
    CORS_ORIGINS: list[str] = ["http://localhost:5173"]
    # email ingestion (app passwords only); secrets come from the environment, never from code
    IMAP_HOST: str = ""
    IMAP_USER: str = ""
    IMAP_PASSWORD: str = ""
    IMAP_FOLDER: str = "INBOX"
    FRONTEND_DIST: str = ""
    # Hiring Room poller (python -m app.hiring_room). Secrets come from the environment.
    HIRING_ROOM_BASE_URL: str = ""
    HIRING_ROOM_CLIENT_ID: str = ""
    HIRING_ROOM_CLIENT_SECRET: str = ""
    HIRING_ROOM_USERNAME: str = ""
    HIRING_ROOM_PASSWORD: str = ""
    # vacancyId:positionId pairs, comma-separated. Empty stores candidates and opens no applications.
    HIRING_ROOM_VACANCY_POSITIONS: str = ""
