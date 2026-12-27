import json

import pytest

from src.index.chunker import Chunk
from src.index.config import load_index_config
from src.index.embedder import (
    EmbeddingError,
    cost,
    embed,
    embedded_text,
    estimate_tokens,
    new_client,
)
from tests.index.fake_client import FakeClient, fake_vector

CONFIG = load_index_config().embedding
CHUNK = Chunk(1, None, 0, "Header", "Text.")


def test_the_header_and_the_text_are_embedded_together():
    assert embedded_text(CHUNK) == "Header\nText."


def test_the_estimate_counts_header_and_text():
    assert estimate_tokens([CHUNK, CHUNK]) == 6  # 24 characters
    assert estimate_tokens([]) == 0


def test_the_cost_is_per_million_tokens():
    assert cost(500_000, 0.02) == pytest.approx(0.01)


def test_the_order_of_the_vectors_is_that_of_the_texts():
    texts = ["one", "two", "three"]
    vectors, tokens = embed(FakeClient(), texts, CONFIG)
    assert vectors == [fake_vector(text) for text in texts]
    assert tokens == 30


def test_a_wrong_dimension_fails():
    with pytest.raises(EmbeddingError, match="512 dimensions, not 1536"):
        embed(FakeClient(dimensions=512), ["one"], CONFIG)


def test_a_missing_vector_fails():
    client = FakeClient()
    create = client.embeddings.create

    def lose_one(**request):
        response = create(**request)
        response.data.pop()
        return response

    client.embeddings.create = lose_one
    with pytest.raises(EmbeddingError, match="3 texts were sent and 2 vectors came back"):
        embed(client, ["one", "two", "three"], CONFIG)


class Server:
    """Answers the requests of the real client with the given status codes, without network."""

    def __init__(self, *codes):
        self.codes = list(codes)
        self.requests = []

    def client(self):
        pytest.importorskip("openai")
        import httpx2

        def handle(request):
            self.requests.append(json.loads(request.content))
            code = self.codes.pop(0)
            if code != 200:
                headers = {"retry-after-ms": "1"}
                return httpx2.Response(code, headers=headers, json={"error": {"message": "no"}})
            item = {"object": "embedding", "index": 0, "embedding": fake_vector("one")}
            usage = {"prompt_tokens": 7, "total_tokens": 7}
            body = {"object": "list", "model": CONFIG.model, "data": [item], "usage": usage}
            return httpx2.Response(200, json=body)

        transport = httpx2.MockTransport(handle)
        return new_client("key", http_client=httpx2.Client(transport=transport))


def test_rate_limits_and_server_errors_are_retried():
    server = Server(429, 500, 503, 200)
    vectors, tokens = embed(server.client(), ["one"], CONFIG)
    assert (vectors, tokens) == ([fake_vector("one")], 7)
    assert len(server.requests) == 4
    assert server.requests[-1]["model"] == CONFIG.model
    assert server.requests[-1]["input"] == ["one"]


def test_a_rejected_key_is_not_retried():
    server = Server(401)
    client = server.client()
    with pytest.raises(Exception, match="401"):
        embed(client, ["one"], CONFIG)
    assert len(server.requests) == 1
