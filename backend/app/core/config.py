from functools import lru_cache
from pathlib import Path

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
    database_url: str = "postgresql+asyncpg://supportflow:supportflow_dev@localhost:15432/supportflow"
    redis_url: str = "redis://localhost:16379/0"


@lru_cache
def get_settings() -> Settings:
    return Settings()
