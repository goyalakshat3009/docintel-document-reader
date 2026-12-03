import json
import logging
from collections.abc import Iterator

from . import cache, vectorstore
from .config import settings
from .embeddings import bm25_query, embed_query
from .llm import chat, chat_stream
from .reranking import rerank
from .rewriting import rewrite_query

logger = logging.getLogger(__name__)

SYSTEM_PROMPT = """You answer questions using ONLY the numbered sources provided.
Cite sources inline like [1] or [2][3] right after the claim they support.
Inside the brackets write only the source number, such as [5], never letters like [5a].
If the sources do not contain the answer, say "I couldn't find that in your documents."
Do not use outside knowledge."""


def _one_per_parent(hits: list[dict]) -> list[dict]:
    """Keep only the best child of each parent, so no context is sent twice."""
    best = {}
    for hit in hits:  # hits are already ordered best first
        best.setdefault(hit["parent_id"], hit)
    return list(best.values())


def _page_range(pages: list[str]) -> str:
    return pages[0] if len(pages) == 1 else f"{pages[0]} to {pages[-1]}"


def search_chunks(
    user_id: str,
    question: str,
    doc_id: str | None = None,
    mode: str | None = None,
    reranker: str | None = None,
    search_query: str | None = None,
) -> list[dict]:
    """Find the best chunks. mode and reranker default to the settings.

    search_query replaces the question for searching only. The reranker still
    judges passages against the user's own question.
    """
    reranker = reranker or settings.reranker
    query = search_query or question

    hits = vectorstore.search(
        user_id,
        embed_query(query),
        bm25_query(query),
        # fetch extra: the reranker needs choices, and several hits may share a parent
        settings.rerank_candidates,
        doc_id,
        mode or settings.search_mode,
    )
    if reranker != "none" and hits:
        hits = rerank(question, hits, reranker)
    return _one_per_parent(hits)[: settings.top_k]


def _search_query(question: str) -> str:
    """The text to search with: rewritten if that is switched on and works."""
    if not settings.query_rewriting:
        return question
    try:
        return rewrite_query(question)
    except Exception:
        logger.exception("Query rewriting failed, searching with the original question")
        return question


def _search_for_answer(user_id: str, question: str, doc_id: str | None) -> list[dict]:
    """What the app uses: if reranking fails, answer with plain search instead."""
    query = _search_query(question)
    try:
        return search_chunks(user_id, question, doc_id, search_query=query)
    except Exception:
        if settings.reranker == "none":
            raise
        logger.exception("Reranking failed, using the search order")
        return search_chunks(user_id, question, doc_id, reranker="none", search_query=query)


def _no_hits_message(doc_id: str | None) -> str:
    return "No document found with that doc_id." if doc_id else "No documents uploaded yet."


def context_blocks(hits: list[dict]) -> list[str]:
    """The pieces of text the model reads, one per source."""
    return [
        f"({h['filename']}, {_page_range(h['parent_pages'])})\n{h['parent_text']}" for h in hits
    ]


def _build_messages(question: str, hits: list[dict]) -> list[dict]:
    context = "\n\n".join(
        f"[{i}] {block}" for i, block in enumerate(context_blocks(hits), start=1)
    )
    return [
        {"role": "system", "content": SYSTEM_PROMPT},
        {"role": "user", "content": f"Sources:\n{context}\n\nQuestion: {question}"},
    ]


def _format_sources(hits: list[dict]) -> list[dict]:
    return [
        {"id": i, "filename": h["filename"],
         "location": _page_range(h["parent_pages"]),  # what the model read
         "matched": h["location"],                    # where the search hit
         "score": round(h["score"], 3), "snippet": h["text"][:200]}
        for i, h in enumerate(hits, start=1)
    ]


def write_answer(question: str, hits: list[dict]) -> str:
    """Ask the model to answer using these sources."""
    return chat(_build_messages(question, hits))


def answer_question(user_id: str, question: str, doc_id: str | None = None) -> dict:
    """Return the whole answer at once."""
    key = cache.make_key(user_id, question, doc_id)
    cached = cache.get_answer(key)
    if cached:
        return {**cached, "cached": True}

    hits = _search_for_answer(user_id, question, doc_id)
    if not hits:
        # not cached: the user may upload a document a moment later
        return {"answer": _no_hits_message(doc_id), "sources": [], "cached": False}

    result = {"answer": write_answer(question, hits), "sources": _format_sources(hits)}
    cache.set_answer(key, result)
    return {**result, "cached": False}


def _event(name: str, data) -> str:
    """One server-sent event. json.dumps keeps newlines from breaking the format."""
    return f"event: {name}\ndata: {json.dumps(data)}\n\n"


def _events(
    question: str, doc_id: str | None, hits: list[dict], on_complete=None
) -> Iterator[str]:
    yield _event("sources", _format_sources(hits))
    parts = []

    if not hits:
        yield _event("token", _no_hits_message(doc_id))
    else:
        try:
            for text in chat_stream(_build_messages(question, hits)):
                parts.append(text)
                yield _event("token", text)
        except Exception:
            # the 200 status is already sent, so report the problem inside the stream
            logger.exception("Streaming the answer failed")
            yield _event("error", "Could not get an answer from the language model.")
            return

    # remember the answer only when it finished without an error
    if hits and on_complete:
        on_complete("".join(parts))
    yield _event("done", None)


def _replay(cached: dict) -> Iterator[str]:
    """Send a remembered answer as events. It arrives as one piece, not word by word."""
    yield _event("sources", cached["sources"])
    yield _event("token", cached["answer"])
    yield _event("done", None)


def stream_answer(user_id: str, question: str, doc_id: str | None = None) -> Iterator[str]:
    """Same as answer_question, but as a stream of events."""
    key = cache.make_key(user_id, question, doc_id)
    cached = cache.get_answer(key)
    if cached:
        return _replay(cached)

    # search first, so a database problem still gives a normal error response
    hits = _search_for_answer(user_id, question, doc_id)

    def remember(answer: str) -> None:
        cache.set_answer(key, {"answer": answer, "sources": _format_sources(hits)})

    return _events(question, doc_id, hits, remember)
