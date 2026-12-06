from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Read local configuration from the environment or an optional .env file."""

    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8")
    database_url: str = "sqlite:///./app.db"
