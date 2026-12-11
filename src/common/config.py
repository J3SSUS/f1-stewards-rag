"""Configuration: secrets from the environment and `.env`, tunables from `config/*.json`.

Two sources, on purpose:
- `Settings` holds what must never be committed (keys, connection strings). It reads the process
  environment first and then the `.env` file at the project root.
- `load_json_config` holds what is versioned and reviewed (agent limits, gate tolerances, model
  choices). Each file is validated against a pydantic model, so a typo fails at load time.

Settings fields are optional so the project runs before Supabase exists; code that needs one
calls `Settings.require`, which fails with a message that names the missing variable.
"""

from pathlib import Path

from pydantic import BaseModel, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict

ROOT = Path(__file__).resolve().parents[2]
CONFIG_DIR = ROOT / "config"


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=ROOT / ".env", extra="ignore")

    # Supabase. Only the ingestion pipeline holds the service key and the admin connection.
    supabase_url: str | None = None
    supabase_service_key: SecretStr | None = None
    database_url: SecretStr | None = None  # ingestion and migrations
    rag_reader_database_url: SecretStr | None = None  # API reads, text-to-SQL
    rag_writer_database_url: SecretStr | None = None  # API writes feedback and answer_traces

    # Model providers (the choice of model is configuration, not code).
    anthropic_api_key: SecretStr | None = None
    openai_api_key: SecretStr | None = None

    # Tracing, local.
    mlflow_tracking_uri: str = "http://localhost:5001"

    # Bypasses app_settings.llm_enabled. Set only by the evaluation workflow.
    llm_switch_override: bool = False

    def require(self, *names: str) -> None:
        """Raise if any of the named settings is empty."""
        missing = [name.upper() for name in names if getattr(self, name) in (None, "")]
        if missing:
            raise RuntimeError(
                f"Missing required setting(s): {', '.join(missing)}. See .env.example."
            )


def load_json_config[M: BaseModel](name: str, model: type[M], directory: Path = CONFIG_DIR) -> M:
    """Read `config/<name>.json` and validate it against `model`."""
    path = directory / f"{name}.json"
    if not path.is_file():
        raise FileNotFoundError(f"Config file not found: {path}")
    return model.model_validate_json(path.read_text(encoding="utf-8"))
