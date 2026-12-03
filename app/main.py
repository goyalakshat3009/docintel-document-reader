import hashlib
import uuid
from pathlib import Path

from fastapi import Depends, FastAPI, File, HTTPException, UploadFile
from fastapi.responses import FileResponse, StreamingResponse
from pydantic import BaseModel

from . import auth, cache, users, vectorstore
from .auth import current_user
from .chunking import chunk_sections
from .config import settings
from .embeddings import bm25_texts, embed_texts
from .parsing import parse_file
from .rag import answer_question, stream_answer

app = FastAPI(title="Document Intelligence")
app.include_router(auth.router)

STATIC_DIR = Path(__file__).parent / "static"


@app.get("/", include_in_schema=False)
def web_page():
    """The simple web interface (one HTML file, no build step)."""
    return FileResponse(STATIC_DIR / "index.html")


@app.get("/health", include_in_schema=False)
def health():
    """Hosting platforms call this to see that the app is alive."""
    return {"status": "ok"}


@app.on_event("startup")
def startup():
    vectorstore.init_collection()
    users.init_db()


@app.post("/documents")
async def upload_document(
    file: UploadFile = File(...),
    user: dict = Depends(current_user),
):
    data = await file.read()

    # same bytes give the same hash, even if the file was renamed
    file_hash = hashlib.sha256(data).hexdigest()
    existing = vectorstore.find_by_hash(user["id"], file_hash)
    if existing:
        raise HTTPException(
            status_code=409,
            detail=f"Already uploaded as '{existing['filename']}' (doc_id: {existing['doc_id']})",
        )

    try:
        sections = parse_file(file.filename, data)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))

    chunks = chunk_sections(
        sections, settings.child_size, settings.chunk_overlap, settings.parent_size
    )
    if not chunks:
        raise HTTPException(status_code=422, detail="No text found in file")

    texts = [c.text for c in chunks]
    vectors = embed_texts(texts)
    keywords = bm25_texts(texts)
    doc_id = str(uuid.uuid4())
    vectorstore.add_chunks(
        user["id"], doc_id, file.filename, file_hash, chunks, vectors, keywords
    )
    # earlier answers may be missing this document, so make them unreachable
    cache.invalidate_user(user["id"])
    return {"doc_id": doc_id, "filename": file.filename, "chunks": len(chunks)}


@app.get("/documents")
def list_documents(user: dict = Depends(current_user)):
    return vectorstore.list_documents(user["id"])


@app.delete("/documents/{doc_id}")
def delete_document(doc_id: str, user: dict = Depends(current_user)):
    removed = vectorstore.delete_document(user["id"], doc_id)
    if not removed:
        # same answer whether it never existed or belongs to someone else
        raise HTTPException(status_code=404, detail="Document not found")
    # cached answers may quote the deleted document
    cache.invalidate_user(user["id"])
    return {"doc_id": doc_id, "chunks_deleted": removed}


class AskRequest(BaseModel):
    question: str
    doc_id: str | None = None  # leave it out to search all documents


@app.post("/ask")
def ask(req: AskRequest, user: dict = Depends(current_user)):
    return answer_question(user["id"], req.question, req.doc_id)


@app.post("/ask/stream")
def ask_stream(req: AskRequest, user: dict = Depends(current_user)):
    return StreamingResponse(
        stream_answer(user["id"], req.question, req.doc_id),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache"},
    )
