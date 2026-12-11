import json

import pytest
from pydantic import BaseModel, ValidationError

from src.common.config import Settings, load_json_config


class Limits(BaseModel):
    max_steps: int
    token_budget: int


def test_settings_read_the_environment(monkeypatch):
    monkeypatch.setenv("SUPABASE_URL", "https://example.supabase.co")
    monkeypatch.setenv("LLM_SWITCH_OVERRIDE", "true")
    settings = Settings(_env_file=None)
    assert settings.supabase_url == "https://example.supabase.co"
    assert settings.llm_switch_override is True


def test_settings_defaults_without_environment(monkeypatch):
    for name in ("SUPABASE_URL", "LLM_SWITCH_OVERRIDE", "MLFLOW_TRACKING_URI"):
        monkeypatch.delenv(name, raising=False)
    settings = Settings(_env_file=None)
    assert settings.llm_switch_override is False
    assert settings.mlflow_tracking_uri == "http://localhost:5001"


def test_secrets_are_not_printed(monkeypatch):
    monkeypatch.setenv("SUPABASE_SERVICE_KEY", "super-secret-value")
    settings = Settings(_env_file=None)
    assert "super-secret-value" not in repr(settings)
    assert settings.supabase_service_key.get_secret_value() == "super-secret-value"


def test_require_names_the_missing_variable(monkeypatch):
    monkeypatch.delenv("RAG_READER_DATABASE_URL", raising=False)
    settings = Settings(_env_file=None)
    with pytest.raises(RuntimeError, match="RAG_READER_DATABASE_URL"):
        settings.require("rag_reader_database_url")


def test_load_json_config(tmp_path):
    (tmp_path / "agent.json").write_text(json.dumps({"max_steps": 8, "token_budget": 20000}))
    limits = load_json_config("agent", Limits, directory=tmp_path)
    assert limits.max_steps == 8


def test_load_json_config_rejects_invalid_values(tmp_path):
    (tmp_path / "agent.json").write_text(json.dumps({"max_steps": "many", "token_budget": 1}))
    with pytest.raises(ValidationError):
        load_json_config("agent", Limits, directory=tmp_path)


def test_load_json_config_missing_file(tmp_path):
    with pytest.raises(FileNotFoundError):
        load_json_config("nope", Limits, directory=tmp_path)
