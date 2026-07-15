from __future__ import annotations

import os

import pytest

from mem01session_demo.settings import SettingsService, sanitize_error


def service(tmp_path, environment=None):
    return SettingsService(tmp_path, environment if environment is not None else {})


def test_status_separates_required_secrets_from_optional_values(tmp_path):
    status = service(tmp_path).status()
    assert status["ready"] is False
    assert status["required"] == [
        {"name": "OPENAI_API_KEY", "configured": False},
        {"name": "DATABASE_URL", "configured": False},
    ]
    assert status["optional"][0]["value"] == "gpt-5.6-sol"


def test_status_never_returns_secret_values(tmp_path):
    status = service(
        tmp_path,
        {"OPENAI_API_KEY": "sk-secret", "DATABASE_URL": "postgresql://u:p@h/db"},
    ).status()
    assert "sk-secret" not in repr(status)
    assert "u:p" not in repr(status)
    assert status["ready"] is True


@pytest.mark.parametrize(
    ("database_url", "dimension"),
    [
        ("https://not-postgres.example/db", "1536"),
        ("postgresql://localhost/db", "0"),
        ("postgresql://localhost/db", "not-an-integer"),
    ],
)
def test_status_blocks_invalid_values_loaded_from_dotenv(
    tmp_path, database_url, dimension
):
    (tmp_path / ".env").write_text(
        "\n".join(
            (
                "OPENAI_API_KEY=sk-loaded-secret",
                f"DATABASE_URL={database_url}",
                f"MEM01_EMBEDDING_DIM={dimension}",
            )
        )
    )
    status = service(tmp_path).status()
    assert status["ready"] is False
    assert "sk-loaded-secret" not in repr(status)


def test_update_rejects_unknown_keys_and_invalid_dimensions(tmp_path):
    settings = service(tmp_path)
    with pytest.raises(ValueError, match="Unsupported setting"):
        settings.update({"MEM01_BASE_URL": "http://localhost"})
    with pytest.raises(ValueError, match="positive integer"):
        settings.update({"MEM01_EMBEDDING_DIM": "0"})
    with pytest.raises(ValueError, match="unsupported characters"):
        settings.update({"OPENAI_API_KEY": "safe\nDATABASE_URL=postgresql://bad"})


def test_update_preserves_unrelated_lines_and_uses_owner_only_mode(tmp_path):
    env_file = tmp_path / ".env"
    env_file.write_text("UNRELATED=keep\nOPENAI_API_KEY=old\n")
    settings = service(tmp_path, {})
    settings.update(
        {"OPENAI_API_KEY": "sk-new", "DATABASE_URL": "postgresql://u:p@localhost/db"}
    )
    text = env_file.read_text()
    assert "UNRELATED=keep" in text
    assert "OPENAI_API_KEY='sk-new'" in text
    assert os.stat(env_file).st_mode & 0o777 == 0o600


def test_blank_secret_means_leave_unchanged(tmp_path):
    env = {"OPENAI_API_KEY": "sk-old", "DATABASE_URL": "postgresql://localhost/db"}
    settings = service(tmp_path, env)
    settings.update({"OPENAI_API_KEY": ""})
    assert env["OPENAI_API_KEY"] == "sk-old"


def test_explicit_secret_removal_changes_status_to_missing(tmp_path):
    env = {"OPENAI_API_KEY": "sk-old", "DATABASE_URL": "postgresql://localhost/db"}
    settings = service(tmp_path, env)
    settings.update({}, remove=["OPENAI_API_KEY"])
    assert settings.status()["ready"] is False


def test_sanitizer_removes_api_keys_and_database_credentials():
    assert sanitize_error(RuntimeError("sk-abc123")) == "OpenAI configuration failed"
    assert (
        sanitize_error(RuntimeError("postgresql://user:pass@host/db"))
        == "Database configuration failed"
    )
    assert sanitize_error(RuntimeError("anything else")) == "Memory operation failed"


def test_dotenv_load_preserves_nonblank_exported_environment(tmp_path):
    (tmp_path / ".env").write_text(
        "OPENAI_API_KEY='sk-file'\n"
        "DATABASE_URL='postgresql://file/db'\n"
        "MEM01_LLM_MODEL=''\n"
    )
    exported = {
        "OPENAI_API_KEY": "sk-exported",
        "DATABASE_URL": "postgresql://exported/db",
        "MEM01_LLM_MODEL": "gpt-exported",
    }
    settings = SettingsService(tmp_path, exported)
    assert exported["OPENAI_API_KEY"] == "sk-exported"
    assert exported["DATABASE_URL"] == "postgresql://exported/db"
    assert exported["MEM01_LLM_MODEL"] == "gpt-exported"
    assert settings.status()["ready"] is True


def test_dotenv_load_preserves_explicitly_exported_blank_value(tmp_path):
    (tmp_path / ".env").write_text("OPENAI_API_KEY='sk-file'\n")
    exported = {"OPENAI_API_KEY": ""}
    SettingsService(tmp_path, exported)
    assert exported["OPENAI_API_KEY"] == ""


def test_dotenv_update_round_trips_spaces_hash_quotes_and_backslashes(tmp_path):
    api_key = "sk value#with'quote\\and-backslash"
    environment = {}
    settings = SettingsService(tmp_path, environment)
    settings.update(
        {
            "OPENAI_API_KEY": api_key,
            "DATABASE_URL": "postgresql://localhost/demo",
            "MEM01_LLM_MODEL": "model #1's \\ variant",
        }
    )
    reloaded_environment = {}
    SettingsService(tmp_path, reloaded_environment)
    assert reloaded_environment["OPENAI_API_KEY"] == api_key
    assert reloaded_environment["MEM01_LLM_MODEL"] == "model #1's \\ variant"


def test_dotenv_round_trip_does_not_interpolate_dollar_brace_values(tmp_path):
    api_key = "sk-${HOME} # literal'quote\\path"
    settings = SettingsService(tmp_path, {})
    settings.update(
        {
            "OPENAI_API_KEY": api_key,
            "DATABASE_URL": "postgresql://localhost/demo",
        }
    )
    reloaded = {}
    SettingsService(tmp_path, reloaded)
    assert reloaded["OPENAI_API_KEY"] == api_key
