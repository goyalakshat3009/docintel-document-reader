"""Remember answers in Redis.

The cache is only a speed-up. If Redis is down or slow, every function here
quietly does nothing and the app answers as usual.
"""
import hashlib
import json
import logging
import time

import redis

from .config import settings

logger = logging.getLogger(__name__)

_client = redis.Redis.from_url(
    settings.redis_url,
    decode_responses=True,
    socket_connect_timeout=0.5,
    socket_timeout=0.5,
)

PAUSE_SECONDS = 30
_paused_until = 0.0


def _usable() -> bool:
    return settings.cache_enabled and time.monotonic() >= _paused_until


def _redis_failed(action: str) -> None:
    """Stop calling Redis for a while, so a dead server doesn't slow every request."""
    global _paused_until
    _paused_until = time.monotonic() + PAUSE_SECONDS
    logger.warning("Redis %s failed, cache paused for %s seconds", action, PAUSE_SECONDS, exc_info=True)


def _version_key(user_id: str) -> str:
    return f"docs_version:{user_id}"


def _settings_fingerprint() -> list:
    """Anything that changes the answer must change the key."""
    return [
        settings.groq_model, settings.collection, settings.search_mode, settings.reranker,
        settings.query_rewriting, settings.top_k, settings.child_size, settings.parent_size,
    ]


def make_key(user_id: str, question: str, doc_id: str | None) -> str | None:
    """The cache key, or None when the cache can't be used right now.

    It contains the user's id, so nobody can receive another user's answer, and
    a version number that goes up whenever that user uploads a document.
    """
    if not _usable():
        return None
    try:
        version = _client.get(_version_key(user_id)) or "0"
    except redis.RedisError:
        _redis_failed("read")
        return None

    # same question with different spacing or capital letters is the same question
    normalized = " ".join(question.split()).casefold()
    wanted = json.dumps([normalized, doc_id, _settings_fingerprint()])
    digest = hashlib.sha256(wanted.encode()).hexdigest()
    return f"answer:{user_id}:{version}:{digest}"


def get_answer(key: str | None) -> dict | None:
    if key is None:
        return None
    try:
        raw = _client.get(key)
    except redis.RedisError:
        _redis_failed("read")
        return None
    return json.loads(raw) if raw else None


def set_answer(key: str | None, result: dict) -> None:
    if key is None:
        return
    try:
        _client.set(key, json.dumps(result), ex=settings.cache_ttl_seconds)
    except redis.RedisError:
        _redis_failed("write")


def invalidate_user(user_id: str) -> None:
    """Call after the user's documents change. Old answers can no longer be found."""
    if not settings.cache_enabled:
        return
    try:
        _client.incr(_version_key(user_id))
    except redis.RedisError:
        _redis_failed("write")
