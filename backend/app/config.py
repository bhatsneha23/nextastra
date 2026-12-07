from pathlib import Path
from typing import Literal

from pydantic import Field, PositiveInt, SecretStr, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Read local configuration from the environment or an optional .env file."""

    # Avoid echoing potentially sensitive settings in validation errors.
    model_config = SettingsConfigDict(
        env_file=".env", env_file_encoding="utf-8", hide_input_in_errors=True,
    )
    database_url: str = "sqlite:///./app.db"
    # Keep local runs keyless; external model and embedding providers are opt-in.
    llm_provider: Literal["fake", "openai", "gemini"] = "fake"
    openai_api_key: SecretStr | None = None
    gemini_api_key: SecretStr | None = None
    gemini_model: str | None = None
    embedding_provider: Literal["hashed", "openai"] = "hashed"
    openai_embedding_model: str = "text-embedding-3-small"
    openai_model: str = "gpt-4o-mini"
    fake_edit_plan: str | None = None
    pinecone_index_host: str | None = None
    pinecone_api_key: SecretStr | None = None
    tavily_api_key: SecretStr | None = None
    storage_dir: Path = Path("uploads")
    max_upload_bytes: PositiveInt = 10 * 1024 * 1024
    secure_cookies: bool = False
    cors_origins: list[str] = Field(default_factory=list)
    frontend_dir: Path | None = None

    @field_validator("cors_origins")
    @classmethod
    def validate_origins(cls, origins: list[str]) -> list[str]:
        """Require explicit HTTP origins for credentialed browser requests."""
        from urllib.parse import urlsplit

        for origin in origins:
            url = urlsplit(origin)
            # RequestProtection compares origins literally, so require a canonical lowercase authority.
            if (url.scheme not in {"http", "https"} or not url.hostname or url.username
                    or url.path or url.query or url.fragment or "*" in origin or url.netloc != url.netloc.lower()):
                raise ValueError("CORS_ORIGINS must contain explicit HTTP origins without paths")
        return origins
