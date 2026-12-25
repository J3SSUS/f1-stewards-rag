"""A stand-in for the OpenAI client: no network, and a vector that depends on the text."""

import hashlib
from types import SimpleNamespace


def fake_vector(text: str, dimensions: int = 1536) -> list[float]:
    """1 at a position given by the text and 0 elsewhere."""
    position = int(hashlib.sha256(text.encode()).hexdigest(), 16) % dimensions
    return [float(i == position) for i in range(dimensions)]


class FakeClient:
    """`fail_at` is the number of the call that raises, from 1."""

    def __init__(self, dimensions=1536, fail_at=None):
        self.dimensions, self.fail_at = dimensions, fail_at
        self.calls: list[list[str]] = []
        self.embeddings = SimpleNamespace(create=self._create)

    def _create(self, *, model, input):  # noqa: A002 - the name of the API
        self.calls.append(list(input))
        if len(self.calls) == self.fail_at:
            raise ConnectionError("the API is down")
        data = [
            SimpleNamespace(index=index, embedding=fake_vector(text, self.dimensions))
            for index, text in enumerate(input)
        ]
        # In another order, as the API is free to do
        return SimpleNamespace(data=data[::-1], usage=SimpleNamespace(total_tokens=10 * len(input)))
