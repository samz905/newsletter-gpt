"""Test doubles shared by the unit tests."""
import hashlib

import numpy as np

from .llm import Usage


class FakeLLM:
    """Returns queued or computed responses; records calls."""

    def __init__(self, responder=None):
        self.responder = responder
        self.calls = []

    def parse(self, model, purpose, system, user, schema):
        self.calls.append((model, purpose, user))
        return self.responder(model, purpose, user, schema), Usage(10, 5, 0.001, 0.1)

    def embed(self, texts, purpose="embed"):
        return np.array([_vec(t) for t in texts], dtype=np.float32)


def _vec(text: str, dim: int = 512) -> np.ndarray:
    """Bag-of-words hash embedding: shared words give high cosine."""
    v = np.zeros(dim, dtype=np.float32)
    for w in text.lower().split():
        v[int(hashlib.md5(w.encode()).hexdigest(), 16) % dim] += 1
    n = np.linalg.norm(v)
    return v / n if n else v
