import pytest

from core.config import Settings


def test_settings_reads_required_database_url() -> None:
    settings = Settings.from_env(
        {"DATABASE_URL": "postgresql://localhost/revipote"}
    )

    assert settings.database_url == "postgresql://localhost/revipote"


def test_settings_gemini_defaults() -> None:
    settings = Settings.from_env(
        {"DATABASE_URL": "postgresql://localhost/revipote"}
    )

    assert settings.gemini_api_key is None
    assert settings.gemini_model == "gemini-3.1-flash-lite"


def test_settings_reads_gemini_environment_variables() -> None:
    settings = Settings.from_env(
        {
            "DATABASE_URL": "postgresql://localhost/revipote",
            "GEMINI_API_KEY": "test-api-key",
            "GEMINI_MODEL": "custom-model",
        }
    )

    assert settings.gemini_api_key == "test-api-key"
    assert settings.gemini_model == "custom-model"


def test_settings_requires_database_url() -> None:
    with pytest.raises(RuntimeError, match="DATABASE_URL"):
        Settings.from_env({})


@pytest.mark.parametrize("database_url", ["", "   "])
def test_settings_rejects_blank_database_url(
    database_url: str,
) -> None:
    with pytest.raises(ValueError, match="DATABASE_URL"):
        Settings(database_url=database_url)


def test_settings_rejects_blank_gemini_model() -> None:
    with pytest.raises(ValueError, match="GEMINI_MODEL"):
        Settings(
            database_url="postgresql://localhost/revipote",
            gemini_model="   ",
        )


def test_settings_normalizes_blank_gemini_api_key() -> None:
    settings = Settings(
        database_url="postgresql://localhost/revipote",
        gemini_api_key="   ",
    )

    assert settings.gemini_api_key is None