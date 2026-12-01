from functools import lru_cache
from pathlib import Path

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


REPO_ROOT = Path(__file__).resolve().parents[3]


class Settings(BaseSettings):
    database_url: str = "postgresql+psycopg://chatbot:chatbot_dev@localhost:5432/chatbot"
    jwt_secret_key: str = Field(min_length=32)
    access_token_expire_minutes: int = Field(default=60, gt=0, le=1440)
    jwt_algorithm: str = "HS256"
    openai_api_key: str | None = None
    openai_model: str = "gpt-6-luna"
    openai_timeout_seconds: float = Field(default=25, gt=0, le=120)
    openai_max_output_tokens: int = Field(default=1000, ge=16, le=4000)
    ai_chat_rate_limit_per_minute: int = Field(default=10, ge=1, le=120)

    model_config = SettingsConfigDict(
        env_file=REPO_ROOT / ".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )


@lru_cache
def get_settings() -> Settings:
    return Settings()
