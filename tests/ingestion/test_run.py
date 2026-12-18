import pytest
from pydantic import SecretStr

from src.common.config import Settings
from src.ingestion.run import check_url

READER = "postgresql://rag_reader:x@db.example.com:5432/postgres"


@pytest.mark.parametrize(
    "url",
    [READER, "postgresql://rag_writer:y@db.example.com:5432/postgres", "postgresql://other@h/db"],
)
def test_the_api_urls_are_refused(url):
    settings = Settings(
        _env_file=None, rag_reader_database_url=SecretStr("postgresql://other@h/db")
    )
    with pytest.raises(SystemExit, match="rag_reader or rag_writer"):
        check_url(url, settings)


def test_the_admin_url_is_accepted():
    check_url("postgresql://postgres:z@db.example.com:5432/postgres", Settings(_env_file=None))
