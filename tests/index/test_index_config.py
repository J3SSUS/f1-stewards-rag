import json

import pytest
from pydantic import ValidationError

from src.common.config import CONFIG_DIR
from src.index.config import load_index_config


def _write(directory, change):
    data = json.loads((CONFIG_DIR / "index.json").read_text(encoding="utf-8"))
    change(data)
    (directory / "index.json").write_text(json.dumps(data), encoding="utf-8")


def test_the_committed_file_loads():
    config = load_index_config()
    assert config.embedding.model == "text-embedding-3-small"
    assert config.embedding.dimensions == 1536
    assert config.max_article_chars == 2000
    assert config.max_parent_chars == 200
    assert config.fixed.chars == 2000
    assert config.fixed.overlap in (0, 300)


@pytest.mark.parametrize(
    "change",
    [
        lambda data: data.update(max_article_char=data.pop("max_article_chars")),
        lambda data: data["embedding"].update(batchsize=data["embedding"].pop("batch_size")),
        lambda data: data.update(max_article_char=1000),  # next to the right key
        lambda data: data["embedding"].update(batchsize=64),
        lambda data: data["fixed"].update(overlaps=data["fixed"].pop("overlap")),
        lambda data: data["fixed"].update(size=1000),
    ],
)
def test_a_typo_in_a_key_fails(tmp_path, change):
    _write(tmp_path, change)
    with pytest.raises(ValidationError):
        load_index_config(tmp_path)


def test_a_limit_of_zero_fails(tmp_path):
    _write(tmp_path, lambda data: data.update(max_article_chars=0))
    with pytest.raises(ValidationError):
        load_index_config(tmp_path)


@pytest.mark.parametrize("overlap", [-1, 2000, 3000])
def test_an_overlap_that_never_advances_fails(tmp_path, overlap):
    _write(tmp_path, lambda data: data["fixed"].update(overlap=overlap))
    with pytest.raises(ValidationError):
        load_index_config(tmp_path)
