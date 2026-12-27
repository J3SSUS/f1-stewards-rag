import pytest
from pydantic import SecretStr

from src.common.config import Settings
from src.index import run


@pytest.mark.parametrize("arguments", [["build"], ["build", "--yes"]])
@pytest.mark.parametrize("user", ["rag_reader", "rag_writer", "rag_reader.project", "rag_writer.x"])
def test_the_urls_of_the_api_roles_are_refused(monkeypatch, arguments, user):
    settings = Settings(_env_file=None, database_url=SecretStr(f"postgresql://{user}@h/db"))
    monkeypatch.setattr(run, "Settings", lambda: settings)
    monkeypatch.setattr(run, "connect", lambda url: pytest.fail("it connected"))
    with pytest.raises(SystemExit, match="use the admin URL"):
        run.main(arguments)


@pytest.mark.parametrize("limit", ["0", "-1", "all"])
def test_a_limit_below_one_is_refused(limit):
    with pytest.raises(SystemExit):
        run.main(["build", "--yes", "--limit", limit])
