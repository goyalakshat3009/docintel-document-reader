"""Step 1 of answer evaluation: save what the app answers and what it read.

Run from the project folder (normal environment, Qdrant running):
    python -m scripts.make_answers eval@example.com --reranker groq
"""
import argparse
import json
from pathlib import Path

from groq import RateLimitError

from app import users
from app.config import settings
from app.rag import context_blocks, search_chunks, write_answer


def main() -> None:
    parser = argparse.ArgumentParser(description="Save the app's answers for scoring.")
    parser.add_argument("email")
    parser.add_argument("--mode", default=settings.search_mode, choices=["hybrid", "vector", "bm25"])
    parser.add_argument(
        "--reranker", default=settings.reranker, choices=["none", "cross-encoder", "groq"]
    )
    parser.add_argument("--fresh", action="store_true", help="ignore answers saved earlier")
    args = parser.parse_args()

    user = users.find_by_email(args.email.lower())
    if not user:
        raise SystemExit("No account with that email")

    path = Path(__file__).with_name("references.json")
    cases = json.loads(path.read_text(encoding="utf-8"))

    folder = Path("eval_results")
    folder.mkdir(exist_ok=True)
    output = folder / f"answers_{args.mode}_{args.reranker}.json"

    # answers saved by an earlier run, so a stopped run can carry on
    saved = {}
    if output.exists() and not args.fresh:
        saved = {s["question"]: s for s in json.loads(output.read_text(encoding="utf-8"))}

    for number, case in enumerate(cases, start=1):
        question = case["question"]
        old = saved.get(question)
        # redo it if the reference answer or the model has changed since
        if old and old["reference"] == case["reference"] and old["model"] == settings.groq_model:
            print(f"{number}/{len(cases)} {question} (already saved)")
            continue
        print(f"{number}/{len(cases)} {question}", flush=True)

        try:
            # no fallback here: a failed reranker must not be scored as if it had worked
            hits = search_chunks(user["id"], question, mode=args.mode, reranker=args.reranker)
            if not hits:
                raise SystemExit("Nothing found. Has this account uploaded the lectures?")
            answer = write_answer(question, hits)
        except RateLimitError as error:
            raise SystemExit(
                f"\nGroq limit reached. Answers saved so far are kept in {output}.\n"
                f"Run the same command later to continue.\n\n{error}"
            )

        saved[question] = {
            "question": question,
            "reference": case["reference"],
            "answer": answer,
            "contexts": context_blocks(hits),
            "model": settings.groq_model,
        }
        # save after every question, in the order of the reference file
        done = [saved[c["question"]] for c in cases if c["question"] in saved]
        output.write_text(json.dumps(done, indent=2, ensure_ascii=False), encoding="utf-8")

    print(f"Saved {output}")


if __name__ == "__main__":
    main()
