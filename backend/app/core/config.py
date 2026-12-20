from functools import lru_cache
from pathlib import Path
from urllib.parse import urlsplit

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


REPO_ROOT = Path(__file__).resolve().parents[3]


class Settings(BaseSettings):
    database_url: str = "postgresql+psycopg://chatbot@localhost:5433/chatbot"
    database_pool_size: int = Field(default=3, ge=1)
    database_max_overflow: int = Field(default=2, ge=0)
    database_pool_timeout_seconds: int = Field(default=5, gt=0, le=60)
    database_connect_timeout_seconds: int = Field(default=5, gt=0, le=60)
    jwt_secret_key: str = Field(min_length=32)
    access_token_expire_minutes: int = Field(default=60, gt=0, le=1440)
    jwt_algorithm: str = "HS256"
    openai_api_key: str | None = None
    openai_model: str = "gpt-6-luna"
    openai_timeout_seconds: float = Field(default=25, gt=0, le=120)
    openai_max_output_tokens: int = Field(default=1000, ge=16, le=4000)
    ai_chat_rate_limit_per_minute: int = Field(default=10, ge=1, le=120)
    auth_rate_limit_per_minute: int = Field(default=10, ge=1, le=120)
    cors_allowed_origins: str = "http://localhost:5173,http://localhost:5174"

    @field_validator("database_url")
    @classmethod
    def use_psycopg_driver(cls, value: str) -> str:
        if value.startswith("postgres://"):
            return "postgresql+psycopg://" + value.removeprefix("postgres://")
        if value.startswith("postgresql://"):
            return "postgresql+psycopg://" + value.removeprefix("postgresql://")
        return value

    @field_validator("cors_allowed_origins")
    @classmethod
    def validate_cors_origins(cls, value: str) -> str:
        origins = [origin.strip().rstrip("/") for origin in value.split(",") if origin.strip()]
        if not origins or "*" in origins:
            raise ValueError("CORS_ALLOWED_ORIGINS must list explicit origins; wildcards are not allowed.")
        for origin in origins:
            parsed = urlsplit(origin)
            if (
                parsed.scheme not in {"http", "https"}
                or not parsed.netloc
                or parsed.path
                or parsed.query
                or parsed.fragment
                or parsed.username
                or parsed.password
            ):
                raise ValueError("Each CORS entry must be an explicit http:// or https:// origin without a path.")
        return ",".join(origins)

    @property
    def cors_origins(self) -> list[str]:
        return self.cors_allowed_origins.split(",")

    model_config = SettingsConfigDict(
        env_file=REPO_ROOT / ".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )


@lru_cache
def get_settings() -> Settings:
    return Settings()
