# Document Intelligence – Phase 1

1. `cp .env.example .env` and paste your Groq key
2. `docker compose up -d`            (starts Qdrant)
3. `python -m venv venv && source venv/bin/activate`
4. `pip install -r requirements.txt`
5. `uvicorn app.main:app --reload`
6. Open http://localhost:8000/docs, upload a file via POST /documents, then POST /ask
