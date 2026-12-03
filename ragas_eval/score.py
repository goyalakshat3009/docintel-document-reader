"""Step 2 of answer evaluation: score saved answers with RAGAS.

A Groq model acts as the judge. Run from the project folder with the separate
evaluation environment:
    venv-eval\\Scripts\\python.exe ragas_eval\\score.py eval_results\\answers_hybrid_groq.json
"""
import argparse
import asyncio
import hashlib
import json
import os
from pathlib import Path

os.environ.setdefault("RAGAS_DO_NOT_TRACK", "true")  # no usage statistics

from dotenv import load_dotenv
from openai import AsyncOpenAI
from ragas.llms import llm_factory
from ragas.metrics.collections import (
    ContextPrecisionWithReference,
    ContextRecall,
    Faithfulness,
)

BASE_URL = "https://api.groq.com/openai/v1"

# which fields of a saved sample each metric needs
METRICS = {
    # are the claims in the answer supported by the text the model read?
    "faithfulness": (Faithfulness, ("question", "answer", "contexts")),
    # are the useful pieces of text ranked above the useless ones?
    "context_precision": (ContextPrecisionWithReference, ("question", "reference", "contexts")),
    # does the text contain everything the reference answer needs?
    "context_recall": (ContextRecall, ("question", "reference", "contexts")),
}
ARGUMENT_NAMES = {
    "question": "user_input",
    "answer": "response",
    "reference": "reference",
    "contexts": "retrieved_contexts",
}


def fingerprint(sample: dict) -> str:
    """Changes whenever the sample changes, so old scores are never reused wrongly."""
    return hashlib.sha256(json.dumps(sample, sort_keys=True).encode()).hexdigest()[:16]


def is_rate_limit(error: Exception) -> bool:
    text = str(error).lower()
    return "429" in text or "413" in text or "rate limit" in text or "rate_limit" in text


async def main() -> None:
    parser = argparse.ArgumentParser(description="Score saved answers with RAGAS.")
    parser.add_argument("answers", type=Path)
    parser.add_argument("--judge", default="openai/gpt-oss-20b", help="Groq model that grades")
    parser.add_argument("--limit", type=int, help="only score the first N questions")
    args = parser.parse_args()

    load_dotenv(".env")
    key = os.getenv("GROQ_API_KEY")
    if not key:
        raise SystemExit("GROQ_API_KEY is missing. Run this from the project folder.")

    # max_retries: wait and try again when Groq says "too many requests"
    client = AsyncOpenAI(api_key=key, base_url=BASE_URL, max_retries=8)
    llm = llm_factory(
        args.judge, provider="openai", client=client, max_tokens=3000, reasoning_effort="low"
    )
    metrics = {name: metric(llm=llm) for name, (metric, _) in METRICS.items()}

    samples = json.loads(args.answers.read_text(encoding="utf-8"))[: args.limit]

    # scores are saved after every call, so a stopped run can carry on later
    judge_name = args.judge.split("/")[-1]
    output = args.answers.with_name(
        f"{args.answers.stem.replace('answers', 'scores')}_{judge_name}.json"
    )
    saved = json.loads(output.read_text(encoding="utf-8")) if output.exists() else {}

    for number, sample in enumerate(samples, start=1):
        print(f"{number}/{len(samples)} {sample['question']}", flush=True)
        scores = saved.setdefault(fingerprint(sample), {"question": sample["question"]})
        for name, (_, fields) in METRICS.items():
            if name not in scores:
                inputs = {ARGUMENT_NAMES[field]: sample[field] for field in fields}
                try:
                    result = await metrics[name].ascore(**inputs)
                except Exception as error:
                    if is_rate_limit(error):
                        raise SystemExit(
                            f"Groq limit reached. Finished scores are saved; run again later.\n{error}"
                        )
                    print(f"   {name}: failed ({type(error).__name__}: {str(error)[:200]})")
                    continue
                value = float(result.value)
                if value != value:  # NaN means the judge gave nothing usable
                    print(f"   {name}: no score")
                    continue
                scores[name] = value
                output.write_text(json.dumps(saved, indent=2), encoding="utf-8")
            print(f"   {name}: {scores[name]:.2f}", flush=True)

    print(f"\nAverages for {args.answers.name} (judge: {args.judge})")
    for name in METRICS:
        values = [
            saved[fingerprint(s)][name] for s in samples if name in saved[fingerprint(s)]
        ]
        average = f"{sum(values) / len(values):.2f}" if values else "-"
        print(f"  {name:<18} {average}   ({len(values)} of {len(samples)} questions)")


if __name__ == "__main__":
    asyncio.run(main())
