"""Shared test setup.

The tests need a running Qdrant (and Redis for the cache tests), which
`docker compose up -d qdrant redis` starts. Nothing else is needed: no Groq key
and no model download, because those parts are replaced with small fakes below.
"""
import os
import re
import tempfile
import zlib
from collections import Counter

# These must be set before anything from `app` is imported.
os.environ.setdefault("GROQ_API_KEY", "test-key")
os.environ.setdefault("JWT_SECRET", "test-secret-that-is-at-least-32-characters-long")
os.environ["USERS_DB"] = os.path.join(tempfile.mkdtemp(), "test_users.db")
os.environ["COLLECTION"] = "test_documents"
os.environ["RERANKER"] = "none"
os.environ["QUERY_REWRITING"] = "false"

import fastembed
import numpy as np
import pytest
import qdrant_client  # noqa: F401  (reads fastembed's model list when imported, so import it before the fakes)


def _words(text: str) -> list[str]:
    return re.findall(r"\w+", text.lower())


class FakeDense:
    """Hashes words into a 384-number vector, so texts sharing words are close."""

    # the Qdrant client looks the real model list up when it starts
    list_supported_models = staticmethod(fastembed.TextEmbedding.list_supported_models)

    def __init__(self, **kwargs):
        pass

    def embed(self, texts):
        for text in texts:
            vector = np.zeros(384)
            for word in _words(text):
                vector[zlib.crc32(word.encode()) % 384] += 1.0
            norm = np.linalg.norm(vector)
            yield vector / norm if norm else vector


class _Sparse:
    def __init__(self, text: str):
        counts = Counter(zlib.crc32(w.encode()) % (2**31) for w in _words(text))
        self.indices = np.array(list(counts), dtype=np.int64)
        self.values = np.array(list(counts.values()), dtype=np.float32)


class FakeSparse:
    """A stand-in for BM25: one (word id, count) pair per distinct word."""

    list_supported_models = staticmethod(fastembed.SparseTextEmbedding.list_supported_models)

    def __init__(self, **kwargs):
        pass

    def embed(self, texts):
        return [_Sparse(t) for t in texts]

    def query_embed(self, text):
        return [_Sparse(text)]


fastembed.TextEmbedding = FakeDense
fastembed.SparseTextEmbedding = FakeSparse

from fastapi.testclient import TestClient  # noqa: E402

from app import cache, rag, vectorstore  # noqa: E402
from app.config import settings  # noqa: E402
from app.main import app  # noqa: E402


@pytest.fixture(scope="session")
def client():
    try:
        vectorstore.client.delete_collection(settings.collection)
    except Exception:
        pass  # the collection did not exist yet
    with TestClient(app) as c:  # startup creates the collection and the users table
        yield c
    try:
        vectorstore.client.delete_collection(settings.collection)
    except Exception:
        pass


@pytest.fixture(autouse=True)
def fake_groq(monkeypatch):
    """Replace the Groq calls. `fake_groq.calls` counts how often the model was asked."""
    class Fake:
        calls = 0
        stream_calls = 0

    def chat(messages, **kwargs):
        Fake.calls += 1
        return f"fake answer {Fake.calls} [1]"

    def chat_stream(messages):
        Fake.stream_calls += 1
        return iter(["fake ", "streamed ", "answer"])

    monkeypatch.setattr(rag, "chat", chat)
    monkeypatch.setattr(rag, "chat_stream", chat_stream)
    return Fake


@pytest.fixture(autouse=True)
def cache_setting(request, monkeypatch):
    """The cache is off unless a test is marked with @pytest.mark.cache."""
    monkeypatch.setattr(settings, "cache_enabled", request.node.get_closest_marker("cache") is not None)
    monkeypatch.setattr(cache, "_paused_until", 0.0)


_counter = 0


@pytest.fixture
def new_user(client):
    """Call it to get a brand-new user: (user_id, headers with a valid token)."""
    def make():
        global _counter
        _counter += 1
        email = f"user{_counter}@example.com"
        user_id = client.post("/register", json={"email": email, "password": "password123"}).json()["id"]
        token = client.post("/login", data={"username": email, "password": "password123"}).json()["access_token"]
        return user_id, {"Authorization": f"Bearer {token}"}
    return make


@pytest.fixture
def user(new_user):
    return new_user()
