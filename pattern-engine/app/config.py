from functools import lru_cache
from typing import ClassVar

from pydantic import SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    gemini_api_key: SecretStr | None = None
    api_bearer_token: SecretStr | None = None
    app_env: str = "development"
    database_url: str = (
        "postgresql+psycopg://postgres:postgres@localhost:5432/pattern_engine"
    )
    gemini_flash_model: str = "gemini-3.5-flash-lite"
    gemini_synthesis_model: str = "gemini-3.8-flash"
    gemini_embedding_model: str = "gemini-embedding-2"
    embedding_dimensions: ClassVar[int] = 768
    log_level: str = "INFO"
    max_csv_bytes: int = 2_000_000
    max_time_series_points: int = 20_000

    @property
    def gemini_configured(self) -> bool:
        return bool(self.gemini_api_key and self.gemini_api_key.get_secret_value())

    @property
    def api_token_configured(self) -> bool:
        token = self.api_bearer_token.get_secret_value() if self.api_bearer_token else ""
        return len(token) >= 32 and token != "replace_with_a_long_random_secret"

    @property
    def sqlalchemy_database_url(self) -> str:
        url = self.database_url
        if url.startswith("postgres://"):
            return "postgresql+psycopg://" + url.removeprefix("postgres://")
        if url.startswith("postgresql://"):
            return "postgresql+psycopg://" + url.removeprefix("postgresql://")
        return url


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return Settings()
