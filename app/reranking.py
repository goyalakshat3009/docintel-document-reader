"""Reorder search results so the most useful chunks come first.

Search compares the question and each chunk separately. A reranker reads them
together, which is slower, so we only give it the best few candidates.
"""
import json
from functools import lru_cache

from fastembed.rerank.cross_encoder import TextCrossEncoder

from .config import settings
from .llm import chat

GROQ_PROMPT = """You rank passages by how well they answer a question.
Reply with JSON only, like {"ranking": [3, 1, 7]}.
List the numbers of the most useful passages, best first.
A passage that is only a title or heading is not useful."""


@lru_cache
def _cross_encoder() -> TextCrossEncoder:
    # created on first use, so the model is only downloaded if you need it
    return TextCrossEncoder(model_name=settings.rerank_model)


def cross_encoder_rerank(question: str, hits: list[dict]) -> list[dict]:
    scores = _cross_encoder().rerank(question, [h["text"] for h in hits])
    scored = [{**hit, "score": float(score)} for hit, score in zip(hits, scores)]
    return sorted(scored, key=lambda hit: hit["score"], reverse=True)


def groq_rerank(question: str, hits: list[dict]) -> list[dict]:
    """Ask the LLM for an order. The scores stay as search gave them."""
    passages = "\n\n".join(f"[{i}] {h['text']}" for i, h in enumerate(hits, start=1))
    reply = chat(
        [
            {"role": "system", "content": GROQ_PROMPT},
            {
                "role": "user",
                "content": f"Question: {question}\n\nPassages:\n{passages}\n\n"
                f"Return up to {settings.top_k} passage numbers.",
            },
        ],
        temperature=0,
        json_mode=True,
    )
    numbers = json.loads(reply)["ranking"]

    # never trust model output: keep only real passage numbers, without repeats
    picked = []
    for n in numbers:
        if isinstance(n, int) and 1 <= n <= len(hits) and n - 1 not in picked:
            picked.append(n - 1)
    if not picked:
        raise ValueError(f"Reranker returned no usable passage numbers: {reply}")

    # passages the model left out follow in their original order
    rest = [i for i in range(len(hits)) if i not in picked]
    return [hits[i] for i in picked + rest]


RERANKERS = {"cross-encoder": cross_encoder_rerank, "groq": groq_rerank}


def rerank(question: str, hits: list[dict], name: str) -> list[dict]:
    return RERANKERS[name](question, hits)
