from pathlib import Path
from typing import Literal

from pydantic import PositiveInt, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Read local configuration from the environment or an optional .env file."""

    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8")
    database_url: str = "sqlite:///./app.db"
    llm_provider: Literal["fake", "openai"] = "fake"
    openai_api_key: SecretStr | None = None
    openai_model: str = "gpt-4o-mini"
    fake_edit_plan: str | None = None
    pinecone_index_host: str | None = None
    pinecone_api_key: SecretStr | None = None
    tavily_api_key: SecretStr | None = None
    storage_dir: Path = Path("uploads")
    max_upload_bytes: PositiveInt = 10 * 1024 * 1024
