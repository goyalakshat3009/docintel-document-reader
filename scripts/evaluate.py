"""Score each search setup against questions whose answer page we know.

Run from the project folder:
    python -m scripts.evaluate you@example.com
    python -m scripts.evaluate you@example.com --groq      # also test the Groq setups
    python -m scripts.evaluate you@example.com --groq --questions questions_vague.json
"""
import argparse
import json
from pathlib import Path

from app import users, vectorstore
from app.config import settings
from app.rag import search_chunks
from app.rewriting import rewrite_query

# (column title, search mode, reranker, use the rewritten query?)
SETUPS = [
    ("vector", "vector", "none", False),
    ("bm25", "bm25", "none", False),
    ("hybrid", "hybrid", "none", False),
    ("hybrid+CE", "hybrid", "cross-encoder", False),
]
GROQ_SETUPS = [
    ("hybrid+RW", "hybrid", "none", True),
    ("hybrid+Groq", "hybrid", "groq", False),
    ("RW+Groq", "hybrid", "groq", True),
]
QUESTION_WIDTH = 34
COLUMN_WIDTH = 12


def rank_of_answer(hits: list[dict], case: dict) -> int | None:
    """Position (1 = first) of the first chunk from an expected page."""
    wanted = {f"page {page}" for page in case["pages"]}
    for position, hit in enumerate(hits, start=1):
        if case["file"] in hit["filename"] and hit["location"] in wanted:
            return position
    return None


def in_context(hits: list[dict], case: dict) -> bool:
    """Is an expected page part of any text that would be sent to the model?"""
    wanted = {f"page {page}" for page in case["pages"]}
    return any(
        case["file"] in hit["filename"] and wanted & set(hit["parent_pages"]) for hit in hits
    )


def print_row(label: str, values) -> None:
    cells = "".join(str(v).rjust(COLUMN_WIDTH) for v in values)
    print(label[: QUESTION_WIDTH - 2].ljust(QUESTION_WIDTH) + cells, flush=True)


def main() -> None:
    parser = argparse.ArgumentParser(description="Score the search setups.")
    parser.add_argument("email")
    parser.add_argument("--groq", action="store_true", help="include setups that call Groq")
    parser.add_argument("--questions", default="questions.json", help="file in scripts/")
    args = parser.parse_args()

    user = users.find_by_email(args.email.lower())
    if not user:
        raise SystemExit("No account with that email")

    setups = SETUPS + (GROQ_SETUPS if args.groq else [])
    path = Path(__file__).with_name(args.questions)
    cases = json.loads(path.read_text(encoding="utf-8"))

    # a missing file would look like bad search, so check first
    filenames = [d["filename"] for d in vectorstore.list_documents(user["id"])]
    missing = sorted({c["file"] for c in cases if not any(c["file"] in f for f in filenames)})
    if missing:
        raise SystemExit(f"Upload these files first: {', '.join(missing)}")

    ranks = {title: [] for title, *_ in setups}
    covered = {title: [] for title, *_ in setups}
    rewrites = []
    print(f"{path.name}: position of the correct page (- means not in the top results)\n")
    print_row("Question", ranks)

    for case in cases:
        question = case["question"]
        # rewrite once per question, so every RW column searches with the same text
        rewritten = rewrite_query(question) if args.groq else None
        rewrites.append((question, rewritten))

        row = []
        for title, mode, reranker, use_rewrite in setups:
            hits = search_chunks(
                user["id"],
                question,
                mode=mode,
                reranker=reranker,
                search_query=rewritten if use_rewrite else None,
            )
            rank = rank_of_answer(hits, case)
            ranks[title].append(rank)
            covered[title].append(in_context(hits, case))
            row.append(rank or "-")
        print_row(question, row)

    # hit rate: how often the page was found at all
    # MRR: 1.0 means always first, 0.5 means second on average
    total = len(cases)
    print()
    print_row(
        f"Hit@{settings.top_k}",
        [f"{sum(r is not None for r in found) / total:.2f}" for found in ranks.values()],
    )
    print_row("MRR", [f"{sum(1 / r for r in f if r) / total:.2f}" for f in ranks.values()])
    print_row("In context", [f"{sum(f) / total:.2f}" for f in covered.values()])

    if args.groq:
        print("\nRewritten queries:")
        for question, rewritten in rewrites:
            print(f"  {question}\n    -> {rewritten}")


if __name__ == "__main__":
    main()
