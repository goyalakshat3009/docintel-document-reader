# Enterprise Document Intelligence Platform

Chat with your own documents. Upload PDF, Word and Excel files, ask questions in plain English, and get answers that **cite the file and page** they came from.

Built with FastAPI, Qdrant, Redis and Groq. Every user only ever sees their own documents.

---

## Contents

1. [What it does](#what-it-does)
2. [Architecture](#architecture)
3. [How a question is answered](#how-a-question-is-answered)
4. [Quick start (Docker)](#quick-start-docker)
5. [Run without Docker for the API](#run-without-docker-for-the-api)
6. [Using the API](#using-the-api)
7. [Configuration](#configuration)
8. [Evaluation](#evaluation)
9. [Project structure](#project-structure)
10. [Design decisions](#design-decisions)
11. [Security](#security)
12. [Limitations and roadmap](#limitations-and-roadmap)

---

## What it does

| Feature | Details |
|---|---|
| File types | PDF, Word (`.docx`) and Excel (`.xlsx`) |
| Cited answers | Every answer lists its sources: file name, page range and a text snippet |
| Hybrid search | Keyword search (BM25) and meaning search (vectors) run together and are merged with Reciprocal Rank Fusion |
| Reranking | Optional second pass that re-reads the best candidates (local cross-encoder, or Groq) |
| Query rewriting | Optional: Groq turns a vague question into a clearer search query |
| Parent-child chunking | Small pieces are searched, larger blocks are sent to the model |
| Metadata filtering | Ask across all your documents, or limit a question to one `doc_id` |
| Streaming | Answers stream token by token over Server-Sent Events |
| Auth and isolation | Register and log in with JWT (password at least 8 characters). Every search is filtered by user id |
| Caching | Redis remembers answers, so a repeated question skips search and the LLM |
| Duplicate detection | The same file uploaded twice is rejected (SHA-256 of the bytes) |
| Evaluation | Retrieval scores (Hit@5, MRR) and RAGAS answer scores (faithfulness, context precision, context recall) |
| Docker | One command runs the API, Qdrant and Redis |

---

## Architecture

```mermaid
flowchart LR
    U[Client] -->|JWT| API[FastAPI]
    API --> R[(Redis<br/>answer cache)]
    API --> Q[(Qdrant<br/>dense + BM25 vectors)]
    API --> E[fastembed<br/>local embeddings]
    API --> G[Groq<br/>chat, rerank, rewrite]
    API --> S[(SQLite<br/>users)]
```

| Component | Role |
|---|---|
| **FastAPI** | HTTP API, auth, upload and question endpoints, streaming |
| **Qdrant** | Stores every chunk with two vectors: a dense one (meaning) and a sparse BM25 one (keywords), plus a payload with the user id, file and page info |
| **fastembed** | Runs the embedding models locally on CPU: `BAAI/bge-small-en-v1.5` (dense) and `Qdrant/bm25` (sparse). Groq has no embeddings endpoint, so this is done here |
| **Groq** | The language model (`openai/gpt-oss-120b`). Also used for optional reranking and query rewriting |
| **Redis** | Cache for answers, with a TTL and per-user invalidation |
| **SQLite** | Small users table (email and bcrypt password hash) |

---

## How a question is answered

```
question
   │
   ├─► Redis: have we answered this exact question for this user already?  ── yes ─► return it (cached: true)
   │
   ├─► (optional) rewrite the question into a better search query
   ├─► hybrid search in Qdrant: dense + BM25, merged with RRF, filtered by user (and doc_id)
   ├─► (optional) rerank the candidates
   ├─► keep one result per parent block, then send the parent text to the model
   ├─► Groq writes the answer using only that context
   └─► save in Redis, return answer + sources
```

### Parent-child chunking

Searching small pieces finds the exact sentence, but a small piece alone is too little for the model to answer well. So each document is split twice:

- **Child chunks** (400 characters) are embedded and searched.
- **Parent blocks** (1200 characters) are what the model actually reads.

When a child matches, its whole parent is used. Only one result per parent is kept, so the model never receives the same paragraph twice.

### Hybrid search

- **Vector search** finds text with the same meaning, even with different words.
- **BM25** finds exact terms such as names, numbers and acronyms.
- **RRF (Reciprocal Rank Fusion)** merges the two ranked lists without needing to compare their scores.

### Caching

Cache keys look like `answer:{user_id}:{version}:{hash}`.

- The hash covers the normalized question (extra spaces and capital letters are ignored), the `doc_id` filter and the search settings (model, collection, search mode, reranker, rewriting, top-k and chunk sizes). Change a setting and old entries are simply not found.
- Uploading a document bumps that user's version number, which makes all their old answers unreachable. Other users are not affected.
- Entries expire after `CACHE_TTL_SECONDS` (default 3600).
- Answers with no sources, and streams that fail midway, are never cached.
- If Redis is down, the API keeps working without the cache and waits 30 seconds before trying Redis again.
- A cached answer streamed over `/ask/stream` is replayed as one token instead of word by word.

---

## Quick start (Docker)

You need [Docker Desktop](https://www.docker.com/products/docker-desktop/) and a free [Groq API key](https://console.groq.com/keys).

**1. Clone the repository**

```bash
git clone https://github.com/goyalakshat3009/docintel-document-reader.git
cd docintel-document-reader
```

**2. Create your `.env` file**

Windows PowerShell:
```powershell
copy .env.example .env
notepad .env
```
Linux / macOS:
```bash
cp .env.example .env
```

Set at least these two values:

```
GROQ_API_KEY=your_groq_key_here
JWT_SECRET=a_long_random_string_of_at_least_32_characters
```

Generate a secret with: `python -c "import secrets; print(secrets.token_hex(32))"`

**3. Start everything**

```bash
docker compose up -d --build
```

The first start downloads the embedding models (about a minute). Watch it with `docker compose logs -f api` and wait for `Uvicorn running on http://0.0.0.0:8000`.

**4. Open the API docs**

Go to http://127.0.0.1:8000/docs. Register, click **Authorize**, upload a file with `POST /documents`, then ask with `POST /ask`.

**Useful commands**

| Command | What it does |
|---|---|
| `docker compose ps` | Show running services |
| `docker compose logs -f api` | Follow the API logs |
| `docker compose restart api` | Restart the API |
| `docker compose up -d --build` | Rebuild after code changes |
| `docker compose down` | Stop everything (data is kept) |
| `docker compose down -v` | Stop and **delete all data** (users, documents, models) |

Data lives in Docker volumes: `qdrant_data` (documents), `api_data` (users) and `model_cache` (downloaded models).

---

## Run without Docker for the API

Useful while developing. Qdrant and Redis still run in Docker.

```powershell
docker compose up -d qdrant redis
python -m venv venv
.\venv\Scripts\python.exe -m pip install -r requirements.txt
.\venv\Scripts\python.exe -m uvicorn app.main:app --reload
```

On Linux / macOS use `venv/bin/python` instead of `.\venv\Scripts\python.exe`.

The app uses `localhost` for Qdrant and Redis by default, so no extra settings are needed. Stop the API container first (`docker compose stop api`), because both use port 8000.

---

## Using the API

All routes except `/register` and `/login` need the header `Authorization: Bearer <token>`.

| Method | Route | Purpose |
|---|---|---|
| POST | `/register` | Create an account (email and password) |
| POST | `/login` | Get a JWT. Form fields: `username` (your email) and `password` |
| GET | `/me` | Show the logged-in user |
| POST | `/documents` | Upload a PDF, DOCX or XLSX file |
| GET | `/documents` | List your documents |
| POST | `/ask` | Ask a question, get the full answer |
| POST | `/ask/stream` | Ask a question, get the answer as a stream |

### Example (curl)

```bash
# 1. register and log in
curl -X POST http://127.0.0.1:8000/register -H "Content-Type: application/json" \
     -d '{"email":"you@example.com","password":"a-strong-password"}'

TOKEN=$(curl -s -X POST http://127.0.0.1:8000/login \
     -d "username=you@example.com&password=a-strong-password" | python -c "import sys,json;print(json.load(sys.stdin)['access_token'])")

# 2. upload a document
curl -X POST http://127.0.0.1:8000/documents -H "Authorization: Bearer $TOKEN" -F "file=@lecture.pdf"

# 3. ask a question
curl -X POST http://127.0.0.1:8000/ask -H "Authorization: Bearer $TOKEN" \
     -H "Content-Type: application/json" -d '{"question":"What is dynamic programming?"}'
```

### Response of `/ask`

```json
{
  "answer": "Dynamic programming solves a problem by ... [1]",
  "sources": [
    {
      "id": 1,
      "filename": "lecture.pdf",
      "location": "pages 4-5",
      "matched": "page 5",
      "score": 0.62,
      "snippet": "first 200 characters of the matching text ..."
    }
  ],
  "cached": false
}
```

The `[1]` in the answer points to the source with `id` 1. `location` is the page range the model read, and `matched` is the page where the search hit. `cached` is `true` when the answer came from Redis.

To search a single document, add its id: `{"question": "...", "doc_id": "<id from GET /documents>"}`.

### Streaming (`/ask/stream`)

The response is a Server-Sent Events stream with these events:

| Event | Data |
|---|---|
| `sources` | The list of sources, sent first |
| `token` | A piece of the answer text |
| `done` | The stream finished |
| `error` | Something went wrong |

A ready-made client is in `scripts/stream_client.py`.

### Errors you may see

| Status | Meaning |
|---|---|
| 400 | Unsupported or unreadable file |
| 401 | Missing, wrong or expired token |
| 409 | Email already registered, or this file was already uploaded |
| 422 | No text found in the file |

---

## Configuration

Settings are read from `.env` (or environment variables). Only the first two are required.

| Variable | Default | Meaning |
|---|---|---|
| `GROQ_API_KEY` | none | Your Groq key. **Required** |
| `JWT_SECRET` | none | Signs login tokens. **Required**, at least 32 characters |
| `GROQ_MODEL` | `openai/gpt-oss-120b` | Model that writes answers |
| `QDRANT_URL` | `http://localhost:6333` | Qdrant address (set to `http://qdrant:6333` by Docker) |
| `REDIS_URL` | `redis://localhost:6379/0` | Redis address (set to `redis://redis:6379/0` by Docker) |
| `CACHE_ENABLED` | `true` | Turn the answer cache on or off |
| `CACHE_TTL_SECONDS` | `3600` | How long an answer is remembered |
| `SEARCH_MODE` | `hybrid` | `hybrid`, `vector` or `bm25` |
| `RERANKER` | `none` | `none`, `cross-encoder` or `groq` |
| `QUERY_REWRITING` | `false` | Let Groq rewrite the question before searching |
| `TOP_K` | `5` | Number of sources given to the model |
| `CANDIDATES` | `20` | Results each search hands to the merge step |
| `RERANK_CANDIDATES` | `20` | Chunks the reranker chooses from |
| `CHILD_SIZE` / `PARENT_SIZE` / `CHUNK_OVERLAP` | `400` / `1200` / `60` | Chunk sizes in characters. If you change these, re-upload your documents |
| `TOKEN_MINUTES` | `60` | How long a login token lasts |
| `USERS_DB` | `users.db` | Path of the SQLite users file |

---

## Evaluation

Quality is measured, not guessed. There are two levels.

### 1. Retrieval: did the right page come back?

`scripts/evaluate.py` runs a set of questions whose answer page is known (`scripts/questions.json`) against several search setups and reports:

- **Hit@5**: was a correct page in the top 5?
- **MRR**: how high was the first correct page? (1.0 means always first)
- **In context**: was the answer present in the text the model received?

```powershell
.\venv\Scripts\python.exe -m scripts.evaluate you@example.com
.\venv\Scripts\python.exe -m scripts.evaluate you@example.com --groq
.\venv\Scripts\python.exe -m scripts.evaluate you@example.com --groq --questions questions_vague.json
```

`you@example.com` must be a user who has uploaded the evaluation documents. The scripts read the local `users.db` and Qdrant on `localhost`, so run them from the project folder, with Qdrant running.

`scripts/questions_vague.json` holds loosely worded questions to test query rewriting.

**Conclusion:** hybrid search with Groq reranking gave the best retrieval. Query rewriting helps vague questions but can change the meaning of precise ones (it turned a question about "k-fold cross-validation" into something different), so it is **off by default**.

> Add your own table here from the `evaluate` output:
>
> | Setup | Hit@5 | MRR | In context |
> |---|---|---|---|
> | vector | | | |
> | bm25 | | | |
> | hybrid | | | |
> | hybrid + cross-encoder | | | |
> | hybrid + Groq rerank | | | |

### 2. Answer quality with RAGAS

[RAGAS](https://docs.ragas.io) uses a second language model as a judge:

| Metric | Question it answers |
|---|---|
| **Faithfulness** | Is every claim in the answer supported by the retrieved context? |
| **Context precision** | Were the useful chunks ranked at the top? |
| **Context recall** | Did the retrieved context contain what is needed to answer? |

Results with hybrid search and Groq reranking (8 questions, judge `openai/gpt-oss-20b`):

| Faithfulness | Context precision | Context recall |
|---|---|---|
| 0.99 | 1.00 | 1.00 |

Without a reranker, context precision was lower (about 0.94 on the questions scored so far), which is why reranking is worth its extra call.

RAGAS needs older, pinned packages, so it has its own environment:

```powershell
python -m venv venv-eval
.\venv-eval\Scripts\python.exe -m pip install -r requirements-eval.txt

# 1. let the app answer the questions and save the answers (uses the main venv)
.\venv\Scripts\python.exe -m scripts.make_answers you@example.com

# 2. have the judge score the saved answers (uses venv-eval)
.\venv-eval\Scripts\python.exe ragas_eval\score.py eval_results\answers_hybrid_none.json
```

Both scripts save progress after every question, so if the free Groq quota (200,000 tokens per day per model) runs out, run them again later and they continue where they stopped. The answers script bypasses the cache so that it always measures the real pipeline.

---

## Project structure

```
docintel/
├── app/
│   ├── main.py          # FastAPI routes
│   ├── config.py        # settings from .env
│   ├── auth.py          # register, login, JWT
│   ├── users.py         # SQLite users table
│   ├── parsing.py       # PDF, DOCX, XLSX to text with page info
│   ├── chunking.py      # parent-child chunking
│   ├── embeddings.py    # dense and BM25 embeddings (fastembed)
│   ├── vectorstore.py   # Qdrant: store, search, filters
│   ├── reranking.py     # cross-encoder and Groq rerankers
│   ├── rewriting.py     # query rewriting
│   ├── llm.py           # Groq chat and streaming
│   ├── rag.py           # the full question-answering pipeline
│   └── cache.py         # Redis answer cache
├── scripts/             # evaluation and demo scripts
│   ├── evaluate.py
│   ├── compare_search.py
│   ├── make_answers.py
│   ├── stream_client.py
│   ├── questions.json
│   ├── questions_vague.json
│   └── references.json
├── ragas_eval/score.py  # RAGAS scoring
├── Dockerfile
├── docker-compose.yml   # api + qdrant + redis
├── requirements.txt
├── requirements-eval.txt
└── .env.example
```

---

## Design decisions

- **Local embeddings.** Groq offers no embeddings, and small CPU models are fast and free. `bge-small` is 384 dimensions and works well for this size.
- **Two vectors per chunk.** Qdrant keeps the dense and the BM25 vector on the same point, so one request can search both and fuse the results server-side.
- **Parent-child chunks.** Better precision when searching, better context when answering.
- **A score threshold on BM25.** Without it, BM25 returned chunks with a score of zero that matched nothing.
- **Fail-open cache.** Redis is an optimisation, never a requirement. If it is slow or down, requests still work.
- **Version counter instead of deleting keys.** Invalidating a user's cache is one `INCR`, not a scan over every key.
- **Resumable evaluation.** Free API quotas run out, so every long script saves after each item.
- **Non-root container.** The API runs as a normal user, not root.

---

## Security

- Passwords are hashed with bcrypt. Plain passwords are never stored.
- Login tokens are signed JWTs (HS256) and expire after `TOKEN_MINUTES`.
- Every Qdrant query carries a filter on the user id, so one user can never retrieve another user's chunks. The cache keys include the user id for the same reason.
- `.env`, `users.db` and the virtual environments are in `.gitignore`. **Never commit a real API key**, not even in `.env.example`. GitHub's push protection will block it.
- If a key or `JWT_SECRET` is ever exposed, revoke it and create a new one.
- Before real production use, put the API behind HTTPS and do not publish the Qdrant and Redis ports (remove their `ports:` entries in `docker-compose.yml`).

---

## Limitations and roadmap

Current limits:

- Scanned PDFs (images with no text layer) are not supported, because there is no OCR.
- There is no endpoint to delete a document yet.
- Users are stored in SQLite, which is fine for one server but not for many.
- Retrieval is tuned for English text.

Planned:

- Automated tests (pytest) and CI
- Delete-document endpoint
- More metadata filters (file type, upload date)
- A simple web UI
- Per-user rate limiting

---

## License

Add a license of your choice (for example MIT) before sharing the project publicly.
