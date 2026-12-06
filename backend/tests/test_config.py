import traceback
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from pydantic import SecretStr, ValidationError

from backend.app.config import Settings
from backend.app.main import create_app

TEST_KEY = "synthetic-gemini-secret-for-tests"


def test_gemini_dotenv_allows_startup_and_masks_key(tmp_path: Path) -> None:
    """Accept Gemini startup settings and keep the credential masked."""
    env = tmp_path / ".env"
    env.write_text(
        f"LLM_PROVIDER=gemini\nGEMINI_API_KEY={TEST_KEY}\nGEMINI_MODEL=gemini-test\n",
        encoding="utf-8",
    )
    settings = Settings(
        _env_file=env, database_url="sqlite://", storage_dir=tmp_path / "uploads",
    )
    assert settings.llm_provider == "gemini"
    assert settings.gemini_model == "gemini-test"
    assert isinstance(settings.gemini_api_key, SecretStr)
    assert settings.gemini_api_key.get_secret_value() == TEST_KEY
    for rendered in (repr(settings), str(settings), settings.model_dump_json()):
        assert TEST_KEY not in rendered
    with TestClient(create_app(settings)) as client:
        assert client.get("/health").status_code == 200


def test_gemini_settings_are_optional() -> None:
    """Allow the provider selection without a model or credential."""
    settings = Settings(_env_file=None, llm_provider="gemini", gemini_api_key=None, gemini_model=None)
    assert settings.gemini_api_key is None and settings.gemini_model is None


def test_settings_error_and_traceback_hide_input(tmp_path: Path) -> None:
    """Suppress raw dotenv inputs in rendered settings failures."""
    env = tmp_path / ".env"
    env.write_text(
        f"LLM_PROVIDER=gemini\nGEMINI_API_KEY={TEST_KEY}\nGEMINI_API_KE={TEST_KEY}\n",
        encoding="utf-8",
    )
    with pytest.raises(ValidationError) as error:
        Settings(_env_file=env)
    assert "gemini_api_ke" in str(error.value)
    assert TEST_KEY not in str(error.value)
    assert TEST_KEY not in repr(error.value)
    assert TEST_KEY not in "".join(traceback.format_exception(error.value))
