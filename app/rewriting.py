"""Turn a casual or vague question into a clearer search query."""
from .llm import chat

REWRITE_PROMPT = """You turn a user's question into a search query for their documents.
Rules:
- Keep the meaning exactly. Do not answer the question.
- Replace casual or vague wording with the terms a textbook would use.
- Keep names, numbers and technical terms as they are written.
- If the question is already clear, return it unchanged.
Reply with the search query only, on one line."""

MAX_LENGTH = 300  # anything longer is probably an answer, not a query


def rewrite_query(question: str) -> str:
    reply = chat(
        [
            {"role": "system", "content": REWRITE_PROMPT},
            {"role": "user", "content": question},
        ],
        temperature=0,
    )
    query = (reply or "").strip().strip('"').strip()
    if not query or "\n" in query or len(query) > MAX_LENGTH:
        raise ValueError(f"Unusable rewritten query: {reply!r}")
    return query
