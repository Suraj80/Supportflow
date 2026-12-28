from functools import lru_cache
from pathlib import Path

from pydantic import Field, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=Path(__file__).resolve().parents[3] / ".env",
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=False,
    )

    app_name: str = "SupportFlow API"
    app_env: str = "development"
    database_url: str = (
        "postgresql+asyncpg://supportflow:supportflow_dev@localhost:15432/supportflow"
    )
    app_database_url: str = (
        "postgresql+asyncpg://supportflow_app:supportflow_app_dev@localhost:15432/supportflow"
    )
    app_db_password: str = "supportflow_app_dev"
    jwt_secret: str = "local-only-change-before-deployment"
    browser_origin: str = "http://127.0.0.1:5173"
    redis_url: str = "redis://localhost:16379/0"
    chat_model: str = "fake"
    chat_model_url: str = "https://api.openai.com/v1/chat/completions"
    chat_model_api_key: str = ""
    chat_fake_delay_ms: int = 150
    chat_embedded_worker: bool = True
    chat_queue: str = Field(
        default="default", min_length=1, max_length=40, pattern=r"^[a-zA-Z0-9_-]+$"
    )
    embedding_model: str = "text-embedding-3-small"
    embedding_url: str = "https://api.openai.com/v1/embeddings"
    embedding_api_key: str = ""
    knowledge_queue: str = "default"
    knowledge_embedded_worker: bool = True

    @model_validator(mode="after")
    def require_nonlocal_secret(self) -> "Settings":
        if (
            self.app_env != "development"
            and self.jwt_secret == "local-only-change-before-deployment"
        ):
            raise ValueError("Set JWT_SECRET outside local development")
        return self


@lru_cache
def get_settings() -> Settings:
    return Settings()
