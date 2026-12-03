"""Show which chunks vector, BM25 and hybrid search find. No Groq calls.

Run from the project folder:
    python -m scripts.compare_search you@example.com
"""
import sys

from app import users
from app.rag import search_chunks

QUESTIONS = [
    "What are the steps for solving a computational problem?",
    "Explain divide and conquer",
    "golden rule of documentation",
]

if len(sys.argv) != 2:
    raise SystemExit("Usage: python -m scripts.compare_search your-email")

user = users.find_by_email(sys.argv[1].lower())
if not user:
    raise SystemExit("No account with that email")

for question in QUESTIONS:
    print(f"\n{question}")
    for mode in ("vector", "bm25", "hybrid"):
        hits = search_chunks(user["id"], question, mode=mode)
        found = ", ".join(f"{h['filename'][:10]} {h['location']}" for h in hits)
        print(f"  {mode:<7} {found or '(nothing)'}")