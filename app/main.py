from pathlib import Path

from fastapi import Depends, FastAPI, File, HTTPException, UploadFile
from fastapi.responses import FileResponse, StreamingResponse
from pydantic import BaseModel

from . import auth, cache, users, vectorstore
from .auth import current_user
from .ingest import IngestError, ingest_file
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
    try:
        return ingest_file(user["id"], file.filename, data)
    except IngestError as e:
        raise HTTPException(status_code=e.status_code, detail=e.message)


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
