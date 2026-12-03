"""These tests need a running Redis."""
import time

import pytest
import redis

from app import cache
from app.config import settings
from tests.helpers import make_pdf, upload
from tests.test_ask import ask, events

pytestmark = pytest.mark.cache


@pytest.fixture(autouse=True)
def need_redis():
    try:
        redis.Redis.from_url(settings.redis_url, socket_connect_timeout=0.5).ping()
    except redis.RedisError:
        pytest.skip("Redis is not running")


@pytest.fixture
def ready(client, user):
    _, headers = user
    upload(client, headers, "rules.pdf", make_pdf("the golden rule is to document everything"))
    return headers


def test_second_identical_question_comes_from_the_cache(client, ready, fake_groq):
    first = ask(client, ready).json()
    second = ask(client, ready).json()
    assert first["cached"] is False and second["cached"] is True
    assert fake_groq.calls == 1
    assert second["answer"] == first["answer"] and second["sources"] == first["sources"]


def test_spacing_and_capital_letters_do_not_matter(client, ready, fake_groq):
    ask(client, ready, "golden rule")
    assert ask(client, ready, "  GOLDEN   Rule ").json()["cached"] is True
    assert fake_groq.calls == 1


def test_a_different_question_or_doc_filter_is_a_different_entry(client, ready, fake_groq):
    ask(client, ready, "golden rule")
    assert ask(client, ready, "something else").json()["cached"] is False
    doc_id = client.get("/documents", headers=ready).json()[0]["doc_id"]
    assert ask(client, ready, "golden rule", doc_id=doc_id).json()["cached"] is False


def test_users_never_share_cache_entries(client, ready, new_user):
    ask(client, ready, "golden rule")
    _, other = new_user()
    upload(client, other, "other.pdf", make_pdf("the golden rule of another user"))
    result = ask(client, other, "golden rule").json()
    assert result["cached"] is False and result["sources"][0]["filename"] == "other.pdf"


def test_uploading_a_document_clears_only_that_users_cache(client, ready, new_user):
    _, other = new_user()
    upload(client, other, "other.pdf", make_pdf("golden rule for the other user"))
    ask(client, ready, "golden rule")
    ask(client, other, "golden rule")

    upload(client, ready, "second.pdf", make_pdf("another golden document"))
    assert ask(client, ready, "golden rule").json()["cached"] is False
    assert ask(client, other, "golden rule").json()["cached"] is True


def test_changing_a_search_setting_changes_the_key(client, ready, monkeypatch):
    ask(client, ready, "golden rule")
    assert ask(client, ready, "golden rule").json()["cached"] is True
    monkeypatch.setattr(settings, "top_k", 3)
    assert ask(client, ready, "golden rule").json()["cached"] is False


def test_entries_expire(client, ready):
    ask(client, ready, "golden rule")
    key = cache.make_key(client.get("/me", headers=ready).json()["id"], "golden rule", None)
    assert 0 < cache._client.ttl(key) <= settings.cache_ttl_seconds


def test_answers_without_sources_are_not_cached(client, user, fake_groq):
    _, headers = user
    assert ask(client, headers).json()["cached"] is False
    assert ask(client, headers).json()["cached"] is False


def test_stream_stores_and_replays(client, ready, fake_groq):
    first = events(client.post("/ask/stream", json={"question": "stream q"}, headers=ready).text)
    second = events(client.post("/ask/stream", json={"question": "stream q"}, headers=ready).text)
    assert [n for n, _ in first] == ["sources", "token", "token", "token", "done"]
    assert [n for n, _ in second] == ["sources", "token", "done"]  # replayed as one token
    assert second[1][1] == "fake streamed answer"
    assert fake_groq.stream_calls == 1
    assert ask(client, ready, "stream q").json()["cached"] is True  # /ask shares the entry


def test_a_failed_stream_is_not_remembered(client, ready, monkeypatch):
    from app import rag

    def broken(messages):
        yield "x"
        raise RuntimeError("down")

    monkeypatch.setattr(rag, "chat_stream", broken)
    events(client.post("/ask/stream", json={"question": "bad"}, headers=ready).text)
    monkeypatch.setattr(rag, "chat_stream", lambda m: iter(["ok"]))
    assert [n for n, _ in events(client.post("/ask/stream", json={"question": "bad"}, headers=ready).text)] == [
        "sources", "token", "done"]


def test_app_still_works_when_redis_is_down_and_pauses_the_cache(client, ready, monkeypatch):
    dead = redis.Redis(port=1, socket_connect_timeout=0.2)
    monkeypatch.setattr(cache, "_client", dead)

    result = ask(client, ready, "redis is down").json()
    assert result["answer"] and result["cached"] is False
    assert cache._paused_until > time.monotonic()  # no more Redis calls for a while

    start = time.monotonic()
    ask(client, ready, "still down")
    assert time.monotonic() - start < 0.5
    assert upload(client, ready, "z.pdf", make_pdf("upload works too")).status_code == 200


def test_cache_can_be_switched_off(client, ready, monkeypatch, fake_groq):
    monkeypatch.setattr(settings, "cache_enabled", False)
    assert ask(client, ready, "golden rule").json()["cached"] is False
    assert ask(client, ready, "golden rule").json()["cached"] is False
    assert fake_groq.calls == 2


def test_deleting_a_document_clears_the_cache(client, ready):
    ask(client, ready, "golden rule")
    assert ask(client, ready, "golden rule").json()["cached"] is True
    doc_id = client.get("/documents", headers=ready).json()[0]["doc_id"]
    client.delete(f"/documents/{doc_id}", headers=ready)
    assert ask(client, ready, "golden rule").json()["answer"] == "No documents uploaded yet."
